"""The live worker is the only process that runs the neural networks."""

import json
import multiprocessing as mp
from pathlib import Path
import struct
import time

import numpy as np

MS = 80
BLOCKS = (60, 80, 120)
SAMPLES = MS * 48
HEADER = struct.Struct("<Iff")


def _worker(pipe, folder, ms, strength):
    try:
        from .engine import Engine

        engine = Engine(folder, ms=ms, adapter=0, gpu_encoder=True)
        times = engine.benchmark(6, strength=strength)
        pipe.send_bytes(json.dumps(["ready", times]).encode())
        generation = None
        while True:
            packet = pipe.recv_bytes()
            if not packet:
                break
            ticket, pitch, amount = HEADER.unpack_from(packet)
            if generation != ticket:
                engine.reset()
                generation = ticket
            audio = np.frombuffer(packet, dtype="<f4", offset=HEADER.size)
            out = engine.convert(audio, pitch, amount)
            pipe.send_bytes(out.tobytes())
    except (EOFError, BrokenPipeError):
        pass
    except Exception as exc:
        try:
            pipe.send_bytes(("Error: " + str(exc))[:800].encode())
        except OSError:
            pass
    finally:
        pipe.close()


class Runtime:
    def __init__(self, folder, cancelled=lambda: False, ms=MS, strength=0.0):
        if ms not in BLOCKS:
            raise ValueError("Unsupported buffer duration")
        self.ms = ms
        ctx = mp.get_context("spawn")
        self.folder = Path(folder)
        self.pipe, end = ctx.Pipe()
        self.proc = ctx.Process(target=_worker, args=(end, self.folder, ms, strength), daemon=True)
        self.proc.start()
        end.close()
        try:
            deadline = time.monotonic() + 90
            while not self.pipe.poll(0.1):
                if cancelled():
                    raise InterruptedError("Cancelled")
                if time.monotonic() > deadline:
                    raise TimeoutError("Voice warmup timed out")
            packet = self.pipe.recv_bytes()
            if packet.startswith(b"Error:"):
                raise RuntimeError(packet.decode(errors="replace"))
            # Only this worker sends the warmup handshake. All audio packets are raw float32.
            label, self.timings = json.loads(packet)
            if label != "ready" or not self.timings:
                raise RuntimeError("Voice failed to warm up")
        except Exception:
            self.close()
            raise

    def process(self, audio, ticket, pitch, amount):
        self.pipe.send_bytes(HEADER.pack(ticket, pitch, amount) + audio.tobytes())
        if not self.pipe.poll(2):
            # This worker may still respond later. Its reply must never be
            # mistaken for the first block of the next preview or call.
            self.close()
            raise TimeoutError("Voice stalled. Stop and reload it.")
        data = self.pipe.recv_bytes()
        if len(data) != self.ms * 48 * 4:
            raise RuntimeError(data.decode(errors="replace")[:220] or "Voice stopped")
        return np.frombuffer(data, "<f4")

    def close(self):
        try:
            if self.proc.is_alive():
                self.pipe.send_bytes(b"")
                self.proc.join(0.4)
        except OSError:
            pass
        finally:
            if self.proc.is_alive():
                self.proc.terminate()
                self.proc.join(2)
            self.pipe.close()
