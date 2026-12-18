"""Joint Monte Carlo P(miss) tests (offline, synthetic inputs)."""
import datetime as dt
import math
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import risk as R
from crossover import transfer as T
from crossover.enums import DataConfidence, Provenance
from crossover.forecast import DelayEstimate


DAY = dt.date(2026, 12, 17)


def est(role, event, mean=None, sigma=None, usable=True, prov=Provenance.LIVE,
        conf=DataConfidence.HIGH, method="M", **kw):
    params = {"train_role": role, "event": event, "usable": usable,
              "mean_minutes": mean, "sigma_minutes": sigma,
              "mean_provenance": prov, "confidence": conf,
              "method": method, "model_version": "M"}
    params.update(kw)
    return DelayEstimate(**params)


def transfer(**kw):
    base = {"station_code": "KPD", "familiarity": "OCCASIONAL",
            "extra_time_required": False, "arrival_platform": "1",
            "departure_platform": "1"}
    base.update(kw)
    return T.build_transfer_distribution(T.TransferInputs(**base))


def risk_inputs(train1=None, train2=None, a1=None, d2=None, **kw):
    a1 = a1 or dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
    d2 = d2 or dt.datetime(2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc)
    params = {"train1": train1, "train2": train2, "transfer": transfer(),
              "scheduled_arrival_1_utc": a1, "scheduled_departure_2_utc": d2}
    params.update(kw)
    return R.RiskInputs(**params)


def live_pair(d1=9.0, s1=10.0, d2=12.0, s2=5.0):
    return (est("TRAIN1", "ARRIVAL", d1, s1),
            est("TRAIN2", "DEPARTURE", d2, s2))


class DeterministicTests(unittest.TestCase):
    def test_forced_miss_is_exactly_one(self):
        # Latest permissible end precedes arrival: every draw misses.
        t1, t2 = live_pair(d1=0.0, s1=0.0, d2=0.0, s2=0.0)
        a1 = dt.datetime(2026, 12, 17, 8, 0, tzinfo=dt.timezone.utc)
        d2 = dt.datetime(2026, 12, 17, 8, 1, tzinfo=dt.timezone.utc)
        out = R.evaluate_connection(risk_inputs(t1, t2, a1, d2, seed=3))
        self.assertTrue(out.usable)
        self.assertEqual(out.p_miss, 1.0)
        self.assertEqual(out.n_valid, out.n_samples)
        self.assertEqual(out.n_missed, out.n_valid)

    def test_generous_buffer_is_zero_with_pinned_seed(self):
        t1, t2 = live_pair(d1=0.0, s1=0.0, d2=0.0, s2=0.0)
        a1 = dt.datetime(2026, 12, 17, 8, 0, tzinfo=dt.timezone.utc)
        d2 = dt.datetime(2026, 12, 17, 14, 0, tzinfo=dt.timezone.utc)
        out = R.evaluate_connection(risk_inputs(t1, t2, a1, d2, seed=11))
        self.assertTrue(out.usable)
        self.assertEqual(out.p_miss, 0.0)
        self.assertEqual(out.mc_standard_error, 0.0)

    def test_mid_case_strictly_between(self):
        t1, t2 = live_pair(d1=30.0)
        out = R.evaluate_connection(risk_inputs(
            t1, t2,
            transfer=transfer(familiarity="FIRST_TIME",
                              extra_time_required=True),
            seed=7))
        self.assertTrue(out.usable)
        self.assertGreater(out.p_miss, 0.0)
        self.assertLess(out.p_miss, 1.0)
        self.assertEqual(out.n_valid, out.n_samples)


