"""WASAPI mic conversion with independent virtual and headphone mixes."""

import itertools
import queue
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd

from .effects import Tone
from .quality import Gain, assess_buffer, limit_mix, playback_delay
from .runtime import BLOCKS, MS

RATE = 48000
TICK = 480
TICKETS = itertools.count(1)
# Use perf_counter throughout. On Windows Python 3.12 the monotonic clock
# advances in ~15.6 ms steps, longer than a 10 ms WASAPI callback.


def devices():
    inputs, outputs, cable = {}, {}, {}
    for i, d in enumerate(sd.query_devices()):
        if sd.query_hostapis(d["hostapi"])["name"] != "Windows WASAPI":
            continue
        name = d["name"]
        low = name.lower()
        if "vb-audio" in low or "cable" in low:
            if low.startswith("cable input ") and d["max_output_channels"]:
                cable["send"] = i
            if low.startswith("cable output ") and d["max_input_channels"]:
                cable["receive"] = i
            continue
        if "steam streaming" in low or "stereo mix" in low:
            continue
        if d["max_input_channels"]:
            inputs[name] = i
        if d["max_output_channels"]:
            outputs[name] = i
    return inputs, outputs, cable


def stream_options(device, direction):
    d = sd.query_devices(device)
    return {
        "device": device,
        "samplerate": RATE,
        "blocksize": TICK,
        "channels": min(2, d[f"max_{direction}_channels"]),
        "dtype": "float32",
        "latency": "low",
        "extra_settings": sd.WasapiSettings(auto_convert=True),
    }


def _ticks(runtime):
    ms = getattr(runtime, "ms", MS)
    return (ms if ms in (10, *BLOCKS) else MS) // 10


class _Gate:
    """Open immediately, then keep quieter consonants without adding lookahead."""

    # Once speech begins, allow peaks 4 dB below the opening threshold.
    # Hold for 120 ms after the last such peak and release over 60 ms.
    _sustain = 10 ** (-4 / 20)
    _hold_ticks = 12
    _release_ticks = 6

    def __init__(self):
        self.hold = 0
        self.release = 0

    def process(self, x, threshold):
        cutoff = 10 ** (threshold / 20) * (self._sustain if self.release else 1)
        if threshold <= -90 or np.max(np.abs(x)) >= cutoff:
            self.hold = self._hold_ticks
            self.release = self._release_ticks
            return x
        if self.hold:
            self.hold -= 1
            return x
        if not self.release:
            return np.zeros_like(x)
        before = self.release / self._release_ticks
        self.release -= 1
        return x * np.linspace(before, self.release / self._release_ticks, len(x), dtype="f")


