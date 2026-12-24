"""Twelve private local clips and independent headphone / cable playheads."""

import json
import re
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import RLock

import numpy as np

RATE = 48_000
PAD_COUNT = 12
MAX_SECONDS = 180
FORMATS = (".wav", ".mp3", ".ogg")
FADE = np.linspace(0, 1, RATE // 200, dtype="f")  # 5 ms crossfade


def decode(source):
    """Runs on the import thread, never on a PortAudio callback."""
    source = Path(source)
    if source.suffix.lower() not in FORMATS:
        raise ValueError("Choose a WAV, MP3 or OGG file.")
    import soundfile as sf

    with sf.SoundFile(str(source)) as stream:
        rate = stream.samplerate
        if stream.format not in ("WAV", "WAVEX", "RF64", "MP3", "MPEG", "OGG"):
            raise ValueError("The audio format must be WAV, MP3 or OGG.")
        if not 8000 <= rate <= 192000 or not 1 <= stream.channels <= 8:
            raise ValueError("Unsupported channel count or sample rate.")
        if not 0 < stream.frames <= MAX_SECONDS * rate:
            raise ValueError(f"Choose a clip up to {MAX_SECONDS // 60} minutes long.")
        # Bound multichannel scratch space even for high-rate source files.
        mono = np.empty(stream.frames, dtype="f")
        used = 0
        while used < len(mono):
            part = stream.read(min(len(mono) - used, 32768), dtype="float32", always_2d=True)
            if not len(part):
                break
            mono[used : used + len(part)] = part.mean(axis=1)
            used += len(part)
    if not used:
        raise ValueError("The clip is empty.")
    data = mono[:used]
    if rate != RATE:
        import soxr

        data = soxr.resample(data, rate, RATE)
    if not len(data) or not np.isfinite(data).all():
        raise ValueError("Invalid sample data.")
    return np.clip(data, -1.0, 1.0, out=data)


@dataclass(frozen=True, eq=False)
class Pad:
    name: str = ""
    filename: str = ""
    asset: str = ""
    gain: float = 1.0
    start: float = 0.0  # seconds, non-destructive
    end: float = 0.0
    loop: bool = False
    samples: np.ndarray | None = field(default=None, repr=False)

    @property
    def loaded(self):
        return self.samples is not None and len(self.samples) > 0

    @property
    def duration(self):
        return len(self.samples) / RATE if self.loaded else 0.0

    def checked(self):
        if not self.loaded or not 0 <= self.gain <= 2:
            raise ValueError("Invalid clip or volume.")
        if not (
            0 <= self.start < self.end <= self.duration
            and round(self.start * RATE) < round(self.end * RATE)
        ):
            raise ValueError("End must come after start and stay within the clip.")
        if not self.name.strip():
            raise ValueError("Give the pad a name.")
        self.samples.setflags(write=False)
        return self

    def record(self):
        return {k: v for k, v in vars(self).items() if k != "samples"} if self.loaded else None


@dataclass
class _Voice:
    data: np.ndarray
    loop: bool
    position: int = 0
    fade: int = len(FADE)

    def take(self, frames):
        end = self.position + frames
        if self.loop and end > len(self.data):
            block = np.take(self.data, np.arange(self.position, end), mode="wrap")
        else:
            block = self.data[self.position : end]
        self.position = end % len(self.data) if self.loop else end
        return block

    @property
    def done(self):
        return not self.loop and self.position >= len(self.data)


class _Route:
    def __init__(self):
        self.voices = {}
        self.tail = None

    def stop(self, index):
        self.voices.pop(index, None)
        if self.tail and self.tail[0] == index:
            self.tail = None

    def start(self, index, pad):
        self.stop(index)
        voice = _Voice(pad.samples[round(pad.start * RATE) : round(pad.end * RATE)], pad.loop)
        if len(self.voices) == 4:
            oldest = next(iter(self.voices))
            old = self.voices.pop(oldest).take(len(FADE))
            self.tail = oldest, old * (1 - FADE[: len(old)])
            voice.fade = 0
        self.voices[index] = voice

    def mix(self, frames, pads):
        out = np.zeros(frames, dtype="f")
        if self.tail:
            index, data = self.tail
            count = min(frames, len(data))
            out[:count] = data[:count] * pads[index].gain
            self.tail = (index, data[count:]) if len(data) > count else None
        for index, voice in tuple(self.voices.items()):
            part = voice.take(frames) * pads[index].gain
            if voice.fade < len(FADE):
                fade = FADE[voice.fade : voice.fade + len(part)]
                part[: len(fade)] *= fade
                voice.fade += len(fade)
            out[: len(part)] += part
            if voice.done:
                del self.voices[index]
        return out


class Board:
    """State changes synchronize with render. File operations never hold the mix lock."""

    def __init__(self, home, defaults=None):
        self.folder = Path(home) / "soundboard"
        self.file = self.folder / "board.json"
        self.pads = [Pad() for _ in range(PAD_COUNT)]
        self._routes = {"local": _Route(), "send": _Route()}
        self._lock = RLock()
        self.monitor = self.send_enabled = True
        self.volume = self.local_volume = self.send_volume = 1.0
        self.warning = ""
        if self.file.exists():
            self._restore()
        else:
            folder = (
                Path(defaults)
                if defaults is not None
                else Path(__file__).resolve().parents[1] / "assets" / "pads"
            )
            for i, src in enumerate(sorted(folder.glob("*.wav"))[:PAD_COUNT]):
                try:
                    name = (
                        re.sub(r"^\d+[-_ ]*", "", src.stem)
                        .replace("_", " ")
                        .replace("-", " ")
                        .strip()
                    )
                    self.put(i, replace(self.prepare(src), gain=0.5, name=(name or src.stem)[:64]))
                except (ValueError, RuntimeError, OSError):
                    self.warning = "Could not load one or more starter clips."

    def _restore(self):
        if not self.file.is_file():
            return
        try:
            info = json.loads(self.file.read_text("utf8"))
            self.monitor = info.get("monitor") is True
            self.send_enabled = info.get("send_enabled") is True
            for field_name in ("volume", "local_volume", "send_volume"):
                setattr(self, field_name, min(1.0, max(0.0, float(info.get(field_name, 1)))))
            for i, record in enumerate(info["pads"][:PAD_COUNT]):
                if not record:
                    continue
                try:
                    name = record["asset"]
                    if not re.fullmatch(r"[0-9a-f]{32}\.pcm", name):
                        raise ValueError("Invalid asset")
                    path = self.folder / name
                    if path.is_symlink() or not 0 < path.stat().st_size <= 4 * RATE * MAX_SECONDS:
                        raise ValueError("Invalid clip")
                    samples = np.fromfile(path, dtype="<f4")
                    if not np.isfinite(samples).all():
                        raise ValueError("Invalid samples")
                    self.pads[i] = Pad(samples=samples, **record).checked()
                except (KeyError, ValueError, TypeError, OSError):
                    self.warning = (
                        "A saved clip was missing or damaged. Drop it onto its pad again."
                    )
        except (OSError, TypeError, ValueError, KeyError, AttributeError):
            self.warning = "Could not read the saved soundboard."

    def save(self):
        data = {
            "monitor": self.monitor,
            "send_enabled": self.send_enabled,
            "volume": self.volume,
            "local_volume": self.local_volume,
            "send_volume": self.send_volume,
            "pads": [p.record() for p in self.pads],
        }
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = self.file.with_suffix(".tmp")
        temp.write_text(json.dumps(data, indent=2), "utf8")
        temp.replace(self.file)

    def prepare(self, source):
        """Decode and stage a private float32 copy. Commit with put on the UI thread."""
        source = Path(source)
        return self._stage(decode(source), source.stem, source.name)

    def add_recording(self, index, name, samples):
        """Store an owned copy of a processed mic check without overwriting a pad."""
        if not 0 <= index < len(self.pads) or self.pads[index].loaded:
            raise ValueError("Choose an empty pad.")
        if samples.ndim != 1 or not 0 < len(samples) <= RATE * MAX_SECONDS:
            raise ValueError("Invalid recording length.")
        clip = np.array(samples, dtype="f", copy=True)
        if not np.isfinite(clip).all() or np.max(np.abs(clip)) > 1:
            raise ValueError("Invalid recording samples.")
        self.put(index, self._stage(clip, name.strip(), ""))

    def _stage(self, samples, name, filename):
        pad = Pad(
            name[:64],
            filename,
            uuid.uuid4().hex + ".pcm",
            end=len(samples) / RATE,
            samples=samples,
        ).checked()
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / pad.asset
        try:
            samples.astype("<f4", copy=False).tofile(path)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return pad

    def put(self, index, pad):
        old = self.pads[index]
        if pad.loaded:
            pad.checked()
        with self._lock:
            self.stop(index)
            self.pads[index] = pad
        try:
            self.save()
        except OSError:
            with self._lock:
                self.pads[index] = old
            self.discard(pad)
            raise
        if old.asset != pad.asset:
            self.discard(old)

    def discard(self, pad):
        if re.fullmatch(r"[0-9a-f]{32}\.pcm", pad.asset) and not any(
            p.asset == pad.asset for p in self.pads
        ):
            (self.folder / pad.asset).unlink(missing_ok=True)

    def edit(self, index, *, name, start, end, gain, loop):
        self.put(
            index,
            replace(
                self.pads[index], name=name.strip()[:64], start=start, end=end, gain=gain, loop=loop
            ).checked(),
        )

    def remove(self, index):
        self.put(index, Pad())

    def routes(self, monitor, send_enabled):
        with self._lock:
            self.monitor, self.send_enabled = monitor, send_enabled
            if not monitor:
                self.stop_route("local")
            if not send_enabled:
                self.stop_route("send")
        self.save()

    def trigger(self, index, send=False, preview=False):
        with self._lock:
            pad = self.pads[index]
            if not pad.loaded:
                return False
            local = preview or self.monitor
            public = send and self.send_enabled and not preview
            self.stop(index)
            if local:
                self._routes["local"].start(index, pad)
            if public:
                self._routes["send"].start(index, pad)
            return bool(local or public)

    def render(self, frames, destination):
        with self._lock:
            result = self._routes[destination].mix(frames, self.pads)
            level = self.local_volume if destination == "local" else self.send_volume
            result *= self.volume * level
            return result

    def stop(self, index):
        with self._lock:
            for route in self._routes.values():
                route.stop(index)

    def stop_all(self):
        with self._lock:
            self._routes = {"local": _Route(), "send": _Route()}

    def stop_route(self, destination):
        with self._lock:
            self._routes[destination] = _Route()

    def active_for(self, destination):
        with self._lock:
            return set(self._routes[destination].voices)

    @property
    def active(self):
        with self._lock:
            return self.active_for("local") | self.active_for("send")

    def progress(self):
        with self._lock:
            return {
                i: voice.position / len(voice.data)
                for route in self._routes.values()
                for i, voice in route.voices.items()
            }
