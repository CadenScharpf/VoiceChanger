"""Private, memory-only A/B check for a disarmed voice runtime."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import sounddevice as sd
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from .audio import RATE, TICK, TICKETS, _Gate, _ticks, devices, stream_options
from .effects import Tone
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
    }, f"Suggested gate  {gate} dB     •     Output gain  {gain}%"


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


class Checkup(QDialog):
    """Caller must stop live processing and keep the shared runtime idle during exec()."""

    def __init__(self, parent, mic, headphones, runtime, options):
        super().__init__(parent)
        self.mic, self.headphones = mic, headphones
        self.runtime, self.options = runtime, dict(options)
        self.recommendation = {}
        self._suggested = {}
        self.dry = self.wet = None
        self.stream = self.future = self.pair = None
        self.cancelled = threading.Event()
        self.executor = ThreadPoolExecutor(1)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.phase = ""
        self.setWindowTitle("Microphone check")
        self.setModal(True)
        self.setFixedWidth(492)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 22)
        layout.setSpacing(13)
        layout.addWidget(_label("Private mic check", "head"))
        layout.addWidget(
            _label("Stay quiet for the first second. Then speak normally for three seconds.")
        )
        card = QFrame()
        card.setObjectName("card")
        body = QVBoxLayout(card)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(12)
        self.status = _label("Ready to record", "number")
        body.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, LENGTH)
        body.addWidget(self.progress)
        self.record = self._button("Record 4 seconds", self._begin_record, "primary")
        body.addWidget(self.record)
        row = QHBoxLayout()
        self.original = self._button("Play original", lambda: self._replay(False))
        self.changed = self._button("Play my preset", lambda: self._replay(True))
        row.addWidget(self.original)
        row.addWidget(self.changed)
        body.addLayout(row)
        self.note = _label("")
        body.addWidget(self.note)
        layout.addWidget(card)
        self.route = _label("")
        layout.addWidget(self.route)
        layout.addWidget(_label("Headphones only. Closing this window discards the recording."))
        footer = QHBoxLayout()
        footer.addWidget(self._button("Close", self.reject))
        footer.addStretch()
        self.apply = self._button("Apply suggested levels", self.accept, "primary")
        footer.addWidget(self.apply)
        layout.addLayout(footer)
        try:
            self.pair = _physical_pair(mic, headphones)
            self.route.setToolTip(f"From  {self.pair[0]}\nTo  {self.pair[1]}")
            self.route.setText(
                f"Mic    {self.pair[0].split(' (')[0]}\nOutput    {self.pair[1].split(' (')[0]}"
            )
        except Exception as exc:
            self.status.setText(str(exc))
        self._controls()

    @staticmethod
    def _button(text, callback, kind=""):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setObjectName(kind)
        button.clicked.connect(callback)
        return button

    def _controls(self):
        self.record.setEnabled(self.pair is not None and self.runtime is not None)
        self.record.setText(
            "Stop" if self.phase else "Record again" if self.wet is not None else "Record 4 seconds"
        )
        self.original.setVisible(self.wet is not None)
        self.changed.setVisible(self.wet is not None)
        self.progress.setVisible(bool(self.phase))
        self.note.setVisible(bool(self.note.text()) and (bool(self.phase) or self.wet is not None))
        self.apply.setVisible(bool(self._suggested))
        self.original.setEnabled(not self.phase and self.dry is not None)
        self.changed.setEnabled(not self.phase and self.wet is not None)
        self.apply.setEnabled(not self.phase and bool(self._suggested))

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
        self._open("changed" if changed else "original", self.headphones, "output", self._play)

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
            self.status.setText("Stay quiet…" if phase == "record" else f"Playing {phase}")
            self.timer.start(25)
        except Exception as exc:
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
                self.phase = "processing"
                self.status.setText("Processing on this PC…")
                self.note.setText("Preparing the two clips for comparison…")
                self.cancelled.clear()
                self.future = self.executor.submit(
                    _convert, self.dry, self.runtime, self.options, self.cancelled
                )
            else:
                self.status.setText("Ready to compare")
                self._stop()
        except Exception as exc:
            self._stop()
            self.status.setText(str(exc)[:170] or "Audio check failed.")

    def _clear(self):
        for samples in (self.dry, self.wet):
            if samples is not None:
                samples.fill(0)
        self.dry = self.wet = None
        self._suggested = {}

    def _stop(self):
        self.timer.stop()
        if self.stream is not None:
            self.stream.close(ignore_errors=True)
            self.stream = None
        if self.future is not None:
            self.cancelled.set()
            try:
                self.future.result()[0].fill(0)
            except Exception:
                pass  # Discard a cancelled or failed operation before releasing the engine.
            self.future = None
        if self.phase in ("record", "processing"):
            self._clear()
        self.phase = ""
        self._controls()

    def done(self, result):
        self._stop()
        self.executor.shutdown(wait=True, cancel_futures=True)
        if result == self.DialogCode.Accepted:
            self.recommendation = self._suggested.copy()
        self._clear()
        super().done(result)
