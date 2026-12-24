"""Private A/B check. Only an explicit pad save persists a processed clip."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import sounddevice as sd
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .audio import RATE, TICK, TICKETS, _Gate, _ticks, devices, stream_options
from .effects import Tone, passes_natural, pitch_range
from .icons import DeviceBox, symbol
from .quality import limit_mix

LENGTH = 4 * RATE


def _physical_pair(mic, headphones):
    """Require explicit current physical IDs. Never use the Windows default."""
    inputs, outputs, cable = devices()
    names = []
    for selected, mapping in ((mic, inputs), (headphones, outputs)):
        name = next((n for n, i in mapping.items() if selected == i), "")
        if (
            type(selected) is not int
            or selected < 0
            or mic == headphones
            or selected in cable.values()
            or not name
            or any(
                word in name.casefold()
                for word in (
                    "virtual",
                    "cable",
                    "loopback",
                    "stereo mix",
                    "what u hear",
                    "voicemeeter",
                    "voicemod",
                    "steam streaming",
                    "obs capture",
                )
            )
        ):
            raise ValueError("Choose a physical microphone and headphones in Audio settings.")
        names.append(name)
    return tuple(names)


def _levels(dry, wet):
    """Measure the same 10 ms peaks as the live gate and leave output headroom."""
    peaks = np.max(np.abs(dry.reshape(-1, TICK)), axis=1)
    floor = np.percentile(peaks[10:85], 85)
    speech = np.percentile(peaks[110:], 85)
    if speech <= max(0.001, 2.5 * floor):
        return {}, "Try again. Allow one quiet second, then speak closer to the microphone."
    if np.count_nonzero(np.abs(dry) > 0.997) >= 16:
        return {}, "The input clipped. Lower the microphone level and record again."
    if np.max(np.abs(wet[RATE:])) < 0.0001:
        return {}, "No processed sound. Lower the gate or check the selected voice."
    gate = int(np.clip(round(20 * np.log10(max(floor, 1e-6)) + 6), -75, -20))
    typical = np.percentile(np.abs(wet[RATE:]).reshape(-1, TICK).max(axis=1), 97)
    scale = min(0.55 / max(typical, 1e-6), 0.9 / np.max(np.abs(wet)))
    gain = int(np.clip(round(100 * scale), 1, 200))
    return {
        "gate_db": gate,
        "gain": gain,
    }, f"Suggested levels     •     Gate  {gate} dB     •     Volume  {gain}%"


def _convert(dry, runtime, options, cancelled):
    """Use a fresh generation of the selected voice with no board or device stream."""
    n = _ticks(runtime) * TICK
    gate, tone = _Gate(), Tone()
    pitch = options.get("pitch", 0)
    strength = options.get("strength", 0) / 100
    brightness = options.get("brightness", 0) / 100
    wet = np.empty_like(dry)
    ticket = next(TICKETS)
    for start in range(0, LENGTH, n):
        if cancelled.is_set():
            if start == 0:
                raise InterruptedError("Cancelled")
            break
        chunk = dry[start : start + n]
        data = np.zeros(n, "f")
        for offset in range(0, len(chunk), TICK):
            data[offset : offset + TICK] = gate.process(
                chunk[offset : offset + TICK], options.get("gate_db", -60)
            )
        block = runtime.process(data, ticket, pitch, strength)
        if block.shape != (n,) or not np.isfinite(block).all():
            raise ValueError("The voice returned invalid samples. Reload it before trying again.")
        wet[start : start + n] = tone.process(block, brightness)[: len(chunk)]
    # Drop input history from the shared engine without closing or replacing it.
    runtime.process(np.zeros(n, "f"), next(TICKETS), pitch, strength)
    if cancelled.is_set():
        wet.fill(0)
        raise InterruptedError("Cancelled")
    recommendation, message = _levels(dry, wet)
    wet *= options.get("gain", 100) / 100
    return limit_mix(wet), recommendation, message


def _label(text, style="sub"):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName(style)
    return label


def _match_gain(source, other):
    """Match speech RMS for headphone playback by attenuating only the louder take."""
    level, target = (np.sqrt(np.mean(np.square(x[RATE:]))) for x in (source, other))
    if min(level, target) < 1e-5:
        return 1.0
    return min(1.0, float(target / level))


class _Renderer:
    """One borrowed main voice and at most one owned alternate, used serially."""

    def __init__(self, key, runtime, load_voice):
        self.key, self.runtime, self.load_voice = key, runtime, load_voice
        self.alternate = None
        self.alternate_key = None

    def render(self, key, dry, options, cancelled):
        if key == self.key:
            return _convert(dry, self.runtime, options, cancelled)
        if key != self.alternate_key or self.alternate is None:
            self.close()
            self.alternate = self.load_voice(key, cancelled.is_set)
            self.alternate_key = key
        try:
            return _convert(dry, self.alternate, options, cancelled)
        except Exception:
            self.close()
            raise

    def close(self):
        if self.alternate is not None:
            self.alternate.close()
            self.alternate = None


class Checkup(QDialog):
    """Caller must stop live processing and keep the shared runtime idle during exec()."""

    def __init__(
        self,
        parent,
        mic,
        headphones,
        runtime,
        options,
        *,
        key=None,
        voices=None,
        preferences=None,
        load_voice=None,
        board_page=None,
    ):
        super().__init__(parent)
        self.mic, self.headphones = mic, headphones
        self.runtime = runtime
        self.renderer = _Renderer(key, runtime, load_voice)
        self.board_page = board_page
        self.selected_key = key
        self.defaults = dict(preferences or {})
        self.defaults[key] = {**self.defaults.get(key, {}), **options}
        self.edits = {}
        self.recommendation = {}
        self._suggested = {}
        self.dry = self.wet = None
        self.stream = self.future = self.pair = None
        self.cancelled = threading.Event()
        self.executor = ThreadPoolExecutor(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.timeout.connect(self._process)
        self.phase = ""
        self.setWindowTitle("Microphone check")
        self.setModal(True)
        self.setFixedWidth(556)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(_label("Private mic check", "head"))
        layout.addWidget(
            _label(
                "Stay quiet for one second, then speak for three. Try different voices on the same take."
            )
        )
        card = QFrame()
        card.setObjectName("card")
        body = QVBoxLayout(card)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(10)
        header = QHBoxLayout()
        self.status = _label("Ready to record", "number")
        header.addWidget(self.status, 1)
        self.record = self._button("Record 4 seconds", self._begin_record, "primary")
        header.addWidget(self.record)
        body.addLayout(header)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, LENGTH)
        body.addWidget(self.progress)
        selector = QHBoxLayout()
        self.voice = DeviceBox()
        self.voice.setAccessibleName("Voice to compare")
        self.voice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for ident, name in (voices or {key: "My preset"}).items():
            self.voice.addItem(name, ident)
            if ident == key:
                self.voice.setCurrentIndex(self.voice.count() - 1)
        self.match = QCheckBox("Match playback levels")
        self.match.setToolTip(
            "Quiet the louder recording for comparison. Saved clips keep their own volume."
        )
        selector.addWidget(self.voice, 1)
        selector.addWidget(self.match)
        body.addLayout(selector)
        self.dials = {}
        tuning = QHBoxLayout()
        tuning.setSpacing(16)
        for ident, name, low, high, default in (
            ("pitch", "Pitch", -12, 12, 0),
            ("brightness", "Brightness", -100, 100, 0),
            ("gain", "Volume", 0, 200, 100),
        ):
            column = QVBoxLayout()
            column.setSpacing(2)
            title = QHBoxLayout()
            title.addWidget(_label(name))
            title.addStretch()
            value = _label("", "number")
            value.setWordWrap(False)
            title.addWidget(value)
            column.addLayout(title)
            dial = QSlider(Qt.Orientation.Horizontal)
            dial.setRange(low, high)
            dial.setAccessibleName(name)
            self.dials[ident] = (dial, value, default)
            dial.valueChanged.connect(self._tune)
            dial.sliderReleased.connect(self._tune)
            column.addWidget(dial)
            tuning.addLayout(column, 1)
        body.addLayout(tuning)
        row = QHBoxLayout()
        self.original = self._button("Play original", lambda: self._replay(False))
        self.changed = self._button("Play changed", lambda: self._replay(True))
        for playback in (self.original, self.changed):
            playback.setIcon(symbol("headphones"))
        row.addWidget(self.original)
        row.addWidget(self.changed)
        body.addLayout(row)
        self.note = _label("")
        body.addWidget(self.note)
        layout.addWidget(card)
        if self.board_page is not None:
            self.clips = QWidget()
            clips = QHBoxLayout(self.clips)
            clips.setContentsMargins(0, 0, 0, 0)
            self.clip_name = QLineEdit()
            self.clip_name.setAccessibleName("Clip name")
            self.clip_name.setMaxLength(64)
            clips.addWidget(self.clip_name, 1)
            self.pad = DeviceBox()
            self.pad.setAccessibleName("Empty soundboard pad")
            clips.addWidget(self.pad)
            self.add_clip = self._button("Add to soundboard", self._save_clip, "add")
            self.add_clip.setToolTip(
                "Save the last three seconds of the selected voice on this PC."
            )
            clips.addWidget(self.add_clip)
            self._pads()
            layout.addWidget(self.clips)
        self.route = _label("")
        layout.addWidget(self.route)
        privacy = "Headphones only. Closing clears the take."
        if self.board_page is not None:
            privacy += " If you add a pad, it keeps the last three seconds with this voice."
        layout.addWidget(_label(privacy))
        footer = QHBoxLayout()
        footer.addWidget(self._button("Close", self.reject))
        footer.addStretch()
        self.use = self._button("Apply voice", self.accept, "primary")
        self.apply = self._button("Apply voice + levels", self._accept_levels)
        footer.addWidget(self.apply)
        footer.addWidget(self.use)
        layout.addLayout(footer)
        try:
            self.pair = _physical_pair(mic, headphones)
            self.route.setToolTip(f"From  {self.pair[0]}\nTo  {self.pair[1]}")
            self.route.setText(
                f"{self.pair[0].split(' (')[0]}    →    {self.pair[1].split(' (')[0]}"
            )
        except Exception as exc:  # noqa: BLE001 - device enumeration can fail inside a driver
            self.status.setText(str(exc))
        self.voice.currentIndexChanged.connect(self._select)
        self._select()

    @staticmethod
    def _button(text, callback, kind=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setObjectName(kind)
        button.clicked.connect(callback)
        return button

    def _controls(self):
        idle = not self.phase
        ready = idle and self.wet is not None
        self.record.setEnabled(self.pair is not None and self.runtime is not None)
        self.record.setText(
            "Stop" if self.phase else "Record again" if self.dry is not None else "Record 4 seconds"
        )
        self.voice.setEnabled(idle and self.voice.count() > 1)
        for dial, _, _ in self.dials.values():
            dial.setEnabled(idle)
        self.match.setEnabled(ready)
        captured = self.dry is not None and self.phase != "record"
        self.original.setVisible(captured)
        self.changed.setVisible(captured)
        self.progress.setVisible(self.phase in ("record", "original", "changed"))
        self.note.setVisible(bool(self.note.text()) and self.dry is not None)
        self.apply.setVisible(bool(self._suggested))
        self.use.setVisible(captured)
        self.original.setEnabled(idle and captured and not self.debounce.isActive())
        self.changed.setEnabled(ready)
        self.apply.setEnabled(ready and bool(self._suggested))
        self.use.setEnabled(ready)
        if self.board_page is not None:
            self.clips.setVisible(captured)
            self.add_clip.setEnabled(
                ready and self.pad.currentData() is not None and bool(np.any(self.wet[RATE:]))
            )

    def _select(self):
        self.selected_key = self.voice.currentData()
        self.options = self.edits.setdefault(
            self.selected_key, dict(self.defaults.get(self.selected_key, {}))
        )
        low, high, self.base_pitch = pitch_range(self.selected_key, self.options.get("params"))
        for ident, (dial, _, default) in self.dials.items():
            dial.blockSignals(True)
            if ident == "pitch":
                dial.setRange(low, high)
            dial.setValue(self.options.get(ident, default))
            dial.blockSignals(False)
        if self.board_page is not None:
            self.clip_name.setPlaceholderText(self.voice.currentText()[:59] + " clip")
        self._tune()

    def _tune(self):
        for ident, (dial, label, _) in self.dials.items():
            self.options[ident] = dial.value()
            if ident == "pitch":
                total = self.base_pitch + dial.value()
                label.setText(f"{total:+} st" if total else "0 st")
                dial.setToolTip(
                    f"Total pitch in semitones. Preset {self.base_pitch:+}, adjustment {dial.value():+}."
                )
            else:
                label.setText(f"{dial.value()}%")
        own = passes_natural(self.selected_key, self.options["pitch"], self.options.get("params"))
        self.changed.setText("Play natural voice" if own else "Play changed")
        if self.dry is not None:
            self._clear_wet()
            self.status.setText("Updating voice…")
            self.debounce.start(250)
        self._controls()

    def _pads(self):
        self.pad.clear()
        for index in self.board_page.empty_pads():
            self.pad.addItem(f"Pad {index + 1:02d}", index)
        if not self.pad.count():
            self.pad.addItem("No free pads")

    def _save_clip(self):
        index = self.pad.currentData()
        if self.phase or self.wet is None or index is None:
            return
        name = self.clip_name.text().strip() or self.clip_name.placeholderText()
        try:
            self.board_page.add_recording(index, name, self.wet[RATE:])
            self.status.setText(f"Saved to pad {index + 1:02d}")
            self.clip_name.clear()
        except (ValueError, OSError) as exc:
            self.status.setText(f"Could not save clip. {str(exc)[:100]}")
        self._pads()
        self._controls()

    def _accept_levels(self):
        self.recommendation = self._suggested.copy()
        self.accept()

    def _begin_record(self):
        if self.phase:
            self._stop()
            self.status.setText("Stopped")
            return
        self._clear()
        self.dry = np.empty(LENGTH, "f")
        self.note.setText("Wait for the prompt before speaking.")
        self._open("record", self.mic, "input", self._capture)

    def _replay(self, changed):
        if self.phase or (self.wet if changed else self.dry) is None:
            return
        self.playback_gain = 1.0
        if self.match.isChecked() and self.wet is not None:
            source, other = (self.wet, self.dry) if changed else (self.dry, self.wet)
            self.playback_gain = _match_gain(source, other)
        self._open("changed" if changed else "original", self.headphones, "output", self._play)

    def _process(self):
        if self.phase or self.dry is None:
            return
        if any(dial.isSliderDown() for dial, _, _ in self.dials.values()):
            return
        self.phase = "processing"
        self.status.setText("Processing on this PC…")
        self.note.setText("Preparing the two clips for comparison…")
        self.cancelled.clear()
        self.future = self.executor.submit(
            self.renderer.render, self.selected_key, self.dry, dict(self.options), self.cancelled
        )
        self._controls()
        self.timer.start(25)

    def _open(self, phase, device, direction, callback):
        self.phase = phase
        self.position = 0
        self.progress.setValue(0)
        self.fault = ""
        self._controls()
        try:
            if _physical_pair(self.mic, self.headphones) != self.pair:
                raise ValueError("Devices changed. Close this window and select them again.")
            cls = sd.InputStream if direction == "input" else sd.OutputStream
            self.stream = cls(callback=callback, **stream_options(device, direction))
            self.stream.start()
            self.deadline = time.monotonic() + 6
            self.status.setText(
                {
                    "record": "Stay quiet…",
                    "original": "Playing original",
                    "changed": "Playing preset",
                }[phase]
            )
            self.timer.start(25)
        except Exception as exc:  # noqa: BLE001 - always close a failed device stream
            self._stop()
            self.status.setText(str(exc)[:170])

    def _capture(self, data, frames, timing, status):
        if status:
            self.fault = "Microphone interruption. Please try again."
            raise sd.CallbackAbort
        n = min(frames, LENGTH - self.position)
        self.dry[self.position : self.position + n] = data[:n, 0]
        self.position += n
        if self.position == LENGTH:
            raise sd.CallbackStop

    def _play(self, output, frames, timing, status):
        output.fill(0)
        samples = self.dry if self.phase == "original" else self.wet
        if samples is None or self.phase not in ("changed", "original"):
            raise sd.CallbackAbort
        n = min(frames, LENGTH - self.position)
        output[:n] = samples[self.position : self.position + n, None]
        if self.playback_gain != 1:
            output[:n] *= self.playback_gain
        self.position += n
        if self.position == LENGTH:
            raise sd.CallbackStop

    def _tick(self):
        try:
            if self.future is not None:
                if not self.future.done():
                    return
                self.wet, self._suggested, message = self.future.result()
                self.note.setText(message)
                self.status.setText("Ready to compare")
                self.future = None
                self.phase = ""
                self.timer.stop()
                self._controls()
                return
            if self.stream is None:
                return
            self.progress.setValue(self.position)
            if self.fault or time.monotonic() > self.deadline:
                raise RuntimeError(self.fault or "The audio device stopped responding.")
            if self.stream.active:
                if self.phase == "record" and self.position >= RATE:
                    self.status.setText("Speak now")
                return
            if self.position != LENGTH:
                raise RuntimeError("The device disconnected. Please select it again.")
            self.stream.close()
            self.stream = None
            if self.phase == "record":
                if not np.isfinite(self.dry).all():
                    raise ValueError("Invalid microphone input.")
                self.phase = ""
                self._process()
            else:
                self.status.setText("Ready to compare")
                self._stop()
        except Exception as exc:  # noqa: BLE001 - surface worker errors without falling back to raw speech
            self._stop()
            self.status.setText(str(exc)[:170] or "Audio check failed.")

    def _clear_wet(self):
        if self.wet is not None:
            self.wet.fill(0)
            self.wet = None
        self._suggested = {}
        self.note.clear()

    def _clear(self):
        self.debounce.stop()
        self._clear_wet()
        if self.dry is not None:
            self.dry.fill(0)
            self.dry = None

    def _stop(self):
        self.timer.stop()
        if self.stream is not None:
            self.stream.close(ignore_errors=True)
            self.stream = None
        if self.future is not None:
            self.cancelled.set()
            if self.future.exception() is None:
                self.future.result()[0].fill(0)
            self.future = None
        if self.phase == "record":
            self._clear()
        elif self.phase == "processing":
            self._clear_wet()
        self.phase = ""
        self._controls()

    def done(self, result):
        self._stop()
        self.executor.shutdown(wait=True, cancel_futures=True)
        self._clear()
        self.renderer.close()
        if result == self.DialogCode.Accepted:
            original = self.defaults.get(self.selected_key, {})
            for ident, (dial, _, default) in self.dials.items():
                if dial.value() != original.get(ident, default):
                    self.recommendation.setdefault(ident, dial.value())
        super().done(result)
