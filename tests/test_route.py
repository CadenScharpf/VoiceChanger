"""Offline checks for the hardware test's onset detector and release thresholds."""

import unittest
from unittest.mock import patch

import numpy as np

from tests.route import CableProbe, summarize


class RouteMetrics(unittest.TestCase):
    def test_hundred_trial_cutoffs_are_inclusive(self):
        for kind, target in (("effects", 60), ("pads", 60), ("ai", 200)):
            with self.subTest(kind=kind):
                values = [target] * 95 + [target + 1] * 5
                self.assertEqual(summarize(kind, values), (target, target, True))
                values[0] += 1
                self.assertFalse(summarize(kind, values)[2])
        for invalid in ([], [-1], [np.nan]):
            with self.assertRaises(ValueError):
                summarize("effects", invalid)

    def test_detector_ignores_old_audio_and_counts_gaps(self):
        probe = CableProbe()
        probe.peaks.extend([(1.1, 0.1, False), (2, 0.0, False)])
        with patch("tests.route.time") as clock:
            clock.perf_counter.return_value = 2.04
            block = np.full((480, 2), -0.01, dtype="f")
            probe.measure(block, len(block), None, False)
            block.fill(0)
        probe.peaks.extend([(2.05, 0, False), (2.06, 0.1, False), (2.07, 0.1, False)])
        onset, gaps = probe.trial(2, 2.1)
        self.assertAlmostEqual(onset, 40)
        self.assertEqual(gaps, 1)
        with self.assertRaises(RuntimeError):
            probe.quiet(2)
        probe.peaks.extend([(3 + i / 100, 0, False) for i in range(10)])
        probe.quiet(3)
        with self.assertRaises(RuntimeError):
            probe.trial(3, 3.1)
        probe.peaks.append((3.11, 0, True))
        with self.assertRaises(RuntimeError):
            probe.trial(2, 3.1)
