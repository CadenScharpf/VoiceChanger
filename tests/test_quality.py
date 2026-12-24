"""Deterministic numeric tests for the signal path. No audio devices or model files."""

from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from tests.test_audio import audio, capture, drain, render
from voicechanger.quality import (
    DecoderTail,
    Gain,
    assess_buffer,
    fix_octaves,
    limit_mix,
    playback_delay,
)
from voicechanger.runtime import Runtime


class VoiceQuality(TestCase):
    def test_gate_off_and_low_threshold_keep_sub_minus_60_db_speech_in_ai(self):
        for threshold in (-90, -75):
            gate = audio._Gate()
            decoder = DecoderTail()
            empty = np.zeros(audio.TICK, dtype="f")
            self.assertFalse(decoder.active(empty))
            sample = np.full(audio.TICK, 0.00025, dtype="f")
            for _ in range(5):
                self.assertTrue(decoder.active(gate.process(sample, threshold)))
            self.assertTrue(decoder.active(empty))
            self.assertTrue(decoder.active(empty))
            self.assertFalse(decoder.active(empty))
            self.assertTrue(decoder.active(sample))
            self.assertFalse(DecoderTail().active(empty))

    def test_quieter_consonants_can_sustain_but_not_open_the_gate(self):
        gate = audio._Gate()
        near = np.full(audio.TICK, 0.007, dtype="f")
        quiet = np.full(audio.TICK, 0.001, dtype="f")
        np.testing.assert_array_equal(gate.process(near, -40), 0)
        np.testing.assert_array_equal(gate.process(near * 2, -40), near * 2)
        for _ in range(26):
            np.testing.assert_array_equal(gate.process(near, -40), near)
        for _ in range(12):
            np.testing.assert_array_equal(gate.process(quiet, -40), quiet)
        release = np.concatenate([gate.process(quiet, -40) for _ in range(6)])
        self.assertTrue(np.all(np.diff(release) <= 0))
        self.assertEqual(release[0], quiet[0])
        self.assertEqual(release[-1], 0)
        np.testing.assert_array_equal(gate.process(near, -40), 0)

    def test_burst_load_and_deadlines_drive_buffer_recommendation(self):
        steady = assess_buffer(60, [20] * 30 + [38, 56])
        self.assertTrue(steady.stable)
        self.assertEqual((steady.p50, steady.p95, steady.peak, steady.jitter), (20, 38, 56, 18))
        jitter = assess_buffer(60, [20] * 30 + [53, 56])
        self.assertFalse(jitter.stable)
        self.assertIn("80 ms", jitter.recommendation)
        late = assess_buffer(80, [20] * 31 + [81])
        self.assertEqual((late.overruns, late.p95), (1, 20))
        self.assertFalse(late.stable)
        self.assertIn("120 ms", late.recommendation)
        self.assertFalse(assess_buffer(120, [25] * 32, misses=1).stable)
        self.assertFalse(assess_buffer(10, []).stable)
        self.assertFalse(assess_buffer(60, [31, 53]).stable)
        with self.assertRaises(ValueError):
            assess_buffer(60, [float("nan")])

    def test_auto_tune_probes_paced_round_trips_at_selected_blend(self):
        rt = Runtime.__new__(Runtime)
        rt.ms = 60
        rt.process = Mock(side_effect=lambda x, *_: x)
        # Clock reads are epoch, then due check, send and reply for each block.
        with patch("voicechanger.runtime.time") as clock:
            clock.perf_counter.side_effect = [0, 0, 0, 0.020, 0.020, 0.060, 0.093]
            times = rt._probe(2, 0.25, lambda: False)
            self.assertEqual(times, [20, 33])
            self.assertAlmostEqual(clock.sleep.call_args.args[0], 0.04)
        for call in rt.process.call_args_list:
            self.assertEqual(call.args[0].shape, (60 * 48,))
            self.assertEqual(call.args[1:], (0, 0, 0.25))
        with self.assertRaises(InterruptedError):
            rt._probe(1, 0.25, lambda: True)
        self.assertEqual(rt.process.call_count, 2)

    def test_octave_errors_with_stable_neighbors(self):
        for glitch in (110, 440):
            f = np.array([220, 222, glitch, 218, 220], dtype="f")
            np.testing.assert_allclose(fix_octaves(f), [220, 222, 220, 218, 220])

    def test_one_missing_estimate_requires_two_steady_neighbors_on_each_side(self):
        steady = np.array([219, 222, 0, 218, 220], dtype="f")
        np.testing.assert_allclose(fix_octaves(steady), [219, 222, 220, 218, 220])

    def test_keep_unvoiced_gaps_and_real_pitch_changes(self):
        for values in (
            [0, 220, 0],
            [200, 0, 200],
            [200, 201, 0, 0, 201, 202],
            [0, 200, 0, 200, 201],
            [200, 201, 0, 200, 0],
            [170, 180, 0, 200, 210],
            [180, 180, 0, 360, 360],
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
