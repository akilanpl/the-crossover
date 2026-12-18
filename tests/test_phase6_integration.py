"""Phase 6 end-to-end integration: real risk engine through passenger response.

Every scenario drives the accepted components together with the real
Phase 4 Monte Carlo engine (fixed seed 20261217) through the Phase 5
use case: Journey -> Evidence -> Risk -> Policy -> Hard Facts ->
Events -> Groups -> Response -> Alternatives. No mocks below the
use-case boundary except deterministic fixtures.
"""
import datetime as dt
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import notify as N
from crossover import policy as P
from crossover import risk as R
from crossover import transfer as T
from crossover import usecase as U
from crossover.domain import Journey
from crossover.enums import DataConfidence, Provenance
from crossover.forecast import DelayEstimate
from crossover import hardfacts as H
from crossover.identity import PolicyError
from crossover.domain import Journey

import phase5_support as S

T0 = S.T0
SEED = 20261217
PRIOR_CONFIG = P.PolicyConfig(
    allowed_train1_prior_methods=("L1_HISTORICAL_EMPIRICAL_V1",))


def destimate(role, event, mean, sigma, obs, usable=True,
              prov=Provenance.LIVE, conf=DataConfidence.HIGH):
    return DelayEstimate(
        train_role=role, event=event, usable=usable,
        mean_minutes=mean, sigma_minutes=sigma,
        q10_minutes=mean - sigma, q50_minutes=mean,
        q90_minutes=mean + sigma, method="L0-FORECAST",
        model_version="v1", mean_provenance=prov, confidence=conf,
        observation_id=obs)


def rdist(familiarity="REGULAR", extra=False):
    return T.build_transfer_distribution(T.TransferInputs(
        station_code="KPD", familiarity=familiarity,
        extra_time_required=extra))


def p90_of(dist):
    return math.exp(dist.mu_log + 1.2815515655446004 * dist.sigma_log)


def chain_eval(journey, state, box, d1, s1, at, obs,
               d2=12.0, s2=5.0, seed=SEED, dist=None, replay=False,
               facts=None, cands=None, dest="", sched=True,
               stale_min=None, kind1="LIVE_OBSERVATION", cfg=None):
    """One full-stack evaluation with the real Monte Carlo engine."""
    dist = dist or rdist()
    e1 = destimate("TRAIN1", "ARRIVAL", d1, s1, "d1-" + obs)
    e2 = destimate("TRAIN2", "DEPARTURE", d2, s2, "d2-" + obs)
    rk = R.evaluate_connection(R.RiskInputs(
        train1=e1, train2=e2, transfer=dist,
        scheduled_arrival_1_utc=S.A1, scheduled_departure_2_utc=S.D2,
        seed=seed))
    src = at - dt.timedelta(minutes=(stale_min if stale_min else 2.0))
    t1 = U.EvidenceBundle(
        estimate=e1, evidence_kind=kind1, quality="ACCEPTED",
        scope_ok=True, source_observed_at=src, fetched_at=at)
    t2 = U.EvidenceBundle(
        estimate=e2, evidence_kind="LIVE_OBSERVATION", quality="ACCEPTED",
        scope_ok=True, source_observed_at=src, fetched_at=at)
    out = U.evaluate_journey(
        journey, state, train1=t1, train2=t2, risk=rk, transfer=dist,
        transfer_median_seconds=None, transfer_p90_seconds=p90_of(dist),
        schedule_snapshot_id="snap-1", model_version="L1",
        facts=facts or [], config=cfg, outbox=box, alternatives=cands,
        destination_station_code=dest, replay_mode=replay,
        evaluated_at=at)
    return out, rk


def corridor(cands=None, dest=""):
    return S.journey(), S.state(), N.InMemoryOutbox()


