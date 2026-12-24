"""Private microphone dialog with in-memory fixtures and no device access."""

import importlib.util
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtWidgets import QApplication

from voicechanger.board import Board
from voicechanger.board_ui import BoardPage

spec = importlib.util.spec_from_file_location(
    "voicechanger._offline_checkup", Path(__file__).resolve().parents[1] / "voicechanger/checkup.py"
)
check = importlib.util.module_from_spec(spec)
fake_sd = Mock(CallbackAbort=InterruptedError, CallbackStop=StopIteration)
with patch.dict(sys.modules, {"sounddevice": fake_sd}):
    spec.loader.exec_module(check)


def fixture():
    data = np.full(check.LENGTH, 0.08, dtype="f")
    data[: check.RATE] = 0.001
    return data


class Levels(unittest.TestCase):
    def test_cancel_mid_conversion_resets_runtime_with_silence(self):
        event = threading.Event()
        runtime = Mock(ms=60)

        def interrupt(x, ticket, pitch, strength):
            event.set()
            return x

        runtime.process.side_effect = interrupt
        with self.assertRaises(InterruptedError):
            check._convert(fixture(), runtime, {}, event)
        self.assertEqual(runtime.process.call_count, 2)
        np.testing.assert_array_equal(runtime.process.call_args.args[0], 0)

    def test_noise_peak_calibration_and_clipping_detection(self):
        dry = fixture()
        values, _ = check._levels(dry, dry)
        self.assertEqual(values, {"gate_db": -54, "gain": 200})
        self.assertFalse(check._levels(dry * 0, dry * 0)[0])
        self.assertFalse(check._levels(dry, dry * 0)[0])
        dry[-40:] = 1
        self.assertFalse(check._levels(dry, dry)[0])

    def test_all_buffer_lengths_return_exact_four_seconds_and_preserve_worker(self):
        for ms in (10, 60, 80, 120):
            with self.subTest(ms=ms):
                runtime = Mock(ms=ms)
                runtime.process.side_effect = lambda x, *args: x * 0.5
                options = {"pitch": 4, "strength": 21, "gate_db": -90, "gain": 120}
                original = fixture()
                wet, _, _ = check._convert(original, runtime, options, threading.Event())
                np.testing.assert_allclose(wet, original * 0.6)
                np.testing.assert_array_equal(original, fixture())
                first, last = runtime.process.call_args_list[0], runtime.process.call_args_list[-1]
                self.assertEqual(first.args[2:], (4, 0.21))
                self.assertNotEqual(first.args[1], last.args[1])
                self.assertEqual(len(last.args[0]), ms * 48)
                np.testing.assert_array_equal(last.args[0], 0)
                runtime.close.assert_not_called()


class Dialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.devices = Mock(return_value=({"Mic": 0}, {"Headphones": 1}, {"send": 2, "receive": 3}))
        self.worker = Mock(ms=80)
        self.worker.process.side_effect = lambda x, *args: x * 0.5
        self.sd = Mock(CallbackAbort=InterruptedError, CallbackStop=StopIteration)
        self.enterContext(
            patch.multiple(
                check,
                sd=self.sd,
                devices=self.devices,
                stream_options=lambda device, direction: {"device": device},
            )
        )

    def dialog(self, mic=0, phones=1, **kwargs):
        dlg = check.Checkup(None, mic, phones, self.worker, {"gate_db": -90}, **kwargs)
        self.addCleanup(dlg.reject)
        return dlg

    def board_page(self):
        base = Path(__file__).resolve().parents[1] / "work"
        base.mkdir(exist_ok=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base)))
        page = BoardPage(Board(root, defaults=root), Mock(), Mock(), Mock())
        self.addCleanup(page.close)
        self.addCleanup(page.shutdown)
        return page

    def update_voice(self, dlg):
        self.assertTrue(dlg.debounce.isActive())
        self.assertFalse(dlg.changed.isEnabled() or dlg.use.isEnabled())
        dlg.debounce.stop()
        dlg._process()
        dlg.future.result(timeout=2)
        dlg._tick()
        self.assertTrue(dlg.changed.isEnabled() and dlg.use.isEnabled())

    def record(self, dlg):
        dlg.record.click()
        stream = self.sd.InputStream.return_value
        self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 0)
        self.sd.OutputStream.assert_not_called()
        data = fixture()
        for offset in range(0, len(data) - check.TICK, check.TICK):
            dlg._capture(data[offset : offset + check.TICK, None], check.TICK, None, False)
        with self.assertRaises(StopIteration):
            dlg._capture(data[-check.TICK :, None], check.TICK, None, False)
        stream.active = False
        dlg._tick()
        dlg.future.result(timeout=2)
        dlg._tick()
        np.testing.assert_array_equal(dlg.dry, data)
        self.sd.OutputStream.assert_not_called()

    def test_explicit_capture_and_replay_only_to_headphones(self):
        dlg = self.dialog()
        self.sd.InputStream.assert_not_called()
        self.assertFalse(dlg.original.isEnabled() or dlg.changed.isEnabled())
        self.assertTrue(dlg.original.isHidden() and dlg.changed.isHidden() and dlg.apply.isHidden())
        self.record(dlg)
        self.assertFalse(dlg.original.isHidden() or dlg.changed.isHidden() or dlg.apply.isHidden())
        for button, expected in [(dlg.original, dlg.dry), (dlg.changed, dlg.wet)]:
            button.click()
            kwargs = self.sd.OutputStream.call_args.kwargs
            self.assertEqual(kwargs["device"], 1)
            output = np.empty((check.LENGTH, 2), dtype="f")
            with self.assertRaises(StopIteration):
                kwargs["callback"](output, check.LENGTH, None, False)
            np.testing.assert_array_equal(output[:, 0], expected)
            np.testing.assert_array_equal(output[:, 1], expected)
            self.sd.OutputStream.return_value.active = False
            dlg._tick()
        dry, wet = dlg.dry, dlg.wet
        self.assertEqual(dlg.recommendation, {})
        dlg.apply.click()
        self.assertEqual(dlg.result(), dlg.DialogCode.Accepted)
        self.assertEqual(dlg.recommendation, {"gate_db": -54, "gain": 200})
        np.testing.assert_array_equal(dry, 0)
        np.testing.assert_array_equal(wet, 0)
        self.worker.close.assert_not_called()

    def test_cable_unknown_default_and_virtual_routes_never_open(self):
        for mic, out in ((None, 1), (0, None), (3, 1), (0, 2), (0, 77)):
            dlg = self.dialog(mic, out)
            self.assertFalse(dlg.record.isEnabled())
            dlg.record.click()
        self.devices.return_value = ({"Virtual microphone": 0}, {"Headphones": 1}, {})
        self.assertFalse(self.dialog().record.isEnabled())
        self.sd.InputStream.assert_not_called()
        self.sd.OutputStream.assert_not_called()

    def test_one_take_multiple_voices_and_tuning_leave_original_runtime_and_settings_intact(self):
        alternate = Mock(ms=60)
        alternate.process.side_effect = lambda x, *args: x * 0.75
        loader = Mock(return_value=alternate)
        prefs = {"ai": {"gain": 120, "pitch": 2, "strength": 10, "gate_db": -90}}
        dlg = self.dialog(
            key="robot",
            voices={"robot": "Robot", "ai": "Demo"},
            preferences=prefs,
            load_voice=loader,
        )
        self.record(dlg)
        dry, initial = dlg.dry, dlg.wet
        dlg.voice.setCurrentIndex(1)
        np.testing.assert_array_equal(initial, 0)
        self.update_voice(dlg)
        self.assertIs(dlg.dry, dry)
        np.testing.assert_allclose(dlg.wet, dry * 0.9, rtol=1e-6)
        self.assertEqual(alternate.process.call_args.args[2:], (2, 0.1))
        dlg.dials["pitch"][0].setValue(7)
        dlg.dials["gain"][0].setValue(150)
        self.update_voice(dlg)
        self.assertEqual(alternate.process.call_args.args[2:], (7, 0.1))
        np.testing.assert_allclose(dlg.wet, dry * 1.125, rtol=1e-6)
        dlg.voice.setCurrentIndex(0)
        self.update_voice(dlg)
        np.testing.assert_allclose(dlg.wet, dry * 0.5)
        dlg.voice.setCurrentIndex(1)
        self.update_voice(dlg)
        loader.assert_called_once()
        self.assertEqual(dlg.dials["pitch"][0].value(), 7)
        dlg.use.click()
        self.assertEqual(dlg.selected_key, "ai")
        self.assertEqual(dlg.recommendation, {"pitch": 7, "gain": 150})
        self.assertEqual(prefs["ai"]["pitch"], 2)
        self.assertEqual(prefs["ai"]["gain"], 120)
        self.sd.InputStream.assert_called_once()
        self.sd.OutputStream.assert_not_called()
        alternate.close.assert_called_once()
        self.worker.close.assert_not_called()
        np.testing.assert_array_equal(dry, 0)

    def test_preset_pitch_shows_total_and_returns_only_adjustment(self):
        dlg = self.dialog(key="helium", voices={"helium": "Helium"})
        dial, label, _ = dlg.dials["pitch"]
        self.assertIn("+9", label.text())
        dial.setValue(10)
        self.assertEqual(dial.value(), 3)
        self.assertIn("+12", label.text())
        self.record(dlg)
        dlg.apply.click()
        self.assertEqual(dlg.recommendation, {"pitch": 3, "gate_db": -54, "gain": 200})

    def test_matched_headphone_replay_only_attenuates_and_does_not_edit_take(self):
        dlg = self.dialog()
        self.record(dlg)
        dlg.match.click()
        for button in (dlg.original, dlg.changed):
            button.click()
            out = np.empty((check.LENGTH, 2), dtype="f")
            with self.assertRaises(StopIteration):
                dlg._play(out, check.LENGTH, None, False)
            np.testing.assert_allclose(out[:, 0], fixture() * 0.5)
            self.sd.OutputStream.return_value.active = False
            dlg._tick()
        np.testing.assert_array_equal(dlg.dry, fixture())
        np.testing.assert_array_equal(dlg.wet, fixture() * 0.5)
        self.assertEqual(check._match_gain(fixture(), fixture() * 0), 1)

    def test_only_explicit_save_keeps_processed_speech_not_room_tone_or_matching(self):
        page = self.board_page()
        self.worker.process.side_effect = lambda x, *args: x * 2
        dlg = self.dialog(key="robot", voices={"robot": "Robot"}, board_page=page)
        self.record(dlg)
        dry, wet = dlg.dry, dlg.wet
        dlg.match.click()
        dlg.pad.setCurrentIndex(4)
        dlg.clip_name.setText("Good game")
        self.assertFalse(page.board.file.exists())
        dlg.add_clip.click()
        self.assertIn("05", dlg.status.text())
        self.assertEqual(dlg.pad.findData(4), -1)
        dlg.reject()
        np.testing.assert_array_equal(dry, 0)
        np.testing.assert_array_equal(wet, 0)
        self.assertFalse(page.board.active)
        page.trigger.assert_not_called()
        self.sd.OutputStream.assert_not_called()
        saved = Board(page.board.folder.parent)
        self.assertEqual([i for i, p in enumerate(saved.pads) if p.loaded], [4])
        self.assertEqual(saved.pads[4].duration, 3.0)
        self.assertEqual(saved.pads[4].name, "Good game")
        np.testing.assert_allclose(saved.pads[4].samples, fixture()[check.RATE :] * 2)

    def test_unsaved_and_unavailable_pads_never_write_audio(self):
        page = self.board_page()
        with patch.object(page, "empty_pads", return_value=[]):
            dlg = self.dialog(board_page=page)
            self.record(dlg)
            self.assertFalse(dlg.add_clip.isEnabled())
            dlg.reject()
        self.assertFalse(page.board.folder.exists())

    def test_failed_alternate_cannot_save_stale_audio_and_original_can_be_reused(self):
        page = self.board_page()
        loader = Mock(side_effect=RuntimeError("Model unavailable"))
        dlg = self.dialog(
            key="robot", voices={"robot": "Robot", "ai": "Demo"}, load_voice=loader, board_page=page
        )
        self.record(dlg)
        dlg.voice.setCurrentIndex(1)
        self.assertFalse(dlg.add_clip.isEnabled())
        dlg.debounce.stop()
        dlg._process()
        self.assertIsNotNone(dlg.future.exception(timeout=2))
        dlg._tick()
        self.assertIn("Model unavailable", dlg.status.text())
        self.assertFalse(dlg.changed.isEnabled() or dlg.add_clip.isEnabled())
        self.assertTrue(dlg.original.isEnabled())
        dlg.voice.setCurrentIndex(0)
        self.update_voice(dlg)
        self.sd.InputStream.assert_called_once()
        self.assertFalse(page.board.file.exists())

    def test_close_joins_pending_model_load_before_erasing_shared_take(self):
        loading = threading.Event()
        stopped = threading.Event()

        def load_voice(key, cancelled):
            loading.set()
            deadline = time.monotonic() + 2
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(0.005)
            if cancelled():
                stopped.set()
            raise InterruptedError("Cancelled")

        dlg = self.dialog(
            key="robot", voices={"robot": "Robot", "ai": "Demo"}, load_voice=load_voice
        )
        self.record(dlg)
        dry = dlg.dry
        dlg.voice.setCurrentIndex(1)
        dlg.debounce.stop()
        dlg._process()
        self.assertTrue(loading.wait(1))
        dlg.reject()
        self.assertTrue(stopped.is_set())
        self.assertIsNone(dlg.future)
        self.assertFalse(dlg.timer.isActive() or dlg.debounce.isActive())
        np.testing.assert_array_equal(dry, 0)
        self.worker.close.assert_not_called()

    def test_revalidate_endpoint_after_capture(self):
        dlg = self.dialog()
        self.record(dlg)
        self.devices.return_value = ({"Mic": 0}, {"Other device": 1}, {})
        dlg.original.click()
        self.sd.OutputStream.assert_not_called()
        self.assertIn("Devices changed", dlg.status.text())

    def test_cancel_partial_capture_is_private(self):
        dlg = self.dialog()
        dlg.record.click()
        dlg._capture(fixture()[: check.TICK, None], check.TICK, None, False)
        dlg.reject()
        self.assertIsNone(dlg.dry)
        self.assertEqual(dlg.recommendation, {})
        self.sd.InputStream.return_value.close.assert_called_once()
        self.sd.OutputStream.assert_not_called()
        self.worker.process.assert_not_called()

    def test_conversion_error_cannot_replay_raw_as_changed(self):
        self.worker.process.side_effect = RuntimeError("Conversion failed")
        dlg = self.dialog()
        dlg.record.click()
        with self.assertRaises(StopIteration):
            dlg._capture(fixture()[:, None], check.LENGTH, None, False)
        self.sd.InputStream.return_value.active = False
        dlg._tick()
        self.assertIsNotNone(dlg.future.exception(timeout=2))
        dlg._tick()
        self.assertFalse(dlg.changed.isEnabled())
        self.assertFalse(dlg.apply.isEnabled())
        self.sd.OutputStream.assert_not_called()
        self.assertIn("Conversion failed", dlg.status.text())