class DirectionTests(unittest.TestCase):
    def base(self, seed=7):
        t1, t2 = live_pair()
        return R.evaluate_connection(risk_inputs(t1, t2, seed=seed))

    def test_train1_delay_increases_risk(self):
        low = R.evaluate_connection(risk_inputs(*live_pair(d1=0.0), seed=7))
        high = R.evaluate_connection(risk_inputs(*live_pair(d1=45.0), seed=7))
        self.assertLess(low.p_miss, high.p_miss)

    def test_train2_delay_decreases_risk(self):
        early = R.evaluate_connection(risk_inputs(*live_pair(d2=-30.0), seed=7))
        late = R.evaluate_connection(risk_inputs(*live_pair(d2=40.0), seed=7))
        self.assertGreater(early.p_miss, late.p_miss)

    def test_transfer_duration_increases_risk(self):
        t1, t2 = live_pair()
        quick = R.evaluate_connection(risk_inputs(
            t1, t2, transfer=transfer(familiarity="REGULAR"), seed=7))
        slow = R.evaluate_connection(risk_inputs(
            t1, t2, transfer=transfer(familiarity="FIRST_TIME",
                                      extra_time_required=True), seed=7))
        self.assertLess(quick.p_miss, slow.p_miss)

    def test_extra_time_toggle_matches_contract(self):
        plain = transfer()
        extra = transfer(extra_time_required=True)
        self.assertAlmostEqual(extra.mean_seconds - plain.mean_seconds, 300.0)

    def test_delayed_train2_can_rescue(self):
        # A Train 1 delay that alone misses is rescued by a late Train 2.
        t1, _ = live_pair(d1=60.0, s1=0.0)
        _, t2late = live_pair(d2=60.0, s2=0.0)
        _, t2early = live_pair(d2=0.0, s2=0.0)
        doomed = R.evaluate_connection(risk_inputs(t1, t2early, seed=7))
        rescued = R.evaluate_connection(risk_inputs(t1, t2late, seed=7))
        self.assertEqual(doomed.p_miss, 1.0)
        self.assertEqual(rescued.p_miss, 0.0)


class BoundaryTests(unittest.TestCase):
    def test_boundary_is_strict(self):
        # Latest permissible end equals arrival, so any strictly positive
        # transfer duration misses: p_miss is exactly 1.0. This pins the
        # strict-> boundary rule (equality itself would count as made,
        # but transfer samples are always strictly positive).
        t1, t2 = live_pair(d1=0.0, s1=0.0, d2=0.0, s2=0.0)
        a1 = dt.datetime(2026, 12, 17, 8, 0, tzinfo=dt.timezone.utc)
        d2 = a1 + dt.timedelta(minutes=3)
        out = R.evaluate_connection(risk_inputs(t1, t2, a1, d2, seed=7))
        self.assertTrue(out.usable)
        self.assertEqual(out.p_miss, 1.0)

    def test_zero_variance_trains_are_constant(self):
        s, _ = R.select_sampler(est("TRAIN1", "ARRIVAL", 7.5, 0.0),
                                expected_role="TRAIN1", expected_event="ARRIVAL",
                                unavailable_reason="X")
        self.assertEqual([s.sample_delay_minutes(u) for u in (0.0, 0.5, 0.999)],
                         [7.5, 7.5, 7.5])

    def test_negative_delays_preserved(self):
        s, _ = R.select_sampler(est("TRAIN1", "ARRIVAL", -6.0, 2.0),
                                expected_role="TRAIN1", expected_event="ARRIVAL",
                                unavailable_reason="X")
        draws = [s.sample_delay_minutes(u) for u in (0.1, 0.5, 0.9)]
        self.assertLess(min(draws), 0.0)

    def test_cross_midnight_connection(self):
        t1, t2 = live_pair(d1=0.0, s1=0.0, d2=0.0, s2=0.0)
        a1 = dt.datetime(2026, 12, 17, 18, 20, tzinfo=dt.timezone.utc)
        d2 = dt.datetime(2026, 12, 17, 19, 10, tzinfo=dt.timezone.utc)
        out = R.evaluate_connection(risk_inputs(t1, t2, a1, d2, seed=7))
        self.assertTrue(out.usable)
        self.assertEqual(out.n_valid, out.n_samples)


