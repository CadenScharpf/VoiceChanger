"""Real Qt controls with an in-memory worker, no displays or hardware endpoints."""

import json
import sys
import tempfile
import unittest
import warnings
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock, call, patch

import soundfile  # noqa: F401
import soxr  # noqa: F401 - load native bindings before patch.dict restores sys.modules
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

# sounddevice can enumerate devices at import. Main.scan also imports it locally.
with patch.dict(sys.modules, {"sounddevice": Mock()}):
    from voicechanger import ui


class Controls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        cls.app.setStyleSheet(ui.STYLE)

    def setUp(self):
        work = Path(__file__).resolve().parents[1] / "work"
        work.mkdir(exist_ok=True)
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir=work)))
        self.voice = self.home / "demo"
        self.devices = Mock(return_value=({"Mic": 5}, {"Headset": 6}, {"send": 7, "receive": 8}))
        self.worker = Mock(folder=self.voice, timings=[35, 37])
        self.worker.proc.is_alive.return_value = True
        self.live = Mock(side_effect=self.new_stream)
        self.future = Future()
        pool = Mock()
        pool.submit.return_value = self.future
        self.enterContext(patch.dict(sys.modules, {"sounddevice": Mock()}))
        self.enterContext(
            patch.multiple(
                ui,
                HOME=self.home,
                devices=self.devices,
                voices=lambda: [self.voice],
                metadata=lambda _: {"name": "Demo", "rate": 40000},
                ThreadPoolExecutor=Mock(return_value=pool),
                Runtime=Mock(return_value=self.worker),
                Live=self.live,
            )
        )

    @staticmethod
    def new_stream(runtime):
        stream = Mock(muted=False, input_level=0.3, output_level=0.2, times=[37], misses=0)
        stream.output_underruns = 0
        stream.performance.return_value = ui.assess_buffer(80, [37])
        stream.mute.side_effect = lambda value: setattr(stream, "muted", value)
        stream.healthy.return_value = True
        return stream

    def window(self, ready=True):
        window = ui.Main()
        self.addCleanup(window.close)
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.timer.stop()
        window.show()
        self.app.processEvents()
        if ready:
            self.future.set_result(self.worker)
            window.tick()
        return window

    def test_preparation_gates_audio_and_failed_warmup_stays_disarmed(self):
        w = self.window(ready=False)
        self.assertEqual(w.state.text(), "Preparing")
        self.assertFalse(w.send.isEnabled() or w.preview.isEnabled())
        self.future.set_exception(RuntimeError("Warmup failed"))
        w.tick()
        self.assertIn("Warmup failed", w.status.text())
        self.assertFalse(w.send.isEnabled() or w.preview.isEnabled())
        self.live.assert_not_called()

    def test_preview_to_send_is_exclusive_and_mute_tracks_active_stream(self):
        w = self.window()
        self.assertEqual(w.state.text(), "Ready")
        self.assertFalse(w.mute.isEnabled() or w.stop.isEnabled())
        self.live.assert_not_called()
        w.preview.click()
        preview = w.live
        preview.start.assert_called_once_with(5, 6, send=False)
        self.assertTrue(w.preview.isChecked())
        self.assertEqual(w.state.text(), "Private preview")
        w.send.click()
        preview.stop.assert_called_once()
        send = w.live
        send.start.assert_called_once_with(5, 7, send=True)
        self.assertTrue(w.send.isChecked())
        self.assertFalse(w.preview.isChecked() or w.mic.isEnabled())
        for muted in (True, False):
            w.mute.click()
            send.mute.assert_called_with(muted)
            self.assertEqual(w.state.text(), "Muted" if muted else "Sending")
            self.assertEqual(w.mute.isChecked(), muted)
        w.send.click()
        send.stop.assert_called_once()
        self.assertFalse(w.send.isChecked() or w.preview.isChecked())
        self.assertTrue(w.mic.isEnabled())

    def test_escape_stops_and_releases_the_route(self):
        w = self.window()
        w.send.click()
        send = w.live
        w.mute.click()
        # Hidden windows never get native focus. Set only Qt's active window
        # so QShortcut receives the actual Esc press without opening a window.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.app.setActiveWindow(w)
        QTest.keyClick(w, Qt.Key.Key_Escape)
        self.app.processEvents()
        send.stop.assert_called_once()
        self.assertIsNone(w.live)
        self.assertFalse(w.mute.isChecked() or w.send.isChecked())
        self.assertEqual(w.state.text(), "Ready")

    def test_switching_from_muted_preview_mutes_before_opening_send(self):
        w = self.window()
        w.preview.click()
        w.mute.click()
        w.send.click()
        w.live.assert_has_calls([call.mute(True), call.start(5, 7, send=True)])
        self.assertTrue(w.send.isChecked() and w.mute.isChecked())
        self.assertEqual(w.state.text(), "Muted")
        w.mute.click()
        self.assertEqual(w.state.text(), "Sending")

    def test_worker_exit_stops_send_and_requires_explicit_reload(self):
        w = self.window()
        w.send.click()
        send = w.live
        self.worker.proc.is_alive.return_value = False
        w.tick()
        send.stop.assert_called_once()
        self.worker.close.assert_called_once()
        self.assertEqual(w.state.text(), "Idle")
        self.assertIn("Worker exited", w.status.text())
        self.assertFalse(w.send.isEnabled() or w.preview.isEnabled())
        self.assertEqual([m.value() for m in w.meters], [0, 0])

    def test_missing_cable_still_allows_private_preview(self):
        self.devices.return_value = ({"Mic": 5}, {"Headset": 6}, {"receive": 8})
        w = self.window()
        self.assertFalse(w.send.isEnabled())
        w.preview.click()
        w.live.start.assert_called_once_with(5, 6, send=False)

    def test_replacing_a_missing_saved_microphone_enables_controls(self):
        (self.home / "preferences.json").write_text(json.dumps({"mic": "Old device"}), "utf8")
        w = self.window()
        self.assertFalse(w.preview.isEnabled() or w.send.isEnabled())
        w.mic.setCurrentIndex(0)
        self.assertTrue(w.preview.isEnabled() and w.send.isEnabled())

    def test_buffer_is_locked_during_a_live_route(self):
        w = self.window()
        self.assertTrue(w.buffer.isEnabled())
        w.preview.click()
        self.assertFalse(w.buffer.isEnabled())
        w.stop.click()
        self.assertTrue(w.buffer.isEnabled())

    def test_live_switch_keeps_one_route_and_cached_voice(self):
        w = self.window()
        w.send.click()
        w.mute.click()
        live = w.live
        self.worker.ms = ui.MS
        w.dispatch("voice:radio")
        self.assertEqual(w.key, "radio")
        self.assertIs(w.live, live)
        self.assertTrue(live.muted)
        live.switch.assert_called_with(w.runtime, settings=w.stream_settings())
        self.worker.close.assert_not_called()
        w.dispatch("voice:demo")
        self.assertIs(w.runtime, self.worker)
        self.assertIsNone(w.pending)
        live.switch.assert_called_with(self.worker, settings=w.stream_settings())
        self.assertEqual(live.start.call_count, 1)
        self.assertTrue(w.send.isChecked() and w.mute.isChecked())
        live.stop.assert_not_called()

    def test_clip_private_preview_mute_and_panic(self):
        w = self.window()
        self.assertEqual(len(w.board.pads), 12)
        self.assertTrue(w.board.pads[0].loaded)
        w.dispatch("voice:deep")
        self.live.assert_not_called()
        w.send.click()
        w.dispatch("mute")
        w.trigger(0, preview=True)
        self.assertEqual(w.board.active_for("local"), {0})
        self.assertFalse(w.board.active_for("send"))
        w.dispatch("pad:1")
        self.assertEqual(w.board.active_for("send"), {1})
        w.dispatch("silence")
        self.assertFalse(w.board.active)
        self.assertTrue(w.live.muted)
        w.dispatch("pad:2")
        w.dispatch("panic")
        self.assertFalse(w.board.active)
        self.assertIsNone(w.live)

    def test_draft_controls_cannot_change_what_is_live(self):
        w = self.window()
        w.choose("robot")
        original = w.runtime
        w.send.click()
        live = w.live
        w.controls["mix"][0].setValue(0)
        w.controls["gain"][0].setValue(121)
        w.save()
        self.assertEqual(w.before.runtime, original)
        self.assertEqual(original.params["mix"], 1)
        self.assertEqual(live.gain, 1)
        self.assertEqual(w.pref["robot"]["mix"], 100)
        self.assertIn("Natural voice", w.banner.info.text())
        w.tiles["helium"].click()
        self.assertIs(w.before.runtime, original)
        self.assertEqual(w.active_name(), "Robot")
        self.assertTrue(w.changes.isVisible())
        w.revert.click()
        self.assertIs(w.runtime, original)
        self.assertEqual(w.values()["gain"], 100)
        self.assertEqual(w.values()["mix"], 100)
        live.switch.assert_not_called()
        w.tiles["deep"].click()
        w.controls["pitch"][0].setValue(-3)
        w.apply_voice.click()
        live.switch.assert_called_once_with(w.runtime, settings=w.stream_settings())
        self.assertEqual(live.switch.call_args.kwargs["settings"]["pitch"], -3)
        self.assertTrue(w.sending)
        self.assertEqual(w.active_name(), "Deep")
        self.assertEqual(w.pref["deep"]["pitch"], -3)
        self.assertTrue(original._closed)

    def test_preview_of_draft_stops_send_and_never_rearms_implicitly(self):
        w = self.window()
        self.worker.ms = ui.MS
        for apply in (True, False):
            w.choose("demo")
            w.send.click()
            sending = w.live
            w.tiles["radio"].click()
            w.preview.click()
            sending.stop.assert_called_once()
            preview = w.live
            preview.start.assert_called_once_with(5, 6, send=False)
            self.assertFalse(w.send.isEnabled())
            self.assertEqual(w.active_name(), "Radio")
            (w.apply_voice if apply else w.revert).click()
            self.assertTrue(w.send.isEnabled())
            self.assertFalse(w.sending)
            self.assertIs(w.live, preview)
            self.assertEqual(w.key, "radio" if apply else "demo")
            w.send.click()
            w.live.start.assert_called_once_with(5, 7, send=True)
            w.disarm()

    def test_hotkey_replaces_draft_and_panic_restores_last_committed_tuning(self):
        w = self.window()
        w.send.click()
        w.tiles["robot"].click()
        w.dispatch("voice:radio")
        self.assertEqual(w.active_name(), "Radio")
        self.assertIsNone(w.before)
        w.live.switch.assert_called_once()
        w.tiles["natural"].click()
        w.dispatch("panic")
        self.assertEqual(w.key, "radio")
        self.assertIsNone(w.live)
        self.assertIsNone(w.before)
        self.assertEqual(w.pref["last"], "radio")

    def test_delayed_ai_selection_cannot_apply_after_panic(self):
        w = self.window()
        w.choose("radio")
        w.send.click()
        w.paths["second"] = self.home / "second"
        w.names["second"] = "Second"
        future = Future()
        w.pool.submit.return_value = future
        w.choose("second")
        w.dispatch("panic")
        candidate = Mock(folder=w.paths["second"])
        future.set_result(candidate)
        w.tick()
        candidate.close.assert_called_once()
        self.assertEqual(w.key, "radio")
        self.assertIsNone(w.live)
        self.assertIsNone(w.before)

    def test_pitch_ranges_change_without_overwriting_per_voice_tuning(self):
        w = self.window()
        slider, text = w.controls["pitch"]
        for key, lo, hi in (
            ("helium", -12, 3),
            ("high", -12, 7),
            ("deep", -7, 12),
            ("demonic", -4, 12),
        ):
            w.choose(key)
            self.assertEqual((slider.minimum(), slider.maximum()), (lo, hi))
        w.choose("high")
        slider.setValue(-5)
        self.assertIn("Natural voice", w.banner.info.text())
        self.assertIn("0 st total", text.text())
        w.choose("robot")
        self.assertEqual((slider.minimum(), slider.maximum()), (-12, 12))
        self.assertNotIn("Natural voice", w.banner.info.text())
        w.choose("high")
        self.assertEqual(slider.value(), -5)

    def test_snapshots_copy_tuning_and_have_independent_shortcuts(self):
        w = self.window()
        w.choose("robot")
        with (
            patch.object(
                ui.QInputDialog, "getText", side_effect=[("Bass", True), ("Bright", True)]
            ),
            patch.object(w, "snapshot_menu"),
        ):
            w.controls["pitch"][0].setValue(-5)
            w.runtime.set_params({"robot_hz": 34})
            w.new_snapshot()
            w.controls["pitch"][0].setValue(6)
            w.runtime.set_params({"robot_hz": 96})
            w.new_snapshot()
        bass, bright = list(w.snapshots)
        self.assertEqual(len(json.loads(w.settings.read_text("utf8"))["snapshots"]), 2)
        self.assertIn("Bass", w.actions()["snapshot:" + bass])
        w.send.click()
        for key, pitch, hz in ((bass, -5, 34), (bright, 6, 96)):
            w.dispatch("snapshot:" + key)
            self.assertEqual(w.runtime.params["robot_hz"], hz)
            self.assertEqual(w.live.switch.call_args.kwargs["settings"]["pitch"], pitch)
            self.assertIsNone(w.before)
        w.hooks = Mock()
        w.keys["snapshot:" + bass] = "F3"
        w.remove_snapshot(bass)
        self.assertNotIn("snapshot:" + bass, w.keys)
        self.assertIn(bright, w.snapshots)
        w.hooks.register.assert_called_once_with("snapshot:" + bass, "")
        w.hooks = None

    def test_game_overlay_tracks_live_voice_mute_and_clips_without_taking_focus(self):
        w = self.window()
        self.assertIsNone(w.overlay)
        w.overlay = ui.GameOverlay()
        w.overlay.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        w.overlay_enabled.setChecked(True)
        w.send.click()
        self.assertTrue(w.overlay.isVisible())
        self.assertTrue(w.overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        self.assertTrue(w.overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        w.tiles["helium"].click()
        self.assertEqual(w.overlay.voice.text(), "Demo")
        w.mute.click()
        w.trigger(0)
        self.assertIn("muted", w.overlay.route.text())
        self.assertIn("Applause", w.overlay.clips.text())
        w.trigger(1, preview=True)
        self.assertIn("Live   ·   Applause", w.overlay.clips.text())
        self.assertIn("Private   ·   Buzzer", w.overlay.clips.text())
        w.dispatch("panic")
        self.assertFalse(w.overlay.isVisible())

    def test_bypass_warning_survives_drafts_and_mute_works_in_modal(self):
        w = self.window()
        w.choose("high")
        w.controls["pitch"][0].setValue(-5)
        w.send.click()
        w.tiles["deep"].click()
        self.assertIn("Natural", w.active_name())
        with patch.object(ui.QApplication, "activeModalWidget", return_value=Mock()):
            w.dispatch("mute")
            self.assertTrue(w.live.muted)
            w.dispatch("mute")
            self.assertTrue(w.live.muted)

    def test_guided_probe_is_opt_in_and_cannot_overlap_normal_routes(self):
        with patch.object(ui, "CableCheck") as check:
            w = self.window()
            w.setup.click()
            self.assertEqual(w.pages.currentIndex(), 3)
            check.assert_not_called()
            w.cable_check.click()
            check.return_value.start.assert_called_once_with(w.cable)
            self.assertFalse(
                w.send.isEnabled() or w.preview.isEnabled() or w.private_check.isEnabled()
            )
            w.trigger(0)
            self.assertFalse(w.board.active)
            w.dispatch("panic")
            check.return_value.stop.assert_called_once()
            self.assertIsNone(w.probe)
            self.live.assert_not_called()

    def test_idle_pad_only_opens_headphones_and_stops_on_arm(self):
        w = self.window()
        stream = Mock()
        with (
            patch.object(ui, "stream_options", return_value={"device": 6}),
            patch.dict(sys.modules, {"sounddevice": Mock(OutputStream=stream)}),
        ):
            w.dispatch("pad:0")
            self.live.assert_not_called()
            self.assertEqual(stream.call_args.kwargs["device"], 6)
            self.assertFalse(w.board.active_for("send"))
            self.assertTrue(w.stop.isEnabled())
            w.send.click()
            stream.return_value.close.assert_called_once()
            self.assertFalse(w.board.active)
            self.assertIsNone(w.idle)
            self.assertTrue(w.send.isChecked())

    def test_effect_tuning_favorites_and_recent_are_remembered(self):
        w = self.window()
        w.choose("deep")
        w.controls["pitch"][0].setValue(5)
        w.favorite("deep")
        w.filter.setCurrentIndex(1)
        self.assertEqual(list(w.tiles), ["deep"])
        w.choose("robot")
        self.assertEqual(w.values()["pitch"], 0)
        w.choose("deep")
        self.assertEqual(w.values()["pitch"], 5)
        w.filter.setCurrentIndex(2)
        self.assertEqual(list(w.tiles)[:2], ["deep", "robot"])
        w.search.setText("robot")
        self.assertEqual(list(w.tiles), ["robot"])
        self.assertFalse(w.live)
        data = json.loads(w.settings.read_text("utf8"))
        self.assertEqual(data["deep"]["pitch"], 5)

    def test_disconnect_requires_explicit_rearm(self):
        w = self.window()
        w.send.click()
        stream = w.live
        stream.healthy.return_value = False
        stream.error = "Disconnected"
        w.tick()
        self.assertIsNone(w.live)
        self.assertTrue(w.rescan_timer.isActive())
        w.scan()
        self.assertFalse(w.send.isChecked())
        self.assertIsNone(w.live)
        self.assertEqual(self.live.call_count, 1)

    def test_auto_buffer_prefers_fastest_with_headroom(self):
        slow = Mock(timings=[31, 53])
        steady = Mock(timings=[40, 64])
        with patch.object(ui, "Runtime", side_effect=[slow, steady]) as builder:
            result = ui.tune_buffer(self.voice, 0.2, lambda: False, lambda _: None)
        self.assertIs(result, steady)
        self.assertEqual([c.kwargs["ms"] for c in builder.call_args_list], [60, 80])
        self.assertEqual(builder.call_args_list[0].kwargs["strength"], 0.2)
        slow.close.assert_called_once()
        steady.close.assert_not_called()

    def test_idle_controls_only_show_the_essentials(self):
        w = self.window()
        self.assertTrue(w.preview.isVisible() and w.send.isVisible())
        self.assertFalse(w.mute.isVisible() or w.hear.isVisible() or w.meter_strip.isVisible())
        self.assertEqual(
            {key for key, group in w.groups.items() if group.isVisible()}, {"gain", "pitch"}
        )
        self.assertTrue(w.check.isEnabled())
        self.assertEqual(len(w.import_menu.actions()), 4)
        self.assertTrue(w.import_menu.actions()[2].isSeparator())

    def test_tuning_does_not_change_the_route_or_lose_settings(self):
        w = self.window()
        w.choose("radio")
        w.preview.click()
        preview = w.live
        w.fine.click()
        self.assertEqual(
            {key for key, group in w.groups.items() if group.isVisible()},
            {"brightness", "gate_db", "mix"},
        )
        self.assertTrue(w.extra.isVisible())
        w.controls["brightness"][0].setValue(25)
        w.fine.click()
        self.assertFalse(w.groups["brightness"].isVisible())
        self.assertEqual(preview.brightness, 0.25)
        self.assertIs(w.live, preview)
        self.assertFalse(w.send.isChecked())
        self.assertTrue(w.mute.isVisible() and w.meter_strip.isVisible())
        self.assertFalse(w.hear.isVisible())
        w.send.click()
        self.assertTrue(w.hear.isVisible())
        w.disarm()
        self.assertFalse(w.hear.isVisible() or w.meter_strip.isVisible())
        self.assertEqual(w.values()["brightness"], 25)

    def test_no_index_hides_blend_and_missing_device_has_a_hint(self):
        self.devices.return_value = ({"Mic": 5}, {"Headset": 6}, {})
        w = self.window()
        w.fine.click()
        self.assertFalse(w.groups["strength"].isVisible())
        self.assertIn("VB-CABLE", w.status.text())
        w.mic.setCurrentIndex(-1)
        self.assertIn("microphone", w.status.text())
        self.assertFalse(w.preview.isEnabled() or w.send.isEnabled())
