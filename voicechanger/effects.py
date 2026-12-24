"""Streaming voice effects. Only microphone samples enter this graph."""

from math import exp, pi

import numpy as np
from scipy.signal import butter, lfilter

RATE = 48_000
HOP = 480
EFFECTS = {
    "natural": "Natural",
    "radio": "Radio",
    "robot": "Robot",
    "demonic": "Demonic",
    "helium": "Helium",
    "deep": "Deep",
    "echo": "Echo",
    "megaphone": "Megaphone",
    "high": "High",
    "custom": "Custom",
}

_PITCH = {"deep": -5, "demonic": -8, "high": 5, "helium": 9}
_DEFAULT_CHAIN = ("radio", "echo")
_SAMPLE_TIMES = np.arange(HOP, dtype=np.float32) / RATE
_BANDS = {
    "radio": butter(2, (350, 3200), "bandpass", fs=RATE),
    "megaphone": butter(2, (610, 2300), "bandpass", fs=RATE),
    "demonic": butter(2, 3600, "lowpass", fs=RATE),
}


def _bound(value, low, high):
    value = float(value)
    if not np.isfinite(value):
        raise ValueError("Effect values must be finite")
    return min(high, max(low, value))


def _chain(key, params):
    if key != "custom":
        return (key,)
    return tuple((params or {}).get("chain", _DEFAULT_CHAIN))


def pitch_range(key, params=None):
    """Return (minimum adjustment, maximum adjustment, preset semitones).

    A chain has one pitch shifter. Collapse its stage offsets to a playable
    base shift first, so every step offered by the slider changes the sound.
    Non-effect keys are AI voices, which have no preset offset.
    """
    base = sum(_PITCH.get(stage, 0) for stage in _chain(key, params))
    base = max(-12, min(12, base))
    return max(-12, -12 - base), min(12, 12 - base), base


def passes_natural(key, pitch=0, params=None):
    """True if the effect path passes the original voice before common EQ/level."""
    if key not in EFFECTS:
        return False
    if (params or {}).get("mix", 1) <= 0:
        return True
    # Natural and High are the only stages with no processing after pitch.
    low, high, base = pitch_range(key, params)
    return base + _bound(pitch, low, high) == 0 and all(
        stage in ("natural", "high") for stage in _chain(key, params)
    )


class Tone:
    """Gain above a 1.6 kHz crossover. The control is bipolar."""

    _pole = exp(-2 * pi * 1600 / RATE)

    def __init__(self):
        self.memory = [0.0]

    def process(self, x, amount):
        if not amount:
            return x
        bass, self.memory = lfilter([1 - self._pole], [1, -self._pole], x, zi=self.memory)
        return (bass + (x - bass) * 2 ** (1.5 * _bound(amount, -1, 1))).astype("f")


class _Pitch:
    """Resample a short grain, then align it to the previous tail to preserve duration.

    Each 10 ms output hop consumes exactly one input hop. The 5 ms overlap
    searches +/-10 ms of source history, keeping shifts independent of run time.
    """

    overlap = HOP // 2
    _fade = (0.5 - 0.5 * np.cos(np.linspace(0, pi, overlap))).astype("f")

    def __init__(self):
        self.history = np.zeros(HOP * 6, dtype="f")
        self.tail = np.zeros(self.overlap, dtype="f")
        self.ratio = 0

    def process(self, x, shift):
        ratio = 2 ** (_bound(shift, -12, 12) / 12)
        self.history[:-HOP] = self.history[HOP:]
        self.history[-HOP:] = x
        if ratio == 1:
            self.tail.fill(0)
            return x
        if ratio != self.ratio:
            self.ratio = ratio
            self.radius = round(HOP / ratio)
            n = HOP + self.overlap + 2 * self.radius
            coords = len(self.history) - 2 - np.arange(n - 1, -1, -1) * ratio
            self.left = coords.astype(np.int32)
            self.fraction = (coords - self.left).astype("f")
            self.penalty = np.linspace(-1, 1, 2 * self.radius + 1, dtype="f") ** 2 * 0.12
        grain = self.history[self.left]
        grain += self.fraction * (self.history[self.left + 1] - grain)
        match = grain[: self.overlap + 2 * self.radius]
        power = np.cumsum(np.r_[0.0, match * match], dtype=np.float64)
        power = power[self.overlap :] - power[: -self.overlap]
        corr = np.correlate(match, self.tail)
        score = corr / np.sqrt(np.maximum(1e-12, power * np.dot(self.tail, self.tail)))
        start = int(np.argmax(score - self.penalty))
        output = grain[start : start + HOP]
        output[: self.overlap] = self.tail + self._fade * (output[: self.overlap] - self.tail)
        self.tail[:] = grain[start + HOP : start + HOP + self.overlap]
        return output