class ScenarioChain(unittest.TestCase):
    """Frozen cases 1-9 through the real engine."""

    def test_case1_both_on_time(self):
        jrn, st, box = corridor()
        for i in range(2):
            at = T0 + dt.timedelta(minutes=5 * i)
            res, rk = chain_eval(jrn, st, box, 9.0, 8.0, at, "c1-%d" % i)
            jrn = res.journey
        self.assertEqual(rk.p_miss, 0.0)
        self.assertEqual(res.decision.presented_tier, "FINE")
        self.assertEqual(res.decision.calibration_status, "NOT_CALIBRATED")
        self.assertEqual(len(box.events), 0)
        self.assertIsNotNone(res.decision.message_context["policy_config_hash"])

    def test_case2_train1_delay_confirms_watch(self):
        jrn, st, box = corridor()
        at = T0
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, at, "c2a")
        jrn = res.journey
        self.assertEqual(res.decision.presented_tier, "FINE")
        res, rk = chain_eval(jrn, st, box, 55.0, 10.0,
                             at + dt.timedelta(minutes=5), "c2b")
        jrn = res.journey
        self.assertTrue(0.30 <= rk.p_miss < 0.60)
        self.assertEqual(res.decision.presented_tier, "FINE")
        res, rk = chain_eval(jrn, st, box, 55.0, 10.0,
                             at + dt.timedelta(minutes=10), "c2c")
        self.assertEqual(res.decision.transition, "FINE_to_WATCH")
        self.assertEqual(len(res.events), 1)
        self.assertEqual(res.group is not None, True)
        self.assertEqual(len(res.messages), 1)
        self.assertEqual(res.messages[0]["fields"]["template"], "WATCH")

    def test_case3_train2_delay_preserves_connection(self):
        jrn, st, box = corridor()
        at = T0
        res, _ = chain_eval(jrn, st, box, 60.0, 10.0, at, "c3a")
        jrn = res.journey
        res, rk = chain_eval(
            jrn, st, box, 60.0, 10.0, at + dt.timedelta(minutes=5), "c3b",
            d2=90.0, s2=8.0)
        self.assertLess(rk.p_miss, 0.30)
        self.assertEqual(res.decision.presented_tier, "FINE")

    def test_case4_recovery_clears(self):
        jrn, st, box = corridor()
        at = T0
        for i, (d, o) in enumerate([(55.0, "c4a"), (55.0, "c4b")]):
            res, _ = chain_eval(jrn, st, box, d, 10.0,
                                at + dt.timedelta(minutes=5 * i), o)
            jrn = res.journey
        self.assertEqual(jrn.risk_tier, "WATCH")
        for i, o in enumerate(["c4c", "c4d"]):
            res, _ = chain_eval(jrn, st, box, 9.0, 8.0,
                                at + dt.timedelta(minutes=10 + 5 * i), o)
            jrn = res.journey
        self.assertEqual(res.decision.transition, "WATCH_to_CLEARED")
        self.assertEqual(jrn.risk_tier, "CLEARED")

    def test_case5_train2_delay_reduces_risk(self):
        jrn, st, box = corridor()
        at = T0
        for i, o in enumerate(["c5a", "c5b"]):
            res, rk = chain_eval(jrn, st, box, 70.0, 12.0,
                                 at + dt.timedelta(minutes=5 * i), o)
            jrn = res.journey
        self.assertGreaterEqual(rk.p_miss, 0.60)
        self.assertEqual(jrn.risk_tier, "ACT_NOW")
        for i, o in enumerate(["c5c", "c5d", "c5e"]):
            res, rk = chain_eval(
                jrn, st, box, 70.0, 12.0,
                at + dt.timedelta(minutes=10 + 5 * i), o, d2=120.0, s2=8.0)
            jrn = res.journey
            if i == 0:
                # The 12 -> 120 minute Train 2 jump trips the
                # implausibility quarantine first; corroboration on the
                # repeat admits it without inventing a transition.
                self.assertFalse(res.decision.usable)
                self.assertIn("d2_implausible_quarantined",
                              res.decision.unusable_reasons)
        self.assertLess(rk.p_miss, 0.15)
        self.assertEqual(res.decision.transition, "ACT_NOW_to_CLEARED")
        self.assertEqual(jrn.risk_tier, "CLEARED")

    def test_case6_train1_cancel_immediate(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        res, rk = chain_eval(jrn, st, box, 9.0, 8.0, T0, "c6a", cands=None)
        jrn = res.journey
        fact = cancel_fact(key="NTES-12243-cancel")
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0,
                            T0 + dt.timedelta(minutes=5), "c6b",
                            facts=[fact])
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        self.assertEqual(len(res.decision.hard_facts_applied), 1)
        self.assertEqual([e.event_kind for e in res.events],
                         ["RISK_TRANSITION"])
        self.assertTrue(st.hard_fact_lock)
        hard = [m for m in res.messages
                if m["fields"]["template"] == "HARD_FACT"]
        self.assertEqual(len(hard), 1)
        self.assertIn("NTES", hard[0]["fields"]["hard_fact_source"])

    def test_case7_train2_diversion_immediate(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, T0, "c7a")
        jrn = res.journey
        fact = cancel_fact(role="TRAIN2", event="DIVERTED",
                           key="NTES-12639-div",
                           route_serves_transfer=False)
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0,
                            T0 + dt.timedelta(minutes=5), "c7b",
                            facts=[fact])
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        self.assertEqual(len(res.events), 1)

    def test_case8_platform_change_is_probability_path(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        res, _ = chain_eval(jrn, st, box, 55.0, 10.0, T0, "c8a")
        jrn = res.journey
        res, _ = chain_eval(
            jrn, st, box, 55.0, 10.0, T0 + dt.timedelta(minutes=5), "c8b",
            facts=[cancel_fact(event="TRANSFER_PLATFORM_CHANGED",
                               key="NTES-plat")])
        self.assertEqual(res.decision.hard_facts_applied, ())
        self.assertEqual(res.journey.risk_tier, "WATCH")

    def test_case9_departed_missed_with_alternatives(self):
        from test_usecase import cancel_fact
        from crossover import alternatives as A
        cands = [A.ServiceCandidate(
            train_number="06577", train_run_id="R-06577",
            departure_station_code="KPD", destination_station_code="SBC",
            scheduled_departure_utc=dt.datetime(
                2026, 12, 17, 4, 50, tzinfo=dt.timezone.utc),
            scheduled_arrival_utc=None)]
        jrn, st, box = corridor(cands, "SBC")
        fact = cancel_fact(
            role="TRAIN2", event="DEPARTED_TRANSFER_STATION",
            key="STN-KPD-dep-12639",
            actual_departure_at_utc=dt.datetime(
                2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc))
        res, _ = chain_eval(jrn, st, box, 60.0, 10.0, T0, "c9a",
                            facts=[fact], cands=cands, dest="SBC")
        self.assertEqual(res.journey.lifecycle_status.value, "MISSED")
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        kinds = sorted(e.event_kind for e in res.events)
        self.assertEqual(kinds, ["LIFECYCLE_TRANSITION", "RISK_TRANSITION"])
        self.assertEqual(len(res.messages), 1)
        self.assertTrue(res.alternatives.usable)
        self.assertEqual(res.alternatives.primary.train_number, "06577")


class ScenarioChainB(unittest.TestCase):
    """Frozen cases 10-16 through the real engine."""

    def test_case10_stale_thin_buffer_not_sure(self):
        tight = S.journey(train1_scheduled_arrival=S.A1,
                          train2_scheduled_departure=(
                              S.A1 + dt.timedelta(minutes=8)))
        jrn, st, box = tight, S.state(), N.InMemoryOutbox()
        at = T0 + dt.timedelta(minutes=60)
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, at, "c10",
                            stale_min=40.0)
        self.assertFalse(res.decision.usable)
        self.assertEqual(res.decision.presented_tier, "NOT_SURE")
        self.assertEqual(res.decision.confidence, "STALE")
        self.assertEqual(res.journey.risk_tier, "FINE")

    def test_case11_stale_loose_buffer_quiet(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        at = T0 + dt.timedelta(minutes=60)
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, at, "c11",
                            stale_min=40.0)
        self.assertFalse(res.decision.usable)
        self.assertEqual(res.decision.presented_tier, "FINE")
        self.assertFalse(any(e.event_kind == "RISK_TRANSITION"
                             for e in res.events))

    def test_case12_train2_stale_with_validated_prior(self):
        dist = rdist()
        e2prior = destimate("TRAIN2", "DEPARTURE", 12.0, 5.0, "c12p")
        rk = R.evaluate_connection(R.RiskInputs(
            train1=destimate("TRAIN1", "ARRIVAL", 9.0, 8.0, "c12k"),
            train2=e2prior, transfer=dist,
            scheduled_arrival_1_utc=S.A1,
            scheduled_departure_2_utc=S.D2, seed=SEED))
        jrn, st, box = corridor()
        src = T0 - dt.timedelta(minutes=40.0)
        t2 = U.EvidenceBundle(
            estimate=e2prior, evidence_kind="VALIDATED_PRIOR",
            quality="ACCEPTED", scope_ok=True,
            source_observed_at=src, fetched_at=T0,
            prior_method="L2-VALIDATED", prior_validation_version="val-2",
            prior_valid_from=T0 - dt.timedelta(days=30),
            prior_valid_until=T0 + dt.timedelta(days=1))
        out = U.evaluate_journey(
            jrn, st,
            train1=U.EvidenceBundle(
                estimate=destimate("TRAIN1", "ARRIVAL", 9.0, 8.0, "c12k"),
                evidence_kind="LIVE_OBSERVATION", quality="ACCEPTED",
                scope_ok=True, source_observed_at=T0, fetched_at=T0),
            train2=t2, risk=rk, transfer=dist,
            transfer_median_seconds=None,
            transfer_p90_seconds=p90_of(dist),
            schedule_snapshot_id="snap-1", model_version="L1",
            outbox=box, evaluated_at=T0)
        self.assertTrue(out.decision.usable)
        self.assertEqual(out.decision.confidence, "DEGRADED")

    def test_case13_spike_quarantined_then_corroborated(self):
        jrn, st, box = corridor()
        at = T0
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, at, "c13a")
        jrn = res.journey
        res, _ = chain_eval(jrn, st, box, 130.0, 10.0,
                            at + dt.timedelta(minutes=5), "c13b")
        self.assertFalse(res.decision.usable)
        self.assertIn("d1_implausible_quarantined",
                      res.decision.unusable_reasons)
        res, _ = chain_eval(jrn, st, box, 125.0, 10.0,
                            at + dt.timedelta(minutes=10), "c13c")
        self.assertTrue(res.decision.usable)

    def test_case14_estimated_pre_start(self):
        jrn, st, box = corridor()
        est = destimate("TRAIN1", "ARRIVAL", 14.0, 6.0, "c14e",
                        prov=Provenance.SIMULATED,
                        conf=DataConfidence.DEGRADED)
        rk = R.evaluate_connection(R.RiskInputs(
            train1=est, train2=destimate("TRAIN2", "DEPARTURE", 12.0, 5.0,
                                         "c14k"),
            transfer=rdist(), scheduled_arrival_1_utc=S.A1,
            scheduled_departure_2_utc=S.D2, seed=SEED))
        t1 = U.EvidenceBundle(
            estimate=est, evidence_kind="VALIDATED_PRIOR",
            quality="ACCEPTED", scope_ok=True,
            source_observed_at=T0, fetched_at=T0,
            prior_method="L1_HISTORICAL_EMPIRICAL_V1",
            prior_validation_version="val-1",
            prior_valid_from=T0 - dt.timedelta(days=30),
            prior_valid_until=T0 + dt.timedelta(days=1))
        t2 = U.EvidenceBundle(
            estimate=destimate("TRAIN2", "DEPARTURE", 12.0, 5.0, "c14k"),
            evidence_kind="LIVE_OBSERVATION", quality="ACCEPTED",
            scope_ok=True, source_observed_at=T0, fetched_at=T0)
        out = U.evaluate_journey(
            jrn, st, train1=t1, train2=t2, risk=rk, transfer=rdist(),
            transfer_median_seconds=None,
            transfer_p90_seconds=p90_of(rdist()),
            schedule_snapshot_id="snap-1", model_version="L1",
            outbox=box, replay_mode=True, evaluated_at=T0,
            config=PRIOR_CONFIG)
        self.assertTrue(out.decision.usable)
        self.assertEqual(out.decision.confidence, "DEGRADED")

    def test_case15_replay_claim_ack(self):
        from crossover.notify import VersionConflict
        jrn, st, box = corridor()
        at = T0
        res, _ = chain_eval(jrn, st, box, 55.0, 10.0, at, "c15a")
        jrn = res.journey
        res, _ = chain_eval(jrn, st, box, 55.0, 10.0,
                            at + dt.timedelta(minutes=5), "c15b")
        self.assertEqual(res.decision.transition, "FINE_to_WATCH")
        self.assertEqual(len(box.events), 1)
        group = res.group
        replay, _ = chain_eval(
            jrn, st, box, 55.0, 10.0, at + dt.timedelta(minutes=5), "c15b")
        self.assertTrue(replay.decision.duplicate)
        self.assertEqual(len(box.events), 1)
        claimed = box.claim_group(group.group_id, owner="worker-1")
        self.assertEqual(len(claimed.member_event_ids), 1)
        with self.assertRaises(VersionConflict):
            box.claim_group(group.group_id, owner="worker-2")
        self.assertEqual(box.ack_group(group.group_id,
                                       owner="worker-1").status,
                         "PUBLISH_ACCEPTED")

    def test_case16_outcome_join_keys(self):
        jrn, st, box = corridor()
        res, rk = chain_eval(jrn, st, box, 9.0, 8.0, T0, "c16")
        self.assertTrue(res.decision.evaluation_id)
        self.assertEqual(res.evaluated_input_hash,
                         rk.evaluated_input_hash)
        self.assertFalse(hasattr(res.decision, "outcome"))


