"""Private microphone dialog with in-memory fixtures and no device access."""

import importlib.util
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtWidgets import QApplication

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

    def dialog(self, mic=0, phones=1):
        dlg = check.Checkup(None, mic, phones, self.worker, {"gate_db": -90})
        self.addCleanup(dlg.reject)
        return dlg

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