class UnavailableTests(unittest.TestCase):
    def test_missing_train1_is_unusable_not_zero(self):
        _, t2 = live_pair()
        out = R.evaluate_connection(risk_inputs(None, t2, seed=7))
        self.assertFalse(out.usable)
        self.assertIsNone(out.p_miss)
        self.assertIn("TRAIN1_ARRIVAL_DELAY_UNAVAILABLE", out.reasons)

    def test_stale_train2_is_unusable(self):
        t1, _ = live_pair()
        stale = est("TRAIN2", "DEPARTURE", 5.0, 3.0, usable=False,
                    conf=DataConfidence.STALE, method="M2",
                    **{"reasons": ("stale_observation",)})
        out = R.evaluate_connection(risk_inputs(t1, stale, seed=7))
        self.assertFalse(out.usable)
        self.assertIn("TRAIN2_DEPARTURE_DELAY_UNAVAILABLE", out.reasons)
        self.assertIn("stale_observation", out.reasons)

    def test_mismatched_role_event_rejected(self):
        swapped = est("TRAIN2", "DEPARTURE", 5.0, 3.0)
        _, t2 = live_pair()
        out = R.evaluate_connection(risk_inputs(swapped, t2, seed=7))
        self.assertFalse(out.usable)
        self.assertIn("train_role_event_mismatch", out.reasons)

    def test_schedule_impossible_fails_fast(self):
        t1, t2 = live_pair()
        a1 = dt.datetime(2026, 12, 17, 9, 0, tzinfo=dt.timezone.utc)
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(t1, t2, a1, a1, seed=7))

    def test_naive_schedule_rejected(self):
        t1, t2 = live_pair()
        with self.assertRaises(Exception):
            R.evaluate_connection(risk_inputs(
                t1, t2,
                a1=dt.datetime(2026, 12, 17, 8, 0),
                d2=dt.datetime(2026, 12, 17, 9, 0), seed=7))

    def test_min_valid_samples_unmet(self):
        t1, t2 = live_pair()
        with mock.patch.object(R.random, "Random") as fake_rng:
            fake_rng.return_value.random.return_value = 0.0
            out = R.evaluate_connection(risk_inputs(t1, t2, seed=7,
                                                    min_valid_samples=1600))
        self.assertFalse(out.usable)
        self.assertIsNone(out.p_miss)
        self.assertIn(R.REASON_MIN_VALID_UNMET, out.reasons)
        self.assertEqual(out.n_valid, 0)
        self.assertEqual(sum(out.invalid_reasons.values()), out.n_samples)

    def test_invalid_construction_rejected(self):
        t1, t2 = live_pair()
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(t1, t2, n_samples=0, seed=7))
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(t1, t2, min_valid_samples=2001,
                                              seed=7))
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(t1, t2, seed=True))
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(
                t1, t2, dependence="CORRELATED", seed=7))


class ReproducibilityTests(unittest.TestCase):
    def test_fixed_seed_reproduces(self):
        t1, t2 = live_pair()
        first = R.evaluate_connection(risk_inputs(t1, t2, seed=42))
        second = R.evaluate_connection(risk_inputs(t1, t2, seed=42))
        self.assertEqual(first.p_miss, second.p_miss)
        self.assertEqual(first.n_missed, second.n_missed)
        self.assertEqual(first.evaluated_input_hash,
                         second.evaluated_input_hash)
        other = R.evaluate_connection(risk_inputs(t1, t2, seed=43))
        self.assertNotEqual(first.evaluated_input_hash,
                            other.evaluated_input_hash)

    def test_probability_bounds_and_error(self):
        t1, t2 = live_pair()
        out = R.evaluate_connection(risk_inputs(t1, t2, seed=7))
        self.assertGreaterEqual(out.p_miss, 0.0)
        self.assertLessEqual(out.p_miss, 1.0)
        self.assertEqual(out.n_missed + (out.n_valid - out.n_missed),
                         out.n_valid)
        self.assertEqual(sum(out.invalid_reasons.values()),
                         out.n_samples - out.n_valid)
        self.assertAlmostEqual(
            out.mc_standard_error,
            math.sqrt(out.p_miss * (1 - out.p_miss) / out.n_valid))
        self.assertNotIn("calibrat", " ".join(out.reasons).lower())
        self.assertIn("sampling_dependence_independent", out.reasons)


class QuantileAdapterTests(unittest.TestCase):
    def test_l1_quantiles_sampled(self):
        q = est("TRAIN1", "ARRIVAL", 14.0, 6.85, method="L1",
                q10_minutes=6.0, q50_minutes=14.0, q90_minutes=22.6)
        s, reasons = R.select_sampler(
            q, expected_role="TRAIN1", expected_event="ARRIVAL",
            unavailable_reason="TRAIN1_ARRIVAL_DELAY_UNAVAILABLE")
        self.assertEqual(reasons, ())
        self.assertEqual(s.family, R.FAMILY_QUANTILE)
        self.assertAlmostEqual(s.sample_delay_minutes(0.5), 14.0)
        t1, t2 = live_pair()
        out = R.evaluate_connection(risk_inputs(q, t2, seed=7))
        self.assertTrue(out.usable)

    def test_unordered_quantiles_rejected(self):
        # The DelayEstimate constructor itself refuses unordered quantiles:
        # they are never silently sorted or repaired, so the adapter can
        # never receive them through the public types.
        with self.assertRaises(ValueError):
            est("TRAIN1", "ARRIVAL", 14.0, 6.85, method="L1",
                q10_minutes=30.0, q50_minutes=14.0, q90_minutes=22.6)


