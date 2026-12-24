"""Short, opt-in VB-CABLE test. No physical microphone or speaker stream."""

from pathlib import Path
from time import perf_counter

import numpy as np
from scipy.signal import correlate

from .audio import RATE, devices, stream_options
from .board import decode


def matches_clip(reference, received):
    """Reject silence and unrelated desktop sounds, allowing delay and gain."""
    if len(received) < len(reference) or not np.isfinite(received).all():
        return False
    score = correlate(received, reference, mode="valid", method="fft")
    pos = int(np.argmax(score))
    segment = received[pos : pos + len(reference)]
    energy = np.linalg.norm(segment) * np.linalg.norm(reference)
    return bool(energy > 1e-5 and score[pos] > 0.6 * energy)


class CableCheck:
    def __init__(self):
        self.streams = []
        self.data = np.zeros(3 * RATE, dtype="f")
        self.read = self.written = 0
        self.start_at = None
        self.clip = (
            decode(Path(__file__).resolve().parents[1] / "assets/pads/Spring.wav")[:RATE] * 0.2
        )

    def start(self, expected):
        import sounddevice as sd

        _, _, pair = devices()
        if pair != expected or set(pair) != {"send", "receive"}:
            raise ValueError("The cable changed. Rescan before testing.")
        try:
            self.streams.append(
                sd.InputStream(callback=self.capture, **stream_options(pair["receive"], "input"))
            )
            self.streams.append(
                sd.OutputStream(callback=self.play, **stream_options(pair["send"], "output"))
            )
            self.deadline = perf_counter() + 4
            for stream in self.streams:
                stream.start()
        except Exception:
            self.stop()
            raise

    def capture(self, data, frames, timing, status):
        count = min(frames, len(self.data) - self.read)
        self.data[self.read : self.read + count] = data[:count, 0]
        self.read += count

    def play(self, out, frames, timing, status):
        out.fill(0)
        if self.start_at is None:
            return
        count = min(frames, len(self.clip) - self.written)
        out[:count] = self.clip[self.written : self.written + count, None]
        self.written += count

    def poll(self):
        if perf_counter() > self.deadline or not all(stream.active for stream in self.streams):
            return "Cable unavailable. Close other audio apps and rescan."
        if self.start_at is None and self.read >= RATE // 3:
            if np.max(np.abs(self.data[: self.read])) > 0.0001:
                return "The cable is already carrying audio. Stop other sources before testing."
            self.start_at = self.read
        if self.start_at is not None and self.read >= self.start_at + len(self.clip) + RATE // 2:
            if matches_clip(self.clip, self.data[self.start_at : self.read]):
                return "Verified. Spring reached CABLE Output. Check Discord’s input next."
            return "Spring did not reach CABLE Output clearly. Check cable levels and rescan."

    def stop(self):
        self.start_at = None
        for stream in reversed(self.streams):
            try:
                stream.abort()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        self.streams.clear()
        self.data.fill(0)
        self.read = self.written = 0
