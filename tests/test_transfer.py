"""Transfer-time distribution tests (offline, configuration assumptions)."""
import math
import os
import statistics
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import transfer as T


def inputs(**kw):
    base = {"station_code": "KPD", "familiarity": "REGULAR",
            "extra_time_required": False}
    base.update(kw)
    return T.TransferInputs(**base)


class ConversionTests(unittest.TestCase):
    def test_frozen_formulas(self):
        mu, sig = T.lognormal_params(300.0, 120.0)
        self.assertAlmostEqual(sig, math.sqrt(math.log1p((120.0 / 300.0) ** 2)))
        self.assertAlmostEqual(mu, math.log(300.0) - sig ** 2 / 2.0)
        # Median of the LogNormal recovers exp(mu_log).
        self.assertAlmostEqual(math.exp(mu),
                               T.sample_transfer_seconds(
                                   T.build_transfer_distribution(inputs()),
                                   0.5), delta=200.0)

    def test_median_matches_exp_mu(self):
        dist = T.build_transfer_distribution(inputs())
        self.assertAlmostEqual(T.sample_transfer_seconds(dist, 0.5),
                               math.exp(dist.mu_log))

    def test_invalid_moments_rejected(self):
        for bad in (0.0, -5.0, float("nan"), float("inf")):
            with self.assertRaises(T.TransferError):
                T.lognormal_params(bad, 10.0)
            with self.assertRaises(T.TransferError):
                T.lognormal_params(100.0, bad)
        with self.assertRaises(T.TransferError):
            T.lognormal_params(True, 10.0)


class TableTests(unittest.TestCase):
    def test_platform_cases(self):
        same = T.build_transfer_distribution(inputs(arrival_platform="1",
                                                    departure_platform="1"))
        self.assertEqual(same.platform_case, T.PLATFORM_SAME)
        self.assertEqual(same.reasons, ())
        cross = T.build_transfer_distribution(inputs(arrival_platform="1",
                                                     departure_platform="2"))
        self.assertEqual(cross.platform_case, T.PLATFORM_CROSS)
        unknown = T.build_transfer_distribution(inputs(arrival_platform="1"))
        self.assertEqual(unknown.platform_case, T.PLATFORM_UNKNOWN)
        self.assertIn("unknown_platform_widened", unknown.reasons)
        # Case-insensitive equality still counts as the same platform.
        ci = T.build_transfer_distribution(inputs(arrival_platform="2A",
                                                  departure_platform="2a"))
        self.assertEqual(ci.platform_case, T.PLATFORM_SAME)

    def test_unknown_widens_sigma(self):
        same = T.build_transfer_distribution(inputs(arrival_platform="1",
                                                    departure_platform="1"))
        unknown = T.build_transfer_distribution(inputs())
        self.assertGreater(unknown.stddev_seconds, same.stddev_seconds)
        cross = T.build_transfer_distribution(inputs(arrival_platform="1",
                                                     departure_platform="3"))
        self.assertGreater(cross.stddev_seconds, same.stddev_seconds)

    def test_familiarity_ordering(self):
        means = [T.build_transfer_distribution(
            inputs(familiarity=f)).mean_seconds
            for f in ("REGULAR", "OCCASIONAL", "FIRST_TIME")]
        self.assertEqual(means, sorted(means))

    def test_extra_time_toggle(self):
        plain = T.build_transfer_distribution(inputs())
        extra = T.build_transfer_distribution(inputs(extra_time_required=True))
        self.assertAlmostEqual(extra.mean_seconds - plain.mean_seconds,
                               T.EXTRA_TIME_MEAN_SECONDS)
        self.assertEqual(extra.stddev_seconds, plain.stddev_seconds)
        self.assertIn("extra_time_required", extra.assumptions[3])

    def test_invalid_inputs_fail_closed(self):
        with self.assertRaises(T.TransferError):
            T.build_transfer_distribution(inputs(familiarity="VIP"))
        with self.assertRaises(T.TransferError):
            T.build_transfer_distribution(inputs(station_code=""))
        with self.assertRaises(T.TransferError):
            T.build_transfer_distribution(
                inputs(extra_time_required="yes"))  # type: ignore[arg-type]

    def test_assumption_lineage(self):
        dist = T.build_transfer_distribution(inputs())
        self.assertEqual(dist.family, "LOGNORMAL")
        self.assertEqual(dist.provenance, "ESTIMATED")
        self.assertTrue(dist.degraded)
        self.assertEqual(dist.config_version, T.TRANSFER_PROFILE_VERSION)
        self.assertTrue(dist.assumptions[0].startswith("config="))


class SamplingTests(unittest.TestCase):
    def test_monotonic_and_positive(self):
        dist = T.build_transfer_distribution(inputs())
        draws = [T.sample_transfer_seconds(dist, u)
                 for u in (0.01, 0.25, 0.5, 0.75, 0.99)]
        self.assertEqual(draws, sorted(draws))
        self.assertTrue(all(v > 0 for v in draws))

    def test_zero_draw_is_zero(self):
        dist = T.build_transfer_distribution(inputs())
        self.assertEqual(T.sample_transfer_seconds(dist, 0.0), 0.0)

    def test_invalid_draws_rejected(self):
        dist = T.build_transfer_distribution(inputs())
        for bad in (-0.1, 1.0, 2.0, float("nan"), float("inf"), True):
            with self.assertRaises(T.TransferError):
                T.sample_transfer_seconds(dist, bad)


if __name__ == "__main__":
    unittest.main()