class _Stage:
    def __init__(self, name):
        self.name = name
        self.tone = Tone()
        self.phase = 0.0
        self.memory = None
        self.delay = None
        self.cursor = 0
        if name in _BANDS:
            b, a = _BANDS[name]
            self.memory = np.zeros(max(len(a), len(b)) - 1)

    def _echo(self, x, ms, feedback, amount):
        length = max(HOP, round(ms * RATE / 1000))
        if self.delay is None or len(self.delay) != length:
            self.delay = np.zeros(length, dtype="f")
            self.cursor = 0
        first = min(HOP, length - self.cursor)
        delayed = np.empty_like(x)
        delayed[:first] = self.delay[self.cursor : self.cursor + first]
        delayed[first:] = self.delay[: HOP - first]
        updated = x + delayed * feedback
        self.delay[self.cursor : self.cursor + first] = updated[:first]
        self.delay[: HOP - first] = updated[first:]
        self.cursor = (self.cursor + HOP) % length
        return x + delayed * amount

    def _modulate(self, x, hz, depth):
        modulation = np.cos(2 * pi * (self.phase + hz * _SAMPLE_TIMES))
        self.phase = (self.phase + hz * HOP / RATE) % 1
        return x * (1 - depth + modulation * depth)

    def process(self, x, params):
        name = self.name
        drive = params["drive"]
        if name in _BANDS:
            x, self.memory = lfilter(*_BANDS[name], x, zi=self.memory)
            x = x.astype("f")
        if name == "radio":
            return 0.46 * np.tanh((2.4 + 6 * drive) * x)
        if name == "megaphone":
            x = 0.36 * np.tanh((4 + 14 * drive) * x)
            return self._echo(x, 42, 0.19, 0.27)
        if name == "robot":
            x = self._modulate(x, params["robot_hz"], 0.91)
            return np.tanh((1.5 + 1.3 * drive) * x)
        if name == "demonic":
            x = self._modulate(x, 23, 0.27)
            return self._echo(0.62 * np.tanh((2 + drive * 4) * x), 93, 0.3, 0.32)
        if name == "helium":
            return self.tone.process(x, 0.53)
        if name == "deep":
            return self.tone.process(x, -0.44) * 1.13
        if name == "echo":
            return self._echo(x, params["delay_ms"], params["feedback"], 0.52)
        return x


class EffectRuntime:
    """Drop-in 10 ms runtime. Parameters are swapped atomically between hops."""

    ms = 10
    timings = (0.0,)

    def __init__(self, key, params=None):
        if key not in EFFECTS:
            raise ValueError("Unknown effect")
        self.key = key
        self._state = None
        self._closed = False
        self.params = {}
        self.set_params(params or {})

    def set_params(self, params):
        merged = {**self.params, **params}
        chain = _chain(self.key, merged)
        if not 1 <= len(chain) <= 16 or any(k == "custom" or k not in EFFECTS for k in chain):
            raise ValueError("Choose one to sixteen built-in effects")
        self.params = {
            "chain": chain,
            "mix": _bound(merged.get("mix", 1.0), 0, 1),
            "drive": _bound(merged.get("drive", 0.5), 0, 1),
            "delay_ms": _bound(merged.get("delay_ms", 230), 40, 600),
            "feedback": _bound(merged.get("feedback", 0.35), 0, 0.75),
            "robot_hz": _bound(merged.get("robot_hz", 67), 20, 150),
        }

    def process(self, audio, ticket, pitch=0, strength=0):
        if self._closed:
            raise RuntimeError("Effect was closed")
        dry = np.asarray(audio, dtype="f")
        if dry.shape != (HOP,):
            raise ValueError("Effects require a 10 ms mono frame")
        params = self.params
        state = (ticket, params["chain"])
        if self._state != state:
            self._pitch = _Pitch()
            self._stages = [_Stage(key) for key in params["chain"]]
            self._low, self._high, self._offset = pitch_range(self.key, params)
            self._state = state
        wet = self._pitch.process(dry, _bound(pitch, self._low, self._high) + self._offset)
        for stage in self._stages:
            wet = stage.process(wet, params)
        return dry * (1 - params["mix"]) + wet * params["mix"]

    def close(self):
        self._closed = True
        self._state = None
        self._stages = []
        self._pitch = None
