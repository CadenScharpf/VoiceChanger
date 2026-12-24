"""Offline signal and routing tests. No drivers, files, speakers, or real mic."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from tests.test_audio import audio, capture, drain, render
from voicechanger.board import Board, Pad
from voicechanger.effects import EFFECTS, HOP, EffectRuntime, passes_natural, pitch_range


def frames(runtime, x, *, ticket=1, pitch=0):
    return np.concatenate([runtime.process(frame, ticket, pitch) for frame in x.reshape(-1, HOP)])


class Effects(unittest.TestCase):
    def test_pitch_controls_have_no_dead_zone_even_for_stacked_presets(self):
        self.assertEqual(pitch_range("high"), (-12, 7, 5))
        self.assertEqual(pitch_range("demonic"), (-4, 12, -8))
        self.assertEqual(pitch_range("local-ai"), (-12, 12, 0))
        self.assertEqual(pitch_range("custom", {"chain": ["deep", "helium"]}), (-12, 8, 4))
        for key, expected in (("high", (-12, 0, 12)), ("deep", (0, 12, -12))):
            params = {"chain": [key] * 4}
            lo, hi, base = pitch_range("custom", params)
            self.assertEqual((lo, hi, base), expected)
            self.assertTrue(-12 <= base + lo < base + hi <= 12)
        x = np.random.default_rng(7).standard_normal(6 * HOP, dtype="f")
        # Four High stages have a capped +12 base. A -12 adjustment cancels it.
        stacked = EffectRuntime("custom", {"chain": ["high"] * 4})
        np.testing.assert_array_equal(frames(stacked, x, pitch=-12), x)

    def test_dry_voice_indicator_follows_the_actual_signal_path(self):
        self.assertTrue(passes_natural("natural"))
        self.assertTrue(passes_natural("high", -5))
        self.assertTrue(passes_natural("radio", 5, {"mix": 0}))
        self.assertTrue(passes_natural("custom", -5, {"chain": ["natural", "high"]}))
        self.assertFalse(passes_natural("custom", -5, {"chain": ["robot", "high"]}))
        self.assertFalse(passes_natural("deep", 5))  # Tone stage still active.
        self.assertFalse(passes_natural("high", -4))
        self.assertFalse(passes_natural("natural", 1))
        self.assertFalse(passes_natural("imported-model", 0, {"mix": 0}))

    def test_all_effects_preserve_duration_and_natural_is_transparent(self):
        x = np.random.default_rng(77).standard_normal(HOP * 40, dtype="f") * 0.1
        for key in EFFECTS:
            with self.subTest(key=key):
                y = frames(EffectRuntime(key), x)
                self.assertEqual(y.shape, x.shape)
                self.assertEqual(y.dtype, x.dtype)
                self.assertTrue(np.all(np.isfinite(y)))
                self.assertGreater(np.max(abs(y)), 0.001)
                self.assertEqual(np.array_equal(x, y), key == "natural")

    def test_impulse_spacing_tracks_pitch_in_both_directions(self):
        # Measure time-domain landmark separation after hop alignment settles.
        x = np.zeros(HOP * 32, dtype="f")
        x[::180] = 0.4
        for key, shift in (("helium", 9), ("deep", -5), ("high", 5), ("demonic", -8)):
            with self.subTest(key=key):
                y = frames(EffectRuntime(key), x)[5 * HOP :]
                gaps = np.diff(np.flatnonzero(y > 0.12))
                expected = 180 * 2 ** (-shift / 12)
                self.assertAlmostEqual(np.median(gaps[gaps > 40]), expected, delta=4)
        # The common pitch slider is additive with the preset.
        np.testing.assert_array_equal(frames(EffectRuntime("high"), x, pitch=-5), x)

    def test_echo_parameters_and_generation_reset(self):
        x = np.zeros(HOP * 13, dtype="f")
        x[0] = 0.5
        echo = EffectRuntime("echo", {"delay_ms": 40, "feedback": 0.25})
        y = frames(echo, x)
        self.assertAlmostEqual(y[4 * HOP], 0.26)
        self.assertAlmostEqual(y[8 * HOP], 0.065)
        np.testing.assert_array_equal(frames(echo, x * 0, ticket=2), 0.0)

    def test_custom_chain_and_mix_are_live(self):
        source = np.full(HOP, 0.2, dtype="f")
        chain = EffectRuntime("custom", {"chain": ["robot", "radio"]})
        first = EffectRuntime("robot").process(source, 1)
        expected = EffectRuntime("radio").process(first, 1)
        np.testing.assert_allclose(chain.process(source, 1), expected)
        chain.set_params({"mix": 0})
        np.testing.assert_array_equal(chain.process(source, 1), source)
        chain.set_params({"mix": 1, "chain": ["deep"]})
        self.assertFalse(np.array_equal(chain.process(source, 1), source))
        with self.assertRaises(ValueError):
            chain.set_params({"chain": ["custom"]})
        with self.assertRaises(ValueError):
            chain.set_params({"chain": ["unknown"]})

    def test_gate_and_tone(self):
        def output(gate, bright, level=0.0005):
            live = audio.Live(EffectRuntime("natural"))
            live.active = True
            live.gate_db = gate
            live.brightness = bright
            live.capture(np.full((HOP, 1), level, dtype="f"), HOP, None, False)
            drain(live)
            live.active = live.primed = True
            return render(live)

        np.testing.assert_array_equal(output(-60, 0), 0.0)
        np.testing.assert_allclose(output(-90, 0), 0.0005)
        self.assertGreater(output(-60, 1, 0.1)[0, 0], 0.1)
        self.assertLess(output(-60, -1, 0.1)[0, 0], 0.1)


def monitor(live):
    block = np.full((HOP, 2), np.nan, dtype="f")
    live.monitor(block, HOP, None, False)
    return block


class Mixer(unittest.TestCase):
    def setUp(self):
        self.live = audio.Live(EffectRuntime("natural"))
        self.live.active = self.live.primed = True
        self.live.board = Mock()
        self.live.board.render.side_effect = lambda n, dest: np.full(
            n, 0.125 if dest == "local" else 0.25, dtype="f"
        )
        self.live.outbox.append((self.live.ticket, np.full(HOP, 0.5, dtype="f")))

    def test_preview_only_consumes_local_clips(self):
        np.testing.assert_array_equal(render(self.live), 0.625)
        self.live.board.render.assert_called_once_with(HOP, "local")

    def test_send_never_routes_private_clips(self):
        self.live.sending = True
        np.testing.assert_array_equal(render(self.live), 0.75)
        np.testing.assert_array_equal(monitor(self.live), 0.125)
        self.assertEqual(self.live.board.render.call_count, 2)

    def test_independent_playheads_with_real_board_while_muted(self):
        work = Path(__file__).resolve().parents[1] / "work"
        work.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=work) as temp:
            live = self.live
            live.board = board = Board(temp, defaults=temp)
            live.sending = True
            live.mute(True)
            samples = np.repeat(np.array([0.125, -0.5], dtype="f"), HOP)
            board.pads[0] = Pad(name="Test", samples=samples, end=len(samples) / audio.RATE)
            self.assertTrue(board.trigger(0, send=True))
            np.testing.assert_array_equal(render(live), 0.125)
            np.testing.assert_array_equal(render(live), -0.5)
            np.testing.assert_array_equal(monitor(live), 0.125)
            np.testing.assert_array_equal(monitor(live), -0.5)
            self.assertTrue(board.trigger(0, send=True, preview=True))
            np.testing.assert_array_equal(render(live), 0)
            np.testing.assert_array_equal(monitor(live), 0.125)

    def test_discard_old_runtime_result_if_switched_during_processing(self):
        live = self.live
        worker = Mock(ms=10)
        live.switch(worker)

        def swap(*args):
            live.switch(EffectRuntime("high"))
            live.active = False
            return np.full(HOP, 0.42, dtype="f")

        worker.process.side_effect = swap
        capture(live, 1)
        live._process()
        self.assertFalse(live.outbox)
        self.assertFalse(live.error)

    def test_monitor_is_independent_and_mute_keeps_clips(self):
        live = self.live
        live.hear_self = live.sending = True
        np.testing.assert_array_equal(render(live), 0.75)
        np.testing.assert_array_equal(monitor(live), 0.625)
        live.mute(True)
        np.testing.assert_array_equal(render(live), 0.25)
        np.testing.assert_array_equal(monitor(live), 0.125)
        live.stop()
        np.testing.assert_array_equal(render(live), 0)
        np.testing.assert_array_equal(monitor(live), 0)

    def test_live_switch_keeps_mute_and_board_but_discards_prior_audio(self):
        live = self.live
        live.hear_self = live.sending = True
        render(live)
        original = live.ticket
        live.switch(Mock(ms=120))
        self.assertEqual(live.ticks, 12)
        self.assertNotEqual(live.ticket, original)
        np.testing.assert_array_equal(monitor(live), 0.125)
        live.mute(True)
        board = live.board
        live.switch(EffectRuntime("radio"))
        self.assertEqual(live.ticks, 1)
        self.assertTrue(live.muted and live.sending and live.active)
        self.assertIs(live.board, board)
        np.testing.assert_array_equal(render(live), 0.25)

    def test_invalid_monitor_rejected_without_opening_stream(self):
        with (
            patch.object(
                audio,
                "devices",
                return_value=({"mic": 0}, {"phones": 1}, {"send": 3, "receive": 4}),
            ),
            patch.object(audio, "stream_options", side_effect=AssertionError("unsafe route")),
        ):
            self.live.monitor_device = 3
            with self.assertRaises(ValueError):
                self.live.start(0, 3, send=True)

    def test_mixer_limits_peaks_and_fails_silent(self):
        self.live.board.render.side_effect = lambda n, dest: np.full(n, 3, dtype="f")
        self.assertLess(abs(render(self.live)).max(), 1.0)
        self.live.board.render.side_effect = RuntimeError("Mixer error")
        np.testing.assert_array_equal(render(self.live), 0)
        self.assertIn("Mixer error", self.live.error)


if __name__ == "__main__":
    unittest.main()