class ZeroMissBoundTests(unittest.TestCase):
    def test_zero_miss_bound_at_2000(self):
        t1, t2 = live_pair(d1=0.0, s1=0.0, d2=0.0, s2=0.0)
        a1 = dt.datetime(2026, 12, 17, 8, 0, tzinfo=dt.timezone.utc)
        d2 = dt.datetime(2026, 12, 17, 14, 0, tzinfo=dt.timezone.utc)
        out = R.evaluate_connection(risk_inputs(t1, t2, a1, d2, seed=11))
        self.assertTrue(out.usable)
        self.assertEqual(out.p_miss, 0.0)
        self.assertEqual(out.mc_standard_error, 0.0)
        self.assertAlmostEqual(out.mc_upper_bound_95, 0.0015, places=4)
        self.assertAlmostEqual(out.mc_upper_bound_95,
                               1.0 - 0.05 ** (1.0 / out.n_valid))
        self.assertEqual(out.mc_bound_method, R.MC_BOUND_METHOD)
        self.assertIn(R.REASON_ZERO_MISS_BOUND, out.reasons)
        self.assertIn("calibration", R.ZERO_MISS_BOUND_EXPLANATION)

    def test_bound_uses_valid_draws_only(self):
        import random as std_random
        real = std_random.Random(7)
        calls = {"n": 0}
        def rigged():
            # First 300 raw draws are 0.0, invalidating the first 100
            # evaluations; the rest delegate to a real stream.
            calls["n"] += 1
            if calls["n"] <= 300:
                return 0.0
            return real.random()
        t1, t2 = live_pair(d1=30.0)
        with mock.patch.object(R.random, "Random") as fake_rng:
            fake_rng.return_value.random.side_effect = rigged
            out = R.evaluate_connection(risk_inputs(
                t1, t2,
                transfer=transfer(familiarity="FIRST_TIME",
                                  extra_time_required=True),
                seed=7))
        self.assertTrue(out.usable)
        self.assertEqual(out.n_valid, out.n_samples - 100)
        self.assertEqual(sum(out.invalid_reasons.values()), 100)
        if out.n_missed == 0:
            self.assertAlmostEqual(out.mc_upper_bound_95,
                                   1.0 - 0.05 ** (1.0 / out.n_valid))
        else:
            self.assertIsNone(out.mc_upper_bound_95)

    def test_all_miss_bound_is_one(self):
        t1, t2 = live_pair(d1=0.0, s1=0.0, d2=0.0, s2=0.0)
        a1 = dt.datetime(2026, 12, 17, 8, 0, tzinfo=dt.timezone.utc)
        d2 = a1 + dt.timedelta(minutes=3)
        out = R.evaluate_connection(risk_inputs(t1, t2, a1, d2, seed=7))
        self.assertEqual(out.p_miss, 1.0)
        self.assertEqual(out.mc_upper_bound_95, 1.0)
        self.assertEqual(out.mc_bound_method, R.MC_BOUND_METHOD)

    def test_interior_miss_has_no_bound(self):
        t1, t2 = live_pair(d1=30.0)
        out = R.evaluate_connection(risk_inputs(
            t1, t2,
            transfer=transfer(familiarity="FIRST_TIME",
                              extra_time_required=True),
            seed=7))
        self.assertGreater(out.n_missed, 0)
        self.assertLess(out.n_missed, out.n_valid)
        self.assertIsNone(out.mc_upper_bound_95)
        self.assertIsNone(out.mc_bound_method)
        self.assertNotIn(R.REASON_ZERO_MISS_BOUND, out.reasons)

    def test_unusable_has_no_bound(self):
        t1, t2 = live_pair()
        with mock.patch.object(R.random, "Random") as fake_rng:
            fake_rng.return_value.random.return_value = 0.0
            out = R.evaluate_connection(risk_inputs(t1, t2, seed=7,
                                                    min_valid_samples=1600))
        self.assertFalse(out.usable)
        self.assertIsNone(out.mc_upper_bound_95)
        self.assertIsNone(out.mc_bound_method)


class RuntimeMetadataTests(unittest.TestCase):
    def test_runtime_recorded(self):
        import platform as std_platform
        t1, t2 = live_pair()
        out = R.evaluate_connection(risk_inputs(t1, t2, seed=7))
        self.assertEqual(out.runtime_implementation,
                         std_platform.python_implementation())
        self.assertEqual(out.runtime_version, std_platform.python_version())
        self.assertEqual(out.rng_algorithm, R.RNG_ALGORITHM)

    def test_runtime_change_changes_hash(self):
        t1, t2 = live_pair()
        base = risk_inputs(t1, t2, seed=7)
        same = risk_inputs(t1, t2, seed=7)
        other = risk_inputs(t1, t2, seed=7, runtime_version="9.9.9-test")
        r1 = R.evaluate_connection(base)
        r2 = R.evaluate_connection(same)
        r3 = R.evaluate_connection(other)
        self.assertEqual(r1.evaluated_input_hash, r2.evaluated_input_hash)
        self.assertEqual(r1.p_miss, r2.p_miss)
        self.assertNotEqual(r1.evaluated_input_hash,
                            r3.evaluated_input_hash)
        self.assertEqual(r3.runtime_version, "9.9.9-test")
        self.assertEqual(r1.p_miss, r3.p_miss)


