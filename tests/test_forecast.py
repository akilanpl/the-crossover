"""L0/L1/L2 forecast and L3-gate tests (offline, synthetic evidence)."""
import datetime as dt
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import forecast as F
from crossover import history as H
from crossover import profiles as P
from crossover.enums import DataConfidence, ObservationQuality, Provenance, TrainState

RUN = "RAILRADAR|SYN|12243|2026-12-17"
RUN2 = "RAILRADAR|SYN|12639|2026-12-17"


def obs(**kw):
    base = {
        "observation_id": "obs-1",
        "train_run_id": RUN,
        "source": "RAILRADAR",
        "fetched_at": support.utc(5, 20),
        "status_normalized": TrainState.RUNNING,
        "provenance": Provenance.LIVE,
        "quality": ObservationQuality.ACCEPTED,
        "source_observed_at": support.utc(5, 18),
        "delay_minutes": 9.0,
        "station_code": "KPD",
        "station_sequence": 42,
    }
    base.update(kw)
    return D.TrainObservation(**base)


def profile(delays=(2, 9, 14, 20, 42), event="ARRIVAL"):
    scope = P.ProfileScope(
        train_number="12243", operator_namespace="SYN",
        provider_namespace="RAILRADAR", station_code="KPD", stop_sequence=2,
        event=event, date_from=dt.date(2026, 10, 7),
        date_to=dt.date(2026, 12, 16), dataset_revision="rev")
    samples = [H.DelaySample(train_number="12243", station_code="KPD",
                             stop_sequence=2, event=event,
                             service_date=dt.date(2026, 11, 1),
                             delay_minutes=d, reported=True, run_quality=1.0)
               for d in delays]
    return P.build_profile(scope, samples)


class L0Tests(unittest.TestCase):
    def test_direct_transfer_live_mean(self):
        est = F.train1_l0(obs(), run_key=RUN, transfer_seq=42,
                          transfer_code="KPD", now=support.utc(5, 20))
        self.assertTrue(est.usable)
        self.assertEqual(est.mean_minutes, 9.0)
        self.assertEqual(est.sigma_minutes, F.TRAIN1_BASELINE_SIGMA_MINUTES)
        self.assertEqual(est.mean_provenance, Provenance.LIVE)
        self.assertEqual(est.method, F.TRAIN1_L0_METHOD)

    def test_upstream_carry_forward_estimated(self):
        est = F.train1_l0(obs(station_code="ABC", station_sequence=10),
                          run_key=RUN, transfer_seq=42, transfer_code="KPD",
                          now=support.utc(5, 20))
        self.assertTrue(est.usable)
        self.assertEqual(est.mean_provenance, Provenance.ESTIMATED)

    def test_no_zero_when_delay_missing(self):
        est = F.train1_l0(obs(delay_minutes=None), run_key=RUN,
                          transfer_seq=42, transfer_code="KPD",
                          now=support.utc(5, 20))
        self.assertFalse(est.usable)
        self.assertIn(F.TRAIN1_UNAVAILABLE, est.reasons)

    def test_stale_excluded_no_older_fallback(self):
        est = F.train1_l0(obs(), run_key=RUN, transfer_seq=42,
                          transfer_code="KPD", now=support.utc(6, 0))
        self.assertFalse(est.usable)
        self.assertIn("stale_observation", est.reasons)

    def test_wrong_run_downstream_rejected(self):
        self.assertFalse(F.train1_l0(
            obs(train_run_id="other"), run_key=RUN, transfer_seq=42,
            transfer_code="KPD", now=support.utc(5, 20)).usable)
        self.assertFalse(F.train1_l0(
            obs(station_sequence=43), run_key=RUN, transfer_seq=42,
            transfer_code="KPD", now=support.utc(5, 20)).usable)
        stale_q = D.TrainObservation(
            observation_id="o", train_run_id=RUN, source="R",
            fetched_at=support.utc(5, 20),
            status_normalized=TrainState.RUNNING, provenance=Provenance.LIVE,
            quality=ObservationQuality.REJECTED, delay_minutes=3.0)
        self.assertFalse(F.train1_l0(
            stale_q, run_key=RUN, transfer_seq=42,
            transfer_code="KPD", now=support.utc(5, 20)).usable)

    def test_residual_profile_sigma(self):
        prof = profile()
        est = F.train1_l0(obs(), run_key=RUN, transfer_seq=42,
                          transfer_code="KPD", now=support.utc(5, 20),
                          residual_profile=prof)
        self.assertAlmostEqual(est.sigma_minutes, math.sqrt(prof.variance_minutes))
        self.assertEqual(est.profile_id, prof.profile_id)
        wrong = F.train1_l0(obs(), run_key=RUN, transfer_seq=42,
                            transfer_code="KPD", now=support.utc(5, 20),
                            residual_profile=profile(event="DEPARTURE"))
        self.assertFalse(wrong.usable)