class FailureRecoveryMatrix(unittest.TestCase):
    """Cross-boundary failure, recovery and idempotency."""

    def test_missing_train1_distribution(self):
        jrn, st, box = corridor()
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, T0, "f1")
        self.assertTrue(res.decision.usable)
        bad = U.EvidenceBundle(estimate=None, quality="MISSING_FIELDS",
                               source_observed_at=T0, fetched_at=T0)
        out = U.evaluate_journey(
            res.journey, st, train1=bad,
            train2=U.EvidenceBundle(
                estimate=destimate("TRAIN2", "DEPARTURE", 12.0, 5.0, "f1k"),
                evidence_kind="LIVE_OBSERVATION", quality="ACCEPTED",
                scope_ok=True, source_observed_at=T0, fetched_at=T0),
            risk=S.fake_risk(0.5), transfer=rdist(),
            transfer_median_seconds=None,
            transfer_p90_seconds=p90_of(rdist()),
            schedule_snapshot_id="snap-1", model_version="L1",
            outbox=box, evaluated_at=T0)
        self.assertFalse(out.decision.usable)
        self.assertIsNone(out.decision.p_miss_used)
        self.assertIn("TRAIN1_ARRIVAL_DELAY_UNAVAILABLE",
                      out.decision.unusable_reasons)

    def test_contradictory_facts_first_wins_audit_rest(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, T0, "f2a")
        jrn = res.journey
        f1 = cancel_fact(key="NTES-dup-1")
        f2 = cancel_fact(role="TRAIN2", event="CANCELLED", key="NTES-dup-2")
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0,
                            T0 + dt.timedelta(minutes=5), "f2b",
                            facts=[f1, f2])
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        self.assertEqual(len(res.decision.hard_facts_applied), 1)
        self.assertEqual(len(res.decision.hard_fact_evidence_events), 1)
        self.assertEqual(len(res.messages), 1)

    def test_wrong_run_fact_rejected_end_to_end(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        res, _ = chain_eval(
            jrn, st, box, 9.0, 8.0, T0, "f3",
            facts=[cancel_fact(key="NTES-wrong", run="OTHER-RUN")])
        self.assertEqual(res.decision.hard_facts_applied, ())
        self.assertEqual(res.journey.risk_tier, "FINE")

    def test_unevaluable_predicate_downgrades_without_missed(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        res, _ = chain_eval(
            jrn, st, box, 9.0, 8.0, T0, "f4",
            facts=[cancel_fact(
                role="TRAIN2", event="DEPARTED_TRANSFER_STATION",
                key="STN-KPD-dep-late",
                actual_departure_at_utc=dt.datetime(
                    2026, 12, 17, 4, 28, tzinfo=dt.timezone.utc))])
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        self.assertNotEqual(res.journey.lifecycle_status.value, "MISSED")

    def test_repeated_fact_is_idempotent(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        # Probability-driven ACT_NOW first (no lock): the journey can
        # still be evaluated around the fact.
        for i, o in enumerate(["p5a", "p5b"]):
            res, _ = chain_eval(
                jrn, st, box, 70.0, 12.0,
                T0 + dt.timedelta(minutes=5 * i), o)
            jrn = res.journey
        self.assertEqual(jrn.risk_tier, "ACT_NOW")
        fact = cancel_fact(key="NTES-rep")
        res, _ = chain_eval(jrn, st, box, 70.0, 12.0,
                            T0 + dt.timedelta(minutes=10), "p5c",
                            facts=[fact])
        # First sighting while already ACT_NOW: exactly one audit event.
        self.assertEqual(
            [e.event_kind for e in res.events], ["HARD_FACT_EVIDENCE"])
        n = len(box.events)
        res2, _ = chain_eval(res.journey, st, box, 70.0, 12.0,
                             T0 + dt.timedelta(minutes=15), "p5d",
                             facts=[fact])
        # Repeat: no new event, no applied fact, same outbox size.
        self.assertEqual(len(box.events), n)
        self.assertEqual(res2.decision.hard_facts_applied, ())
        self.assertEqual(res2.decision.hard_fact_evidence_events, ())

    def test_alternatives_unavailable_without_feasibility(self):
        from test_usecase import cancel_fact
        from crossover import alternatives as A
        cands = [A.ServiceCandidate(
            train_number="06577", train_run_id="R-06577",
            departure_station_code="AJJ", destination_station_code="SBC",
            scheduled_departure_utc=dt.datetime(
                2026, 12, 17, 4, 50, tzinfo=dt.timezone.utc),
            scheduled_arrival_utc=None)]
        jrn, st, box = corridor(cands, "SBC")
        res, _ = chain_eval(
            jrn, st, box, 9.0, 8.0, T0, "f6",
            facts=[cancel_fact(role="TRAIN2", event="CANCELLED",
                               key="NTES-12639-x")],
            cands=cands, dest="SBC")
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        self.assertIsNotNone(res.alternatives)
        self.assertFalse(res.alternatives.usable)

    def test_invalid_journey_rejected_loudly(self):
        with self.assertRaises((ValueError, PolicyError)):
            Journey(journey_id="", train1_run_key="R1", train2_run_key="R2",
                    transfer_station_code="KPD")

    def test_unknown_ready_time_no_feasible_alternative(self):
        from test_usecase import cancel_fact
        from crossover import alternatives as A
        meanless = DelayEstimate(
            train_role="TRAIN1", event="ARRIVAL", usable=True,
            sigma_minutes=8.0, mean_provenance=Provenance.LIVE,
            confidence=DataConfidence.DEGRADED, observation_id="x1")
        cands = [A.ServiceCandidate(
            train_number="06577", train_run_id="R-06577",
            departure_station_code="KPD", destination_station_code="SBC",
            scheduled_departure_utc=dt.datetime(
                2026, 12, 17, 6, 0, tzinfo=dt.timezone.utc),
            scheduled_arrival_utc=None)]
        jrn, st, box = corridor(cands, "SBC")
        t1 = U.EvidenceBundle(
            estimate=meanless, evidence_kind="LIVE_OBSERVATION",
            quality="ACCEPTED", scope_ok=True, source_observed_at=T0,
            fetched_at=T0)
        res = U.evaluate_journey(
            jrn, st, train1=t1,
            train2=U.EvidenceBundle(
                estimate=destimate("TRAIN2", "DEPARTURE", 12.0, 5.0, "f7k"),
                evidence_kind="LIVE_OBSERVATION", quality="ACCEPTED",
                scope_ok=True, source_observed_at=T0, fetched_at=T0),
            risk=S.fake_risk(0.02), transfer=rdist(),
            transfer_median_seconds=330.0, transfer_p90_seconds=429.0,
            schedule_snapshot_id="snap-1", model_version="L1",
            facts=[cancel_fact(role="TRAIN2", event="CANCELLED",
                               key="NTES-12639-y")],
            outbox=box, alternatives=cands, destination_station_code="SBC",
            evaluated_at=T0)
        self.assertFalse(res.alternatives.usable)
        self.assertIsNone(res.alternatives.primary)

    def test_m3_lock_visible_in_response(self):
        from test_usecase import cancel_fact
        jrn, st, box = corridor()
        res, _ = chain_eval(
            jrn, st, box, 9.0, 8.0, T0, "f8",
            facts=[cancel_fact(key="NTES-lock")])
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        hard = [m for m in res.messages
                if m["fields"]["template"] == "HARD_FACT"]
        self.assertEqual(len(hard), 1)
        self.assertTrue(hard[0]["fields"]["hard_fact_source"])
        # Probability-only evidence cannot reverse it.
        res2, _ = chain_eval(res.journey, st, box, 2.0, 2.0,
                             T0 + dt.timedelta(minutes=5), "f8b")
        self.assertEqual(res2.journey.risk_tier, "ACT_NOW")


def corridor_snapshots(kpd_halt=True):
    from crossover.domain import ScheduleSnapshot, StationScheduleEntry
    mk = lambda code, seq, halt=True: StationScheduleEntry(
        station_code=code, sequence=seq, is_halt=halt,
        scheduled_arrival_utc=None, scheduled_departure_utc=None)
    t1 = ScheduleSnapshot(
        schedule_snapshot_id="snap-t1", source_namespace="TEST",
        captured_at=T0, service_date=S.DAY, station_timezone="Asia/Kolkata",
        train_number="12243", operator_namespace="TEST",
        entries=(mk("MAS", 1), mk("KPD", 2)))
    t2 = ScheduleSnapshot(
        schedule_snapshot_id="snap-t2", source_namespace="TEST",
        captured_at=T0, service_date=S.DAY, station_timezone="Asia/Kolkata",
        train_number="12639", operator_namespace="TEST",
        entries=(mk("KPD", 1, kpd_halt), mk("SBC", 2)))
    return t1, t2


class RegistrationIntegration(unittest.TestCase):
    """PENDING_VALIDATION -> ACTIVE | INVALID via the timetable engine."""

    def test_valid_corridor_registers_active(self):
        from crossover import registration as G
        t1, t2 = corridor_snapshots()
        out = G.register_journey(
            S.journey(), train1_snapshot=t1, train2_snapshot=t2,
            transfer_station_code="KPD", boarding_cutoff_seconds=180)
        self.assertTrue(out.registered)
        self.assertEqual(out.journey.lifecycle_status.value, "ACTIVE")
        self.assertEqual(out.reason, "ok")

    def test_non_halting_transfer_is_invalid(self):
        from crossover import registration as G
        t1, t2 = corridor_snapshots(kpd_halt=False)
        out = G.register_journey(
            S.journey(), train1_snapshot=t1, train2_snapshot=t2,
            transfer_station_code="KPD", boarding_cutoff_seconds=180)
        self.assertFalse(out.registered)
        self.assertEqual(out.journey.lifecycle_status.value, "INVALID")
        self.assertIn("not_a_halt", out.reason)

    def test_impossible_schedule_is_invalid(self):
        from crossover import registration as G
        t1, t2 = corridor_snapshots()
        bad = S.journey(train1_scheduled_arrival=S.D2,
                        train2_scheduled_departure=S.A1)
        out = G.register_journey(
            bad, train1_snapshot=t1, train2_snapshot=t2,
            transfer_station_code="KPD", boarding_cutoff_seconds=180)
        self.assertFalse(out.registered)
        self.assertEqual(out.reason, "schedule_arrival_not_before_departure")

    def test_non_pending_passes_through(self):
        from crossover import registration as G
        import dataclasses
        from crossover.enums import LifecycleStatus
        t1, t2 = corridor_snapshots()
        missed = dataclasses.replace(
            S.journey(), lifecycle_status=LifecycleStatus.MISSED)
        out = G.register_journey(
            missed, train1_snapshot=t1, train2_snapshot=t2,
            transfer_station_code="KPD", boarding_cutoff_seconds=180)
        self.assertFalse(out.registered)
        self.assertEqual(out.journey.lifecycle_status.value, "MISSED")

    def test_registered_journey_flows_end_to_end(self):
        from crossover import registration as G
        t1, t2 = corridor_snapshots()
        out = G.register_journey(
            S.journey(), train1_snapshot=t1, train2_snapshot=t2,
            transfer_station_code="KPD", boarding_cutoff_seconds=180)
        jrn, st, box = out.journey, S.state(), N.InMemoryOutbox()
        res, _ = chain_eval(jrn, st, box, 9.0, 8.0, T0, "reg")
        self.assertEqual(res.decision.presented_tier, "FINE")
        self.assertEqual(res.journey.lifecycle_status.value, "ACTIVE")


class OutcomeIntegration(unittest.TestCase):
    """Case 16: prediction snapshots join a supplied outcome (LOGGED)."""

    def test_missed_journey_outcome_logged_with_hashes(self):
        from test_usecase import cancel_fact
        from crossover import outcomes as O
        from crossover.enums import Provenance
        jrn, st, box = corridor()
        fact = cancel_fact(
            role="TRAIN2", event="DEPARTED_TRANSFER_STATION",
            key="STN-KPD-dep-12639",
            actual_departure_at_utc=dt.datetime(
                2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc))
        res, _ = chain_eval(jrn, st, box, 60.0, 10.0, T0, "o16",
                            facts=[fact])
        self.assertEqual(res.journey.lifecycle_status.value, "MISSED")
        out = O.record_outcome(
            journey_id=res.journey.journey_id,
            outcome=O.ConnectionOutcome.CONNECTION_MISSED,
            actual_train1_arrival_utc=dt.datetime(
                2026, 12, 17, 4, 13, tzinfo=dt.timezone.utc),
            actual_train2_departure_utc=dt.datetime(
                2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc),
            evidence_source="MANUAL_STATION_ANNOUNCEMENT",
            provenance=Provenance.REPLAY,
            prediction_hashes=(res.evaluated_input_hash,))
        self.assertEqual(out.prediction_hashes, (res.evaluated_input_hash,))
        self.assertTrue(out.outcome_id)


if __name__ == "__main__":
    unittest.main()
