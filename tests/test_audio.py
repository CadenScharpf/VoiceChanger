"""Route and queue regressions using only local arrays and mocked device APIs."""

import importlib.util
import queue
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from voicechanger.runtime import SAMPLES


# Even importing the real sounddevice module may enumerate Windows endpoints.
# Load a private copy so the stub cannot leak into a subsequent hardware test.
spec = importlib.util.spec_from_file_location(
    "voicechanger._offline_audio", Path(__file__).resolve().parents[1] / "voicechanger/audio.py"
)
audio = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"sounddevice": Mock()}):
    spec.loader.exec_module(audio)


def render(live):
    # Start with a dirty buffer to catch paths that return before clearing it.
    block = np.full((audio.TICK, 2), np.nan, dtype="f")
    live.play(block, len(block), None, False)
    return block


def capture(live, count=SAMPLES // audio.TICK):
    data = np.full((audio.TICK, 2), 0.5, dtype="f")
    for _ in range(count):
        live.capture(data, len(data), None, False)


def drain(live):
    """Run one deterministic pass over queued input, with no live threads."""
    get = live.inbox.get

    def next_item(timeout):
        try:
            return get(block=False)
        except queue.Empty:
            live.active = False
            raise

    with patch.object(live.inbox, "get", side_effect=next_item):
        live._process()


class Routes(unittest.TestCase):
    def test_only_the_correct_cable_pair_is_eligible(self):
        names = [
            "Headset Mic",
            "Headphones",
            "CABLE In 16ch (VB-Audio Virtual Cable)",
            "CABLE Input (VB-Audio Virtual Cable)",
            "CABLE Output (VB-Audio Virtual Cable)",
        ]
        audio.sd.query_hostapis.return_value = {"name": "Windows WASAPI"}
        audio.sd.query_devices.return_value = [
            dict(
                name=name,
                hostapi=0,
                max_input_channels=2 if i in (0, 4) else 0,
                max_output_channels=0 if i in (0, 4) else 2,
            )
            for i, name in enumerate(names)
        ]
        self.assertEqual(audio.devices(), ({names[0]: 0}, {names[1]: 1}, {"send": 3, "receive": 4}))

    def test_invalid_devices_fail_before_opening_any_stream(self):
        both = {"send": 3, "receive": 4}
        for mic, output, send, cable in (
            (0, 3, False, both),  # no previews into the cable
            (0, 1, True, both),  # no sending into the headphones
            (4, 1, False, both),  # no cable-to-mic loopback
            (0, 3, True, {"send": 3}),
            (0, None, True, {"receive": 4}),
        ):
            with self.subTest(mic=mic, output=output, send=send, cable=cable):
                endpoints = ({"mic": 0}, {"phones": 1}, cable)
                with (
                    patch.object(audio, "devices", return_value=endpoints),
                    patch.object(audio, "stream_options", side_effect=AssertionError("unsafe route")),
                ):
                    with self.assertRaises(ValueError):
                        audio.Live(Mock()).start(mic, output, send=send)


class AudioQueue(unittest.TestCase):
    def setUp(self):
        self.live = audio.Live(Mock())
        self.live.active = True
        self.converted = np.full(SAMPLES, 0.25, dtype="f")
        self.live.runtime.process.return_value = self.converted

    def test_output_underruns_include_monitor_and_age_out_of_recommendations(self):
        live = self.live
        live.times.extend([24] * 32)
        block = np.zeros((audio.TICK, 2), dtype="f")
        with patch.object(audio.time, "perf_counter", return_value=10):
            live.play(block, len(block), None, Mock(output_underflow=True))
            live.monitor(block, len(block), None, Mock(output_underflow=True))
            live.play(block, len(block), None, Mock(output_underflow=False))
            self.assertEqual((live.misses, live.output_underruns), (2, 2))
            self.assertEqual(live.performance().misses, 2)
            self.assertFalse(live.performance().stable)
        with patch.object(audio.time, "perf_counter", return_value=21):
            self.assertTrue(live.performance().stable)
            self.assertEqual(live.performance().misses, 0)
            self.assertEqual(live.misses, 2)

    def test_runtime_switch_uses_new_settings_from_the_first_block(self):
        live = self.live
        live.times.extend([43, 57])
        live._miss()
        worker = Mock(ms=10)
        worker.process.return_value = np.full(audio.TICK, 0.25, dtype="f")
        settings = {"pitch": -2, "gain": 0.5, "strength": 0.3, "brightness": 0, "gate_db": -90}
        live.switch(worker, settings=settings)
        self.assertFalse(live.times)
        self.assertEqual(live.performance().misses, 0)
        self.assertEqual(live.misses, 1)
        data = np.full((audio.TICK, 1), 0.0002, dtype="f")
        live.capture(data, len(data), None, False)
        drain(live)
        args = worker.process.call_args.args
        np.testing.assert_array_equal(args[0], data[:, 0])
        self.assertEqual(args[1:], (live.ticket, -2, 0.3))
        live.active = live.primed = True
        np.testing.assert_array_equal(render(live), 0.125)
        with self.assertRaises(ValueError):
            live.switch(Mock(), settings={"muted": True})
        self.assertIs(live.runtime, worker)

    def test_renderer_outputs_only_current_converted_frames(self):
        live = self.live
        capture(live)
        drain(live)
        live.active = True
        live.primed = True
        np.testing.assert_array_equal(render(live), 0.25)
        live.stop()
        np.testing.assert_array_equal(render(live), 0)

    def test_mute_invalidates_queued_input_and_output(self):
        live = self.live
        original = live.ticket
        capture(live)
        live.outbox.append((original, self.converted[: audio.TICK]))
        live.mute(True)
        capture(live)
        np.testing.assert_array_equal(render(live), 0)
        self.assertEqual((live.input_level, live.output_level), (0, 0))
        live.mute(False)
        drain(live)
        live.runtime.process.assert_not_called()
        self.assertFalse(live.outbox)

    def test_idle_blocks_do_not_run_the_playback_clock_ahead(self):
        live = self.live
        live.runtime.process.return_value = np.zeros(SAMPLES, dtype="f")
        capture(live)
        drain(live)
        self.assertFalse(live.outbox)
        live.active = True
        live.primed = True
        np.testing.assert_array_equal(render(live), 0)
        self.assertFalse(live.primed)
        self.assertEqual(live.misses, 0)

    def test_longer_buffer_passes_exactly_one_matching_block(self):
        for ms in (60, 80, 120):
            with self.subTest(ms=ms):
                live = audio.Live(Mock(ms=ms))
                live.active = True
                live.runtime.process.return_value = np.full(ms * 48, 0.25, dtype="f")
                capture(live, ms // 10)
                drain(live)
                self.assertEqual(len(live.outbox), ms // 10)
                self.assertEqual(len(live.runtime.process.call_args.args[0]), ms * 48)

    def test_mute_and_unmute_while_conversion_runs_discard_late_result(self):
        live = self.live

        def interrupt(*args):
            live.mute(True)
            live.mute(False)
            return self.converted

        live.runtime.process.side_effect = interrupt
        capture(live)
        drain(live)
        live.runtime.process.assert_called_once()
        self.assertFalse(live.outbox)

    def test_overrun_discards_old_input_instead_of_replaying_it(self):
        live = self.live
        self.assertGreater(live.inbox.maxsize, 0)
        capture(live, live.inbox.maxsize + 1)
        drain(live)
        self.assertGreater(live.misses, 0)
        live.runtime.process.assert_not_called()

    def test_worker_failure_cannot_pass_through_raw_mic(self):
        live = self.live
        live.runtime.process.side_effect = RuntimeError("worker unavailable")
        live.outbox.append((live.ticket, self.converted[: audio.TICK]))
        capture(live)
        drain(live)
        self.assertIn("worker unavailable", live.error)
        self.assertFalse(live.outbox)
        np.testing.assert_array_equal(render(live), 0)
