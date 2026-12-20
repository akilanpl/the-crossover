"""Config single-source-of-truth: defaults must equal frozen values."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import config as C
from crossover import forecast as F
from crossover import policy as P
from crossover import risk as R


class ConfigDefaults(unittest.TestCase):
    def test_frozen_defaults_unchanged(self):
        self.assertEqual(
            (C.WATCH_THRESHOLD_CAUTIOUS, C.WATCH_THRESHOLD_BALANCED,
             C.WATCH_THRESHOLD_RELAXED), (0.20, 0.30, 0.40))
        self.assertEqual(
            (C.ACT_NOW_THRESHOLD_CAUTIOUS, C.ACT_NOW_THRESHOLD_BALANCED,
             C.ACT_NOW_THRESHOLD_RELAXED), (0.45, 0.60, 0.70))
        self.assertEqual(C.CLEAR_THRESHOLD, 0.15)
        self.assertEqual(C.ALERT_COOLDOWN_SECONDS, 900)
        self.assertEqual(
            (C.MONTE_CARLO_SAMPLES, C.MIN_VALID_MONTE_CARLO_SAMPLES),
            (2000, 1600))
        self.assertEqual(
            (C.TRAIN1_BASELINE_SIGMA_MINUTES, C.TRAIN2_BASE_SIGMA_MINUTES,
             C.TRAIN2_UNCERTAINTY_GROWTH_PER_HOUR), (10.0, 3.0, 4.0))

    def test_modules_read_config(self):
        config = P.PolicyConfig()
        self.assertEqual(config.watch_thresholds["BALANCED"], 0.30)
        self.assertEqual(config.act_thresholds["BALANCED"], 0.60)
        self.assertEqual(config.clear_threshold, 0.15)
        self.assertEqual(config.cooldown_seconds, 900)
        self.assertEqual(R.MONTE_CARLO_SAMPLES, 2000)
        self.assertEqual(R.MIN_VALID_MONTE_CARLO_SAMPLES, 1600)
        self.assertEqual(F.TRAIN1_BASELINE_SIGMA_MINUTES, 10.0)
        self.assertEqual(F.TRAIN2_BASE_SIGMA_MINUTES, 3.0)


if __name__ == "__main__":
    unittest.main()
