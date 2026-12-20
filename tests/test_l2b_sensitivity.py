"""L2b horizon model, Train 2 spread and dependence modes (items 5+8)."""
import datetime as dt
import os
import statistics
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import forecast as F
from crossover import risk as R
from crossover import transfer as T
from crossover.enums import DataConfidence, Provenance
from crossover.forecast import DelayEstimate

A1 = dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
D2 = dt.datetime(2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc)
SEED = 20261217

NEAR_CHANGES = [(3, 8.0), (4, 9.0), (5, 10.0), (3, 11.0),
                (4, 12.0), (5, 9.5), (3, 10.5), (4, 8.5)]
FAR_CHANGES = [(12, -15.0), (15, -18.0), (20, -20.0), (11, -22.0),
               (14, -25.0), (18, -16.0), (25, -19.0), (30, -21.0)]


def dist():
    return T.build_transfer_distribution(T.TransferInputs(
        station_code="KPD", familiarity="REGULAR",
        extra_time_required=False))


def est(mean, sigma):
    return DelayEstimate(
        train_role="TRAIN1", event="ARRIVAL", usable=True,
        mean_minutes=mean, sigma_minutes=sigma,
        mean_provenance=Provenance.LIVE, confidence=DataConfidence.HIGH,
        observation_id="o1")


def est2(mean, sigma):
    return DelayEstimate(
        train_role="TRAIN2", event="DEPARTURE", usable=True,
        mean_minutes=mean, sigma_minutes=sigma,
        mean_provenance=Provenance.LIVE, confidence=DataConfidence.HIGH,
        observation_id="o2")


def paired_set():
    # Two regimes with different miss thresholds (T>14 vs T>19 min
    # transfer), so the joint structure genuinely drives the result.
    pairs = tuple([(20.0, -15.0)] * 30 + [(70.0, 40.0)] * 29)
    return R.PairedDelaySamples(
        train1_number="12243", train2_number="12639", station_code="KPD",
        date_from=dt.date(2026, 10, 7), date_to=dt.date(2026, 12, 16),
        pairs=pairs, provenance="REPLAY",
        source_description="synthetic two-regime pairs for tests")


class HorizonModel(unittest.TestCase):
    def test_buckets_fit_and_fallback(self):
        buckets = F.fit_l2b_buckets(NEAR_CHANGES + FAR_CHANGES)
        self.assertEqual(buckets[(3, 5)]["n"], 8)
        self.assertEqual(buckets[(11, None)]["n"], 8)
        thin = F.fit_l2b_buckets(NEAR_CHANGES[:3])
        out = F.train1_l2b(45.0, 1, thin, fallback_profile=None)
        self.assertFalse(out.usable)
        self.assertIn("l2b_bucket_below_support", out.reasons)
        self.assertIn("L2B", out.method)

    def test_horizon_property_end_to_end(self):
        buckets = F.fit_l2b_buckets(NEAR_CHANGES + FAR_CHANGES)
        near = F.train1_l2b(45.0, 3, buckets)
        far = F.train1_l2b(45.0, 20, buckets)
        self.assertTrue(near.usable and far.usable)
        self.assertLess(near.sigma_minutes, far.sigma_minutes)
        args = {"transfer": dist(), "scheduled_arrival_1_utc": A1,
                "scheduled_departure_2_utc": D2, "seed": SEED}
        p_near = R.evaluate_connection(R.RiskInputs(
            train1=near, train2=est2(10.0, 5.0), **args)).p_miss
        p_far = R.evaluate_connection(R.RiskInputs(
            train1=far, train2=est2(10.0, 5.0), **args)).p_miss
        self.assertNotEqual(p_near, p_far)
        self.assertGreater(p_near, p_far)

    def test_precision_blend_weights_shift_with_distance(self):
        close = F.l2b_precision_blend(45.0, 8.0, 14.0, 6.0, 0)
        far = F.l2b_precision_blend(45.0, 8.0, 14.0, 6.0, 30)
        self.assertGreater(close["weight_live"], far["weight_live"])
        with self.assertRaises(F.ForecastError):
            F.l2b_precision_blend(45.0, -1.0, 14.0, 6.0, 3)

    def test_train2_fitted_spread(self):
        self.assertEqual(F.TRAIN2_FITTED_SIGMA_MINUTES_V2, 8.26)
        self.assertIn("69", F.TRAIN2_FITTED_SIGMA_SOURCE)


class DependenceModes(unittest.TestCase):
    def test_modes_differ_and_paired_deterministic(self):
        pairs = paired_set()
        args = {"transfer": dist(), "scheduled_arrival_1_utc": A1,
                "scheduled_departure_2_utc": D2, "seed": SEED}
        first = R.evaluate_connection(R.RiskInputs(
            train1=est(45.0, 8.0), train2=est2(10.0, 5.0), **args,
            dependence=R.SAMPLING_PAIRED, paired=pairs))
        repeat = R.evaluate_connection(R.RiskInputs(
            train1=est(45.0, 8.0), train2=est2(10.0, 5.0), **args,
            dependence=R.SAMPLING_PAIRED, paired=pairs))
        solo = R.evaluate_connection(R.RiskInputs(
            train1=est(45.0, 8.0), train2=est2(10.0, 5.0), **args))
        self.assertTrue(first.usable and solo.usable)
        self.assertEqual(first.p_miss, repeat.p_miss)
        self.assertNotEqual(first.p_miss, solo.p_miss)

    def test_pairing_structure_matters(self):
        import random
        pairs = paired_set()
        rng = random.Random(7)
        shuffled = list(pairs.pairs)
        rng.shuffle(shuffled)
        broken = R.PairedDelaySamples(
            train1_number="12243", train2_number="12639",
            station_code="KPD", date_from=dt.date(2026, 10, 7),
            date_to=dt.date(2026, 12, 16), pairs=tuple(shuffled),
            provenance="REPLAY", source_description="shuffled")
        args = {"transfer": dist(), "scheduled_arrival_1_utc": A1,
                "scheduled_departure_2_utc": D2, "seed": SEED,
                "dependence": R.SAMPLING_PAIRED}
        intact = R.evaluate_connection(R.RiskInputs(
            train1=est(45.0, 8.0), train2=est2(10.0, 5.0), paired=pairs,
            **args))
        shuffled_p = R.evaluate_connection(R.RiskInputs(
            train1=est(45.0, 8.0), train2=est2(10.0, 5.0), paired=broken,
            **args))
        self.assertNotEqual(intact.p_miss, shuffled_p.p_miss)

    def test_sensitivity_table(self):
        table = R.dependence_sensitivity(
            est(45.0, 8.0), est2(10.0, 5.0), dist(), A1, D2,
            paired_set(), seed=SEED)
        self.assertEqual(table["config_version"],
                         "CORRIDOR_RISK_CONFIG_V2")
        self.assertEqual(set(table["by_spread"]), {"3.0", "10.0"})
        for row in table["by_spread"].values():
            self.assertTrue(row["independent"]["usable"])
            self.assertTrue(row["paired"]["usable"])


if __name__ == "__main__":
    unittest.main()