class ConstructionValidationTests(unittest.TestCase):
    def test_missing_transfer_is_risk_error(self):
        t1, t2 = live_pair()
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(t1, t2, transfer=None, seed=7))

    def test_direct_sampler_validation(self):
        good_q = {"train_role": "TRAIN1", "event": "ARRIVAL", "family": "Q",
                  "method": "M", "mean_minutes": 1.0, "sigma_minutes": 1.0,
                  "q10_minutes": 1.0, "q50_minutes": 2.0, "q90_minutes": 3.0,
                  "provenance": "LIVE", "confidence": "HIGH",
                  "observation_id": "", "profile_id": ""}
        R.TrainDelaySampler(**{**good_q, "family": R.FAMILY_QUANTILE})
        R.TrainDelaySampler(**{**good_q, "family": R.FAMILY_NORMAL,
                               "q10_minutes": None, "q50_minutes": None,
                               "q90_minutes": None})
        bad = [
            {**good_q, "family": "BOGUS"},
            {**good_q, "train_role": ""},
            {**good_q, "family": R.FAMILY_QUANTILE, "q90_minutes": None},
            {**good_q, "family": R.FAMILY_QUANTILE, "q10_minutes": float("nan")},
            {**good_q, "family": R.FAMILY_QUANTILE, "q10_minutes": 5.0},
            {**good_q, "family": R.FAMILY_NORMAL, "mean_minutes": None},
            {**good_q, "family": R.FAMILY_NORMAL, "sigma_minutes": -1.0},
            {**good_q, "family": R.FAMILY_NORMAL, "sigma_minutes": float("inf")},
        ]
        for params in bad:
            with self.assertRaises(R.RiskError, msg=str(params)):
                R.TrainDelaySampler(**params)


class DependenceTests(unittest.TestCase):
    def pairs(self):
        return R.PairedDelaySamples(
            train1_number="12243", train2_number="12639", station_code="KPD",
            date_from=dt.date(2026, 10, 7), date_to=dt.date(2026, 10, 9),
            pairs=((10.0, 15.0), (20.0, 25.0), (5.0, 30.0)),
            provenance="REPLAY", source_description="synthetic-test-pairs")

    def test_paired_mode_draws_only_pairs(self):
        out = R.evaluate_connection(risk_inputs(
            None, None, dependence=R.SAMPLING_PAIRED, paired=self.pairs(),
            seed=7))
        self.assertTrue(out.usable)
        self.assertEqual(out.dependence, R.SAMPLING_PAIRED)
        self.assertEqual(out.train1_summary["family"], R.FAMILY_PAIRED)
        self.assertEqual(out.train1_summary["n_pairs"], 3)
        self.assertEqual(out.train1_summary["pair_hash"],
                         self.pairs().pair_hash)
        self.assertIn("sampling_dependence_paired_empirical", out.reasons)

    def test_paired_needs_pairs(self):
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(
                *live_pair(), dependence=R.SAMPLING_PAIRED, seed=7))

    def test_pairs_need_paired_mode(self):
        with self.assertRaises(R.RiskError):
            R.evaluate_connection(risk_inputs(
                *live_pair(), paired=self.pairs(), seed=7))

    def test_pair_validation(self):
        with self.assertRaises(R.RiskError):
            R.PairedDelaySamples(
                train1_number="12243", train2_number="12639",
                station_code="KPD", date_from=dt.date(2026, 10, 7),
                date_to=dt.date(2026, 10, 9), pairs=(),
                provenance="REPLAY", source_description="x")
        with self.assertRaises(R.RiskError):
            R.PairedDelaySamples(
                train1_number="12243", train2_number="12639",
                station_code="KPD", date_from=dt.date(2026, 10, 7),
                date_to=dt.date(2026, 10, 9),
                pairs=((10.0, float("nan")),),
                provenance="REPLAY", source_description="x")


if __name__ == "__main__":
    unittest.main()
