"""Cable setup tests using in-memory loopback only."""

import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np

from voicechanger import routecheck


class CableTests(unittest.TestCase):
    def setUp(self):
        self.sd = Mock()
        self.pair = {"send": 6, "receive": 8}
        self.enterContext(patch.dict(sys.modules, {"sounddevice": self.sd}))
        self.enterContext(patch.object(routecheck, "devices", return_value=({}, {}, self.pair)))
        self.enterContext(
            patch.object(routecheck, "stream_options", side_effect=lambda i, _kind: {"device": i})
        )
        self.test = routecheck.CableCheck()
        self.addCleanup(self.test.stop)

    def push(self, samples):
        self.test.capture(samples[:, None], len(samples), None, False)

    def test_uses_only_cable_and_verifies_delayed_attenuated_return(self):
        self.test.start(self.pair)
        self.assertEqual(self.sd.InputStream.call_args.kwargs["device"], 8)
        self.assertEqual(self.sd.OutputStream.call_args.kwargs["device"], 6)
        self.push(np.zeros(18000))
        self.assertIsNone(self.test.poll())
        out = np.empty((74000, 2), dtype="f")
        self.test.play(out, len(out), None, False)
        self.push(np.zeros(2400))
        self.push(out[:, 0] * 0.25)
        self.assertIn("Verified", self.test.poll())
        self.test.stop()
        self.assertFalse(self.test.data.any())
        self.assertFalse(self.test.streams)
        self.sd.InputStream.return_value.close.assert_called_once()
        self.sd.OutputStream.return_value.close.assert_called_once()

    def test_talkative_endpoint_suppresses_test_playback(self):
        self.test.start(self.pair)
        self.push(np.full(18000, 0.1))
        self.assertIn("already", self.test.poll())
        out = np.empty((480, 2), dtype="f")
        self.test.play(out, len(out), None, False)
        self.assertFalse(out.any())

    def test_wrong_or_silent_audio_does_not_verify(self):
        for level in (0, 0.4):
            self.assertFalse(routecheck.matches_clip(self.test.clip, np.full(62000, level)))

    def test_changed_pair_never_opens_a_device(self):
        with self.assertRaises(ValueError):
            self.test.start({"send": 1, "receive": 2})
        self.sd.InputStream.assert_not_called()
        self.sd.OutputStream.assert_not_called()

    def test_partial_open_closes_receiver(self):
        self.sd.OutputStream.side_effect = RuntimeError("Unavailable")
        with self.assertRaises(RuntimeError):
            self.test.start(self.pair)
        self.sd.InputStream.return_value.close.assert_called_once()
