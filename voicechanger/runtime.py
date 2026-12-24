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
    def __init__(
        self, folder, cancelled=lambda: False, ms=MS, strength=0.0, *, benchmark_blocks=None
    ):
        if ms not in BLOCKS:
            raise ValueError("Unsupported buffer duration")
        if benchmark_blocks is not None and (
            type(benchmark_blocks) is not int or benchmark_blocks < 1
        ):
            raise ValueError("Choose a positive number of benchmark blocks")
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
            if benchmark_blocks is not None:
                self.timings = self._probe(benchmark_blocks, strength, cancelled)
        except Exception:
            self.close()
            raise

    def _probe(self, count, strength, cancelled):
        """Auto-tune only. Exercise the warmed worker at real capture cadence.

        Measure the round trip, including both pipe transfers. Use generation
        zero so the first preview or call always resets the model's history.
        No microphone, audio stream or recording is involved.
        """
        rng = np.random.default_rng(341)
        times = []
        due = time.perf_counter()
        for _ in range(count):
            data = rng.standard_normal(self.ms * 48, dtype="f") * 0.04
            delay = due - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            if cancelled():
                raise InterruptedError("Cancelled")
            start = time.perf_counter()
            out = self.process(data, 0, 0, strength)
            times.append(round((time.perf_counter() - start) * 1000, 2))
            if not np.isfinite(out).all() or not np.any(out):
                raise RuntimeError("No usable conversion output")
            due += self.ms / 1000
        return times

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
