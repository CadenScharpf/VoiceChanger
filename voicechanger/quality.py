"""Short, causal fixes shared by the live mix and the private mic check."""

import numpy as np


def fix_octaves(track):
    """Correct only isolated octave errors bracketed by two agreeing voiced frames.

    The model already supplies context on both sides of the output window.
    Do not bridge a gap in voicing, flatten a pitch slide or delay playback.
    """
    left, center, right = track[:-2], track[1:-1], track[2:]
    middle = (left + right) * 0.5
    stable = (middle > 0) & (np.abs(left - right) <= 0.10 * middle)
    high = np.abs(center * 0.5 - middle) <= 0.09 * middle
    low = np.abs(center * 2 - middle) <= 0.09 * middle
    keep = stable & (high | low)
    center[keep] = middle[keep]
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

    Budget for the 90th percentile plus half a callback. A block which has
    already taken that long is ready immediately. Bound extra waiting even
    after glitches, and keep the 10 ms DSP route unbuffered.
    """
    if ticks == 1:
        return 0.0
    history = sorted(timings) if isinstance(timings, (list, tuple)) else []
    if len(history) < 3:
        return 0.015
    budget = history[int((len(history) - 1) * 0.90)] + 5
    # Recovery is a floor, not another delay on top of the measured jitter.
    # Even under load, never exceed the former fixed AI startup delay.
    return min(0.015, max(0, recovery, (budget - elapsed) / 1000))