class Live:
    def __init__(self, runtime, pitch=0, strength=0.0, gain=1.0):
        self.runtime = runtime
        self.ticks = _ticks(runtime)
        self.pitch, self.strength, self.gain = pitch, strength, gain
        self.gate_db = -60.0
        self.brightness = 0.0
        self.board = None
        self.monitor_device = None
        self.hear_self = False
        self.sending = False
        self._monitor = deque(maxlen=3)
        self._swap = threading.Lock()
        self.input_level = self.output_level = 0.0
        self.times = deque(maxlen=100)
        self.misses = 0
        self.output_underruns = 0
        self._dropouts = deque(maxlen=2048)
        self.inbox = queue.Queue(maxsize=self.ticks + 3)
        self.outbox = deque(maxlen=self.ticks * 2 + 4)
        self.recovery = 0.0
        self.streams = []
        self.active = False
        self.muted = False
        self.ticket = next(TICKETS)
        self.error = ""
        self.primed = False
        self.begin = 0.0
        self.quiet = True
        self.thread = None
        self.last_input = self.last_output = 0.0

    def _miss(self):
        self.misses += 1
        self._dropouts.append(time.perf_counter())

    def performance(self):
        """Recent timings and dropouts for this voice, without blocking callbacks."""
        cutoff = time.perf_counter() - 10
        recent = sum(t >= cutoff for t in tuple(self._dropouts))
        return assess_buffer(10 * self.ticks, tuple(self.times), misses=recent)

    def switch(self, runtime, *, settings=None):
        """Keep devices and clip playback running. The caller owns both runtimes."""
        settings = dict(settings or {})
        if settings.keys() - {"pitch", "gain", "strength", "brightness", "gate_db"}:
            raise ValueError("Unknown voice setting")
        with self._swap:
            for key, value in settings.items():
                setattr(self, key, value)
            self.runtime = runtime
            self.ticks = _ticks(runtime)
            self.inbox = queue.Queue(maxsize=self.ticks + 3)
            self.outbox = deque(maxlen=self.ticks * 2 + 4)
            self.recovery = 0.0
            self.times.clear()
            self._dropouts.clear()
            self.flush()

    def start(self, mic, destination, *, send=False, inject=False):
        inputs, outputs, cable = devices()
        if send:
            if destination is None or destination != cable.get("send") or "receive" not in cable:
                raise ValueError("Select the VB-CABLE playback endpoint")
            if self.monitor_device is not None and self.monitor_device not in outputs.values():
                raise ValueError("Select physical headphones for monitoring")
        elif destination not in outputs.values():
            raise ValueError("Choose physical headphones for private preview")
        if not inject and mic not in inputs.values():
            raise ValueError("Select a physical microphone")
        self.sending = send
        self.active = True
        try:
            output = sd.OutputStream(callback=self.play, **stream_options(destination, "output"))
            self.streams.append(output)
            if send and self.monitor_device is not None:
                self.streams.append(
                    sd.OutputStream(
                        callback=self.monitor, **stream_options(self.monitor_device, "output")
                    )
                )
            if not inject:
                self.streams.append(
                    sd.InputStream(callback=self.capture, **stream_options(mic, "input"))
                )
            self.thread = threading.Thread(target=self._process, daemon=True)
            self.thread.start()
            self.last_input = self.last_output = time.perf_counter()
            for stream in self.streams:
                stream.start()
        except Exception:
            self.stop()
            raise

    def capture(self, data, frames, timing, status):
        self.last_input = time.perf_counter()
        ticket = self.ticket
        if not self.active or self.muted:
            return
        if status:
            self._miss()
        # Mono microphones are sometimes exposed as stereo with an empty right side.
        x = data[:, 0].copy()
        self.input_level = max(float(np.max(np.abs(x))), self.input_level * 0.89)
        try:
            self.inbox.put_nowait((ticket, x, self.last_input))
        except queue.Full:
            self._miss()
            self.flush()

    def _process(self):
        parts = []
        last = None
        try:
            while self.active:
                try:
                    ticket, part, when = self.inbox.get(timeout=0.01)
                except queue.Empty:
                    continue
                if last != ticket:
                    parts.clear()
                    last = ticket
                    gate = _Gate()
                    tone = Tone()
                    level = Gain()
                with self._swap:
                    if not self.active or ticket != self.ticket or self.muted:
                        continue
                    runtime, ticks = self.runtime, self.ticks
                    outbox = self.outbox
                    pitch, strength, gate_db = self.pitch, self.strength, self.gate_db
                parts.append(gate.process(part, gate_db))
                if len(parts) < ticks:
                    continue
                t = time.perf_counter()
                try:
                    converted = runtime.process(np.concatenate(parts), ticket, pitch, strength)
                except Exception:
                    if ticket != self.ticket:
                        continue
                    raise
                finally:
                    parts.clear()
                if not self.active or self.muted or ticket != self.ticket:
                    continue
                elapsed = 1000 * (time.perf_counter() - t)
                if time.perf_counter() - when > 0.175:
                    self._miss()
                    self.flush()
                    continue
                if converted.shape != (ticks * TICK,) or not np.isfinite(converted).all():
                    raise RuntimeError("Invalid audio. Voice muted.")
                # An all-zero block is the engine's idle fast path. It returns far
                # sooner than speech. Don't let it run the playback clock ahead.
                self.quiet = not np.any(converted)
                if self.quiet and ticks > 1:
                    continue
                self.times.append(elapsed)
                converted = tone.process(converted, self.brightness)
                converted = level.apply(converted, self.gain)
                # Include the priming reserve when bounding the queue. Otherwise
                # a fast follow-up block can cut the end of the preceding word.
                while len(outbox) > ticks + 3:
                    try:
                        outbox.popleft()
                    except IndexError:
                        break
                    self._miss()
                if not self.primed and not outbox:
                    history = (
                        list(self.times)[-48:]
                        if len(self.times) >= 8
                        else getattr(runtime, "timings", ())
                    )
                    now = time.perf_counter()
                    self.begin = now + playback_delay(
                        ticks, history, 1000 * (now - when), self.recovery
                    )
                for i in range(0, len(converted), TICK):
                    outbox.append((ticket, converted[i : i + TICK]))
        except Exception as exc:
            self.error = str(exc) or "Voice worker disconnected"
            self.active = False
            self.flush()

    def _voice(self):
        if not self.active or self.muted:
            return
        if not self.primed:
            if not self.outbox or self.last_output < self.begin:
                return
            self.primed = True
        try:
            ticket, x = self.outbox.popleft()
        except IndexError:
            if not self.quiet:
                self._miss()
                if self.ticks > 1:
                    self.recovery = min(0.012, self.recovery + 0.004)
            self.primed = False
            return
        if ticket == self.ticket and not self.muted and self.active:
            return (ticket, x)

    def _mix(self, out, frames, destination, voice):
        # Clips never pass through pitch, gate, mic volume, or the mic mute.
        out.fill(0)
        if not self.active:
            return
        try:
            mix = None if self.board is None else self.board.render(frames, destination)
            if voice is not None and voice[0] == self.ticket and not self.muted:
                mix = voice[1] if mix is None else mix + voice[1]
            if mix is None or not self.active:
                return
            if mix.shape != (frames,) or not np.isfinite(mix).all():
                raise ValueError("Invalid output mix")
            out[:] = limit_mix(mix)[:, None]
        except Exception as exc:
            out.fill(0)
            self.error = str(exc) or "Mixer failure"
            self.active = False
            self.flush()

    def play(self, out, frames, timing, status):
        self.last_output = time.perf_counter()
        self._check_output(status)
        voice = self._voice()
        if self.sending and self.hear_self and voice is not None:
            self._monitor.append(voice)
        self._mix(out, frames, "send" if self.sending else "local", voice)
        self.output_level = max(self.output_level * 0.89, float(np.max(np.abs(out))))

    def monitor(self, out, frames, timing, status):
        """Independent local clip cursor. Only processed mic frames can be heard."""
        self._check_output(status)
        voice = None
        if self.hear_self:
            try:
                voice = self._monitor.popleft()
            except IndexError:
                pass
        else:
            self._monitor.clear()
        self._mix(out, frames, "local", voice)

    def _check_output(self, status):
        if self.active and status and status.output_underflow:
            self.output_underruns += 1
            self._miss()

    def flush(self):
        self.ticket = next(TICKETS)
        self.quiet = True
        self.outbox.clear()
        self._monitor.clear()
        self.primed = False
        self.input_level = self.output_level = 0.0

    def mute(self, flag):
        self.muted = flag
        self.flush()

    def healthy(self):
        if time.perf_counter() - min(self.last_input, self.last_output) > 1.5 or not all(
            s.active for s in self.streams
        ):
            self.error = self.error or "Audio device disconnected. Choose the route again."
        return not self.error

    def stop(self):
        self.active = False
        self.flush()
        for stream in reversed(self.streams):
            try:
                stream.abort()
                stream.close()
            except sd.PortAudioError:
                pass
        self.streams.clear()
        if self.thread:
            self.thread.join(2.2)
