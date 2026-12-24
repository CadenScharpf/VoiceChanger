"""Short, causal fixes shared by the live mix and the private mic check."""

from dataclasses import dataclass
from math import ceil, isfinite

import numpy as np

from .runtime import BLOCKS


@dataclass(frozen=True)
class BufferReport:
    """Processing times in ms. An over-budget block need not cause an audible dropout."""

    p50: float
    p95: float
    peak: float
    overruns: int
    misses: int
    stable: bool
    recommendation: str

    @property
    def jitter(self):
        return self.p95 - self.p50


def assess_buffer(ms, timings, *, misses=0):
    """Use the slow tail of the distribution and actual dropouts, not the average.

    Nearest-rank p95 retains the slowest block for short warmups. For longer
    runs, tolerate an occasional spike inside the budget, never a deadline miss.
    """
    values = sorted(timings)
    if ms <= 0 or not isfinite(ms) or any(t < 0 or not isfinite(t) for t in values):
        raise ValueError("Invalid buffer measurement")
    if not values and not misses:
        return BufferReport(0, 0, 0, 0, 0, False, "Waiting for audio.")
    n = len(values)
    p50 = (values[(n - 1) // 2] + values[n // 2]) / 2 if n else 0
    p95 = values[ceil(n * 0.95) - 1] if n else 0
    peak = values[-1] if n else 0
    overruns = sum(t > ms for t in values)
    stable = p95 <= 0.85 * ms and not overruns and not misses
    if stable:
        hint = "Good processing headroom."
    elif ms < BLOCKS[0] or not n:
        hint = "Check the audio device and reduce system load."
    elif ms < BLOCKS[-1]:
        larger = next(size for size in BLOCKS if size > ms)
        hint = f"Try the {larger} ms buffer when stopped."
    else:
        hint = "Reduce GPU load or try a built-in effect."
    return BufferReport(p50, p95, peak, overruns, misses, stable, hint)


class DecoderTail:
    """Drain the overlap for two blocks, then skip computation on exact silence.

    The mic gate already decided what to suppress. A second amplitude threshold
    here would discard quiet speech even when the user turned the gate off.
    """

    def __init__(self):
        self.remaining = 0

    def active(self, block):
        if np.any(block):
            self.remaining = 2
            return True
        if self.remaining:
            self.remaining -= 1
            return True
        return False


def fix_octaves(track):
    """Repair one-frame octave errors and very short dropouts on steady notes.

    The model already supplies context on both sides of the output window.
    Require two stable voiced frames on each side before filling a missing
    estimate. Leave longer gaps, onsets and pitch transitions alone.
    """
    left, center, right = track[:-2], track[1:-1], track[2:]
    middle = (left + right) * 0.5
    stable = (middle > 0) & (np.abs(left - right) <= 0.10 * middle)
    high = np.abs(center * 0.5 - middle) <= 0.09 * middle
    low = np.abs(center * 2 - middle) <= 0.09 * middle
    keep = stable & (high | low)
    center[keep] = middle[keep]
    if len(track) >= 5:
        before, left = track[:-4], track[1:-3]
        center, right, after = track[2:-2], track[3:-1], track[4:]
        lowest = np.minimum(np.minimum(before, left), np.minimum(right, after))
        highest = np.maximum(np.maximum(before, left), np.maximum(right, after))
        missing = (center == 0) & (lowest > 0) & (highest <= lowest * 1.04)
        center[missing] = (left[missing] + right[missing]) * 0.5
    return track


def limit_mix(samples):
    """Soft knee above 0.82. Ordinary speech stays linear without lookahead."""
    peak = np.max(np.abs(samples))
    if peak <= 0.82:
        return samples
    excess = np.maximum(np.abs(samples) - 0.82, 0)
    return np.copysign(np.minimum(np.abs(samples), 0.82) + 0.16 * np.tanh(excess / 0.16), samples)


class Gain:
    """Ease volume changes over 5 ms without carrying samples between routes."""

    _fade = np.linspace(0.0, 1.0, 240, dtype="f")

    def __init__(self):
        self.previous = None

    def apply(self, samples, volume):
        old, self.previous = self.previous, volume
        out = samples * volume
        if old is not None and old != volume:
            n = min(len(out), len(self._fade))
            out[:n] = samples[:n] * (old + self._fade[:n] * (volume - old))
        return out


def playback_delay(ticks, timings, elapsed, recovery=0):
    """Choose a start time from actual processing cost, not a fixed wait per word.

    Budget for p95 plus half a callback. Ignore the single largest spike
    during short warmups. Bound extra waiting even after glitches, and
    keep the 10 ms DSP route unbuffered.
    """
    if ticks == 1:
        return 0.0
    history = sorted(timings) if isinstance(timings, (list, tuple)) else []
    if len(history) < 3:
        return 0.015
    rank = min(len(history) - 1, ceil(len(history) * 0.95))
    budget = history[rank - 1] + 5
    # Recovery is a floor, not another delay on top of the measured jitter.
    # Even under load, never exceed the former fixed AI startup delay.
    return min(0.015, max(0, recovery, (budget - elapsed) / 1000))
