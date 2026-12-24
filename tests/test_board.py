"""Numeric, in-memory mixer checks. No media, recording or devices are used."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from voicechanger.board import FADE, RATE, Board, Pad, decode


def pad(values=(0.1, 0.2, 0.3, 0.4), **options):
    samples = np.array(values, dtype="f")
    return Pad("Test", end=len(samples) / RATE, samples=samples, **options).checked()


class Mixer(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[1] / "work"
        base.mkdir(exist_ok=True)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base)))
        self.board = Board(self.folder, defaults=self.folder / "no-factory-files")
        self.board.pads[0] = pad()

    def test_playheads_advance_independently_and_pad_restarts(self):
        b = self.board
        self.assertEqual(len(b.pads), 12)
        self.assertFalse(b.trigger(11))
        self.assertTrue(b.trigger(0, send=True))
        np.testing.assert_allclose(b.render(3, "send"), [0.1, 0.2, 0.3])
        np.testing.assert_allclose(b.render(1, "local"), [0.1])
        b.trigger(0, send=True)
        np.testing.assert_allclose(b.render(6, "local"), [0.1, 0.2, 0.3, 0.4, 0.0, 0.0])
        self.assertEqual(b.active, {0})
        np.testing.assert_allclose(b.render(4, "send"), [0.1, 0.2, 0.3, 0.4])
        self.assertFalse(b.active)

    def test_private_and_already_playing_clips_never_appear_on_send(self):
        b = self.board
        b.trigger(0)
        np.testing.assert_allclose(b.render(2, "local"), [0.1, 0.2])
        np.testing.assert_array_equal(b.render(4, "send"), 0)
        b.trigger(0, send=True)
        b.routes(True, False)
        b.routes(True, True)
        np.testing.assert_array_equal(b.render(4, "send"), 0)
        np.testing.assert_allclose(b.render(2, "local"), [0.1, 0.2])
        b.routes(False, True)
        b.trigger(0, send=True)
        np.testing.assert_array_equal(b.render(4, "local"), 0)
        b.trigger(0, send=True, preview=True)
        np.testing.assert_array_equal(b.render(4, "send"), 0)
        np.testing.assert_allclose(b.render(4, "local"), [0.1, 0.2, 0.3, 0.4])

    def test_trim_loop_and_levels(self):
        b = self.board
        b.edit(0, name="Edited", start=1 / RATE, end=3 / RATE, gain=0.5, loop=True)
        b.volume = 0.5
        b.trigger(0, send=True)
        first = b.render(5, "send")
        self.assertEqual(first.dtype, np.float32)
        np.testing.assert_allclose(first, [0.05, 0.075, 0.05, 0.075, 0.05])
        np.testing.assert_allclose(b.render(2, "send"), [0.075, 0.05])
        b.stop_route("send")
        self.assertEqual(b.active_for("local"), {0})
        self.assertFalse(b.active_for("send"))
        b.stop(0)
        self.assertFalse(b.active)
        with self.assertRaises(ValueError):
            b.edit(0, name="Invalid", start=1, end=0.5, gain=0.75, loop=False)
        self.assertEqual(b.pads[0].name, "Edited")

    def test_independent_levels_preserve_playheads_and_apply_to_previews(self):
        b = self.board
        b.volume, b.local_volume, b.send_volume = 0.5, 0.25, 0.75
        b.trigger(0, send=True)
        np.testing.assert_allclose(b.render(2, "local"), [0.0125, 0.025])
        np.testing.assert_allclose(b.render(2, "send"), [0.0375, 0.075])
        b.send_volume = 0
        np.testing.assert_allclose(b.render(1, "local"), [0.0375])
        np.testing.assert_array_equal(b.render(1, "send"), 0)
        b.send_volume = 1
        np.testing.assert_allclose(b.render(1, "send"), [0.2])
        b.trigger(0, send=True, preview=True)
        np.testing.assert_allclose(b.render(1, "local"), [0.0125])
        np.testing.assert_array_equal(b.render(1, "send"), 0)

    def test_fifth_pad_crossfades_oldest_over_multiple_callbacks(self):
        b = self.board
        for i in range(5):
            b.pads[i] = pad([i * 0.05], loop=True)
            b.trigger(i, send=True)
        self.assertEqual(b.active, {1, 2, 3, 4})
        data = np.concatenate([b.render(51, "send"), b.render(len(FADE) - 51, "send")])
        np.testing.assert_allclose(data, 0.30 + 0.2 * FADE, atol=1e-6)
        self.assertAlmostEqual(float(b.render(1, "send")[0]), 0.5, places=5)
        b.stop_all()
        for route in ("send", "local"):
            np.testing.assert_array_equal(b.render(480, route), 0)

    def test_failure_to_save_replacement_preserves_previous_pad(self):
        b = self.board
        before = b.pads[0]
        with patch.object(b, "save", side_effect=OSError("full")), self.assertRaises(OSError):
            b.put(0, pad([0.01]))
        self.assertIs(before, b.pads[0])

    def test_recording_is_an_independent_private_copy_and_never_starts_playing(self):
        board = self.board
        board.pads[0] = Pad()
        samples = np.array([0.2, -0.3, 0.0], "f")
        board.add_recording(3, "   Callout   ", samples)
        samples.fill(0)
        self.assertFalse(board.active)
        self.assertFalse(board.pads[3].samples.flags.writeable)
        np.testing.assert_allclose(board.pads[3].samples, [0.2, -0.3, 0.0])
        restored = Board(self.folder)
        self.assertEqual(restored.pads[3].name, "Callout")
        self.assertEqual(restored.pads[3].filename, "")
        np.testing.assert_array_equal(restored.pads[3].samples, board.pads[3].samples)
        restored.remove(3)
        self.assertFalse((board.folder / board.pads[3].asset).exists())

    def test_recording_save_failure_discards_asset_and_never_replaces_an_occupied_pad(self):
        b = self.board
        samples = np.array([0.15], "f")
        old = b.pads[0]
        for i in (-1, 0, 12):
            with self.assertRaisesRegex(ValueError, "empty"):
                b.add_recording(i, "Clip", samples)
        for invalid in (np.array([]), np.array([[0]]), np.array([np.nan]), np.array([1.2])):
            with self.assertRaises(ValueError):
                b.add_recording(3, "Clip", invalid)
        with self.assertRaises(ValueError):
            b.add_recording(3, "    ", samples)
        with patch.object(b, "save", side_effect=OSError("full")), self.assertRaises(OSError):
            b.add_recording(3, "Clip", samples)
        self.assertIs(b.pads[0], old)
        self.assertFalse(b.pads[3].loaded)
        self.assertEqual(list(b.folder.glob("*.pcm")), [])

    def test_read_saved_settings_and_recover_from_missing_clip(self):
        b = self.board
        b.pads[0] = pad(asset="a" * 32 + ".pcm")
        b.volume = 0.37
        b.routes(False, True)
        restored = Board(self.folder)
        self.assertFalse(restored.monitor)
        self.assertTrue(restored.send_enabled)
        self.assertEqual(restored.volume, 0.37)
        self.assertFalse(restored.pads[0].loaded)
        self.assertTrue(restored.warning)

    def test_factory_defaults_only_once_even_after_removal(self):
        src = self.folder / "01-test_clip.wav"
        with (
            patch.object(Path, "glob", return_value=[src]),
            patch.object(Board, "prepare", return_value=pad()) as prepare,
        ):
            b = Board(self.folder)
            self.assertEqual(b.pads[0].name, "test clip")
            self.assertEqual(b.pads[0].gain, 0.5)
            b.remove(0)
            self.assertFalse(Board(self.folder).pads[0].loaded)
            prepare.assert_called_once_with(src)

    def test_import_downmix_and_nan_rejection(self):
        with patch("soundfile.SoundFile") as open_clip:
            source = open_clip.return_value.__enter__.return_value
            source.samplerate, source.frames, source.channels = RATE, 2, 2
            source.read.return_value = np.array([[0.1, 0.3], [0.2, 0.6]], dtype="f")
            for fmt in ("WAV", "MP3", "OGG"):
                source.format = fmt
                np.testing.assert_allclose(decode(f"test.{fmt}"), [0.2, 0.4])
            source.read.return_value[0, 0] = np.nan
            with self.assertRaisesRegex(ValueError, "Invalid"):
                decode("test.ogg")