class Train2Tests(unittest.TestCase):
    def test_live_baseline_sigma_grows(self):
        near = F.train2_live_baseline(
            obs(train_run_id=RUN2, delay_minutes=4.0), run_key=RUN2,
            transfer_seq=42, transfer_code="KPD",
            scheduled_departure_utc=support.utc(5, 20), now=support.utc(5, 20))
        far = F.train2_live_baseline(
            obs(train_run_id=RUN2, delay_minutes=4.0), run_key=RUN2,
            transfer_seq=42, transfer_code="KPD",
            scheduled_departure_utc=support.utc(9, 35), now=support.utc(5, 20))
        self.assertTrue(near.usable and far.usable)
        self.assertGreater(far.sigma_minutes, near.sigma_minutes)
        self.assertAlmostEqual(near.sigma_minutes, F.TRAIN2_BASE_SIGMA_MINUTES,
                               places=2)

    def test_stale_live_unavailable_without_prior(self):
        est = F.train2_live_baseline(
            obs(train_run_id=RUN2), run_key=RUN2, transfer_seq=42,
            transfer_code="KPD", scheduled_departure_utc=support.utc(9, 35),
            now=support.utc(6, 0))
        self.assertFalse(est.usable)
        self.assertIn(F.TRAIN2_UNAVAILABLE, est.reasons)

    def test_validated_prior_substitutes_with_cap(self):
        prof = profile(event="DEPARTURE")
        est = F.train2_validated_prior(
            prof, evaluated_at=support.utc(5, 20),
            valid_from=support.utc(0, 0), valid_until=support.utc(12, 0),
            validation_version="val-1")
        self.assertTrue(est.usable)
        self.assertEqual(est.mean_provenance, Provenance.ESTIMATED)
        self.assertEqual(est.confidence, DataConfidence.DEGRADED)
        late = F.train2_validated_prior(
            prof, evaluated_at=support.utc(13, 0),
            valid_from=support.utc(0, 0), valid_until=support.utc(12, 0))
        self.assertFalse(late.usable)


class L1Tests(unittest.TestCase):
    def test_quantile_support_required(self):
        est = F.train1_l1(profile())
        self.assertTrue(est.usable)
        self.assertLessEqual(est.q10_minutes, est.q50_minutes)
        self.assertLessEqual(est.q50_minutes, est.q90_minutes)
        thin = F.train1_l1(profile(delays=(5, 9)))
        self.assertFalse(thin.usable)
        self.assertIn("profile_below_support", thin.reasons)
        self.assertFalse(F.train1_l1(None).usable)
        wrong = F.train1_l1(profile(event="DEPARTURE"))
        self.assertFalse(wrong.usable)

    def test_l1_lineage_attached(self):
        est = F.train1_l1(profile())
        self.assertTrue(est.profile_id.startswith("hqp-"))
        self.assertEqual(est.mean_provenance, Provenance.ESTIMATED)
        self.assertEqual(est.model_version, "L1")


