"""Deterministic numeric tests for the signal path. No audio devices or model files."""

from unittest import TestCase
from unittest.mock import Mock

import numpy as np

from tests.test_audio import audio, capture, drain, render
from voicechanger.quality import Gain, fix_octaves, limit_mix, playback_delay
from voicechanger.runtime import Runtime


class VoiceQuality(TestCase):
    def test_octave_errors_with_stable_neighbors(self):
        for glitch in (110, 440):
            f = np.array([220, 222, glitch, 218, 220], dtype="f")
            np.testing.assert_allclose(fix_octaves(f), [220, 222, 220, 218, 220])

    def test_keep_unvoiced_gaps_and_real_pitch_changes(self):
        for values in (
            [0, 220, 0],
            [200, 0, 200],
            [120, 240, 240, 120],
            [200, 216, 200],
            [90, 110, 130, 160, 175],
            [200, 400, 330],
            [0, 0, 0],
        ):
            f = np.array(values, dtype="f")
            np.testing.assert_array_equal(fix_octaves(f), values)

    def test_soft_knee_preserves_normal_signal_and_peak_shape(self):
        x = np.array([0, 0.1, 0.75, 0.82, 0.92, 1.00, 1.10, 1.20, 3.0], dtype="f")
        y = limit_mix(x)
        np.testing.assert_array_equal(y[:4], x[:4])
        self.assertTrue(np.all(np.diff(y) > 0))
        self.assertLessEqual(float(y[-1]), 0.981)
        np.testing.assert_array_equal(limit_mix(-x), -y)
        self.assertEqual(y.dtype, x.dtype)

    def test_volume_change_is_ramped_and_resets_for_new_route(self):
        x = np.ones(480, dtype="f")
        level = Gain()
        np.testing.assert_array_equal(level.apply(x, 1.0), x)
        y = level.apply(x, 0.25)
        self.assertEqual(y[0], 1)
        self.assertTrue(np.all(np.diff(y) <= 0))
        np.testing.assert_array_equal(y[239:], 0.25)
        np.testing.assert_array_equal(Gain().apply(x, 0), 0)

    def test_priming_uses_time_already_spent_and_bounds_wait(self):
        times = [33, 37, 39, 40, 41, 98]
        self.assertEqual(playback_delay(1, times, 0), 0)
        self.assertAlmostEqual(playback_delay(6, times, 40), 0.006)
        self.assertEqual(playback_delay(8, times, 60), 0)
        self.assertEqual(playback_delay(6, times, 1, 0.012), 0.015)
        self.assertAlmostEqual(playback_delay(6, times, 40, 0.004), 0.006)
        self.assertAlmostEqual(playback_delay(8, times, 50, 0.008), 0.008)

    def test_processing_delay_does_not_trim_the_next_word(self):
        rt = Mock(ms=60, timings=[30, 31, 32])
        runtime_block = np.full(6 * audio.TICK, 0.3, dtype="f")
        rt.process.return_value = runtime_block
        live = audio.Live(rt)
        live.active = True
        for _ in range(8):
            live.outbox.append((live.ticket, np.full(audio.TICK, 0.25, dtype="f")))
        capture(live, 6)
        drain(live)
        self.assertEqual(len(live.outbox), 14)
        self.assertEqual(live.misses, 0)
        live.active = live.primed = True
        for _ in range(8):
            np.testing.assert_array_equal(render(live), 0.25)
        np.testing.assert_array_equal(render(live), np.float32(0.30))

    def test_starvation_recovery_is_bounded_and_resets_on_switch(self):
        live = audio.Live(Mock(ms=80))
        live.active = True
        for _ in range(10):
            live.primed = True
            live.quiet = False
            render(live)
        self.assertAlmostEqual(live.recovery, 0.012)
        live.switch(Mock(ms=60))
        self.assertEqual(live.recovery, 0)

    def test_timed_out_worker_cannot_replay_old_result_after_rearm(self):
        rt = Runtime.__new__(Runtime)
        rt.pipe = Mock()
        rt.pipe.poll.return_value = False
        rt.close = Mock()
        with self.assertRaises(TimeoutError):
            rt.process(np.zeros(480, dtype="f"), 12, 0, 0)
        rt.close.assert_called_once()
        rt.pipe.recv_bytes.assert_not_called()