class L2Tests(unittest.TestCase):
    def live(self, age_min=2.0, delay=9.0):
        now = support.utc(5, 20)
        return F.train1_l0(
            obs(source_observed_at=support.utc(5, 20) - dt.timedelta(minutes=age_min)),
            run_key=RUN, transfer_seq=42, transfer_code="KPD", now=now), now

    def test_fresh_live_dominates(self):
        live, _ = self.live(age_min=1.0, delay=9.0)
        prof = profile(delays=(20, 22, 24, 26, 28))
        est = F.l2_freshness_estimate(live, prof, train_role="TRAIN1",
                                      event="ARRIVAL",
                                      unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertTrue(est.usable)
        self.assertLess(abs(est.mean_minutes - 9.0), abs(est.mean_minutes - 24.0))
        self.assertEqual(est.estimator_version, F.L2_METHOD)

    def test_confidence_degrades_with_age(self):
        prof = profile()
        young, now = self.live(age_min=2.0)
        old_live = F.train1_l0(
            obs(source_observed_at=support.utc(5, 0)),
            run_key=RUN, transfer_seq=42, transfer_code="KPD", now=now)
        self.assertTrue(old_live.usable)
        young_est = F.l2_freshness_estimate(young, prof, train_role="TRAIN1",
                                            event="ARRIVAL",
                                            unavailable_reason=F.TRAIN1_UNAVAILABLE)
        old_est = F.l2_freshness_estimate(old_live, prof, train_role="TRAIN1",
                                          event="ARRIVAL",
                                          unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertEqual(young_est.confidence, DataConfidence.HIGH)
        self.assertNotEqual(old_est.confidence, DataConfidence.HIGH)
        self.assertEqual(young_est.observation_id, old_est.observation_id)

    def test_sigma_may_narrow_toward_tighter_prior(self):
        # Corridor-shaped case: live sigma (10.0) wider than prior sigma.
        # Sigma is NOT monotonic in age; confidence is the freshness signal.
        prof = profile(delays=(13, 14, 14, 14, 15))
        young, now = self.live(age_min=2.0)
        old_live = F.train1_l0(
            obs(source_observed_at=support.utc(5, 0)),
            run_key=RUN, transfer_seq=42, transfer_code="KPD", now=now)
        young_est = F.l2_freshness_estimate(young, prof, train_role="TRAIN1",
                                            event="ARRIVAL",
                                            unavailable_reason=F.TRAIN1_UNAVAILABLE)
        old_est = F.l2_freshness_estimate(old_live, prof, train_role="TRAIN1",
                                          event="ARRIVAL",
                                          unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertLess(old_est.sigma_minutes, young_est.sigma_minutes)
        self.assertNotEqual(old_est.confidence, DataConfidence.HIGH)

    def test_freshness_equation_matches_documented_blend(self):
        prof = profile()
        live, _ = self.live(age_min=5.0, delay=9.0)
        est = F.l2_freshness_estimate(live, prof, train_role="TRAIN1",
                                      event="ARRIVAL",
                                      unavailable_reason=F.TRAIN1_UNAVAILABLE)
        weight = math.exp(-5.0 / F.L2_FRESHNESS_TAU_MINUTES)
        prior_sigma = math.sqrt(prof.variance_minutes)
        self.assertAlmostEqual(
            est.mean_minutes, weight * 9.0 + (1.0 - weight) * prof.median_minutes)
        self.assertAlmostEqual(
            est.sigma_minutes,
            math.sqrt((weight * live.sigma_minutes) ** 2
                      + ((1.0 - weight) * prior_sigma) ** 2
                      + (F.L2_UNCERTAINTY_GROWTH_PER_HOUR * 5.0 / 60.0) ** 2))

    def test_stale_never_improves_confidence(self):
        prof = profile()
        live, _ = self.live(age_min=20.0)
        est = F.l2_freshness_estimate(live, prof, train_role="TRAIN1",
                                      event="ARRIVAL",
                                      unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertNotEqual(est.confidence, DataConfidence.HIGH)

    def test_prior_only_and_unavailable(self):
        prof = profile()
        stale_live, _ = self.live(age_min=60.0)
        self.assertFalse(stale_live.usable)
        est = F.l2_freshness_estimate(stale_live, prof, train_role="TRAIN1",
                                      event="ARRIVAL",
                                      unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertTrue(est.usable)
        self.assertEqual(est.mean_provenance, Provenance.ESTIMATED)
        none_est = F.l2_freshness_estimate(None, None, train_role="TRAIN1",
                                           event="ARRIVAL",
                                           unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertFalse(none_est.usable)

    def test_missing_live_with_valid_prior_train1(self):
        prof = profile()
        est = F.l2_freshness_estimate(None, prof, train_role="TRAIN1",
                                      event="ARRIVAL",
                                      unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertTrue(est.usable)
        self.assertEqual(est.mean_minutes, prof.median_minutes)
        self.assertEqual(est.mean_provenance, Provenance.ESTIMATED)
        self.assertEqual(est.confidence, DataConfidence.DEGRADED)
        self.assertEqual(est.profile_id, prof.profile_id)
        self.assertEqual(est.observation_id, "")
        self.assertIsNone(est.age_minutes)
        self.assertIn("prior_only", est.reasons)
        self.assertIn("no_live_estimate", est.reasons)
        self.assertEqual(est.method, F.L2_METHOD)
        self.assertEqual(est.estimator_version, F.L2_METHOD)

    def test_missing_live_with_valid_prior_train2(self):
        prof = profile(delays=(9, 14, 18, 20, 27), event="DEPARTURE")
        est = F.l2_freshness_estimate(None, prof, train_role="TRAIN2",
                                      event="DEPARTURE",
                                      unavailable_reason=F.TRAIN2_UNAVAILABLE)
        self.assertTrue(est.usable)
        self.assertEqual(est.mean_minutes, prof.median_minutes)
        self.assertEqual(est.mean_provenance, Provenance.ESTIMATED)
        self.assertEqual(est.confidence, DataConfidence.DEGRADED)
        self.assertEqual(est.profile_id, prof.profile_id)
        self.assertEqual(est.observation_id, "")
        self.assertIsNone(est.age_minutes)

    def test_mismatched_prior_event_ignored_not_blended(self):
        prof = profile(event="DEPARTURE")
        live, _ = self.live()
        est = F.l2_freshness_estimate(live, prof, train_role="TRAIN1",
                                      event="ARRIVAL",
                                      unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertTrue(est.usable)
        self.assertEqual(est.mean_minutes, live.mean_minutes)
        self.assertIn("live_only_no_prior", est.reasons)
        self.assertIn("prior_event_mismatch", est.reasons)
        none_est = F.l2_freshness_estimate(None, prof, train_role="TRAIN1",
                                           event="ARRIVAL",
                                           unavailable_reason=F.TRAIN1_UNAVAILABLE)
        self.assertFalse(none_est.usable)
        self.assertIn("prior_event_mismatch", none_est.reasons)

    def test_trains_independent(self):
        live, _ = self.live()
        prof = profile()
        first = F.l2_freshness_estimate(live, prof, train_role="TRAIN1",
                                        event="ARRIVAL",
                                        unavailable_reason=F.TRAIN1_UNAVAILABLE)
        second = F.l2_freshness_estimate(live, prof, train_role="TRAIN2",
                                         event="DEPARTURE",
                                         unavailable_reason=F.TRAIN2_UNAVAILABLE)
        self.assertNotEqual(first.train_role, second.train_role)


class QuantileSamplingTests(unittest.TestCase):
    def test_interpolation_and_tails(self):
        self.assertAlmostEqual(F.sample_quantile_interpolation(0.5, 10, 20, 30), 20.0)
        self.assertAlmostEqual(F.sample_quantile_interpolation(0.1, 10, 20, 30), 10.0)
        self.assertAlmostEqual(F.sample_quantile_interpolation(0.9, 10, 20, 30), 30.0)
        # Tails extrapolate linearly per the frozen method: no clipping.
        self.assertAlmostEqual(F.sample_quantile_interpolation(0.0, 10, 20, 30), 7.5)
        self.assertAlmostEqual(F.sample_quantile_interpolation(0.99, 10, 20, 30), 32.25)

    def test_invalid_rejected_never_repaired(self):
        with self.assertRaises(F.ForecastError):
            F.sample_quantile_interpolation(0.5, 30, 20, 10)
        with self.assertRaises(F.ForecastError):
            F.sample_quantile_interpolation(1.0, 10, 20, 30)
        with self.assertRaises(F.ForecastError):
            F.sample_quantile_interpolation(0.5, 10, float("nan"), 30)


class L3GateTests(unittest.TestCase):
    def test_small_samples_gated(self):
        for n in (59, 69, 129, 499):
            decision = F.l3_gate_status(n)
            self.assertFalse(decision.enabled)
            self.assertIn("insufficient", decision.reason)

    def test_gate_needs_held_out_advantage(self):
        decision = F.l3_gate_status(600, held_out_beats_baseline=False)
        self.assertFalse(decision.enabled)
        passing = F.l3_gate_status(600, held_out_beats_baseline=True)
        self.assertTrue(passing.enabled)


if __name__ == "__main__":
    unittest.main()
