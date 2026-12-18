"""End-to-end Phase 5 scenario replay: all 16 frozen cases via the use case."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import phase5_support as S
from crossover import alternatives as alt_mod
from crossover import hardfacts as H
from crossover import notify as N
from crossover import policy as P
from crossover import usecase as U
from crossover.domain import Journey
from crossover.enums import DataConfidence, Provenance
from crossover.forecast import DelayEstimate

T0 = S.T0


def live_est(mean=9.0, sigma=10.0, obs="o1", prov=Provenance.LIVE,
             conf=DataConfidence.HIGH, method="TRAIN1_L0_V1",
             role="TRAIN1", event="ARRIVAL"):
    return DelayEstimate(
        train_role=role, event=event, usable=True,
        mean_minutes=mean, sigma_minutes=sigma,
        q10_minutes=mean - 4.0, q50_minutes=mean,
        q90_minutes=mean + 8.0, method=method, model_version="M",
        mean_provenance=prov, confidence=conf, observation_id=obs)


def bundle(estimate, at, age_min=2.0, kind="LIVE_OBSERVATION",
           quality="ACCEPTED", scope_ok=True, quarantined=False,
           stale_median=None, prior_method="", prior_window=None,
           prior_version="", role=None, event=None):
    source = at - dt.timedelta(minutes=age_min)
    return U.EvidenceBundle(
        estimate=estimate, evidence_kind=kind, quality=quality,
        scope_ok=scope_ok, source_observed_at=source, fetched_at=at,
        quarantined=quarantined, stale_median_minutes=stale_median,
        prior_method=prior_method, prior_validation_version=prior_version,
        prior_valid_from=(prior_window[0] if prior_window else None),
        prior_valid_until=(prior_window[1] if prior_window else None))


PRIOR_CONFIG = P.PolicyConfig(
    allowed_train1_prior_methods=("L1_HISTORICAL_EMPIRICAL_V1",))


def flow(jrn, st, outbox, t1b, t2b, risk, at, facts=None, dest="SBC",
         cands=None, journey_model="L1", replay=False, transfer_med=330.0,
         transfer_obj=None, sched=True, cfg=None):
    if sched and (jrn.train1_scheduled_arrival is None
                  or jrn.train2_scheduled_departure is None):
        raise AssertionError("scenario journey needs a schedule")
    return U.evaluate_journey(
        jrn, st, train1=t1b, train2=t2b, risk=risk, transfer=transfer_obj,
        transfer_median_seconds=transfer_med,
        transfer_p90_seconds=(transfer_med * 1.3 if transfer_med else None),
        schedule_snapshot_id="snap-1", model_version=journey_model,
        facts=facts or [], config=cfg, outbox=outbox, alternatives=cands,
        destination_station_code=dest, replay_mode=replay, evaluated_at=at)


def tight_journey(**kw):
    """5-minute usable buffer: 8:00 arrival, 8:08 departure, 180s cutoff."""
    params = {"journey_id": "J9",
              "train1_scheduled_arrival": dt.datetime(
                  2026, 12, 17, 8, 0, tzinfo=dt.timezone.utc),
              "train2_scheduled_departure": dt.datetime(
                  2026, 12, 17, 8, 8, tzinfo=dt.timezone.utc)}
    params.update(kw)
    return S.journey(**params)


def cancel_fact(role="TRAIN1", event="CANCELLED", source="MANUAL_NTES",
                key="NTES-x", run=None, **kw):
    params = {"train_role": role, "operational_event_type": event,
              "train_run_id": (run if run is not None
                               else ("R2" if role == "TRAIN2" else "R1")),
              "journey_id": "J1",
              "transfer_station_code": "KPD", "source_namespace": source,
              "source_fact_key": key, "source_observed_at_utc": T0,
              "event_station_code": "KPD", "corroborated": True,
              "verification_provenance": "ops-double-check"}
    params.update(kw)
    return H.HardFactEvidence(**params)


class CorridorCases(unittest.TestCase):
    """Cases 1–5: estimated-risk behaviour on the corridor journey."""

    def test_case1_on_time_quiet(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(), T0), bundle(live_est(12.0, 5.0, "o2"), T0),
                   S.fake_risk(0.02), T0)
        self.assertEqual(res.decision.risk_tier, "FINE")
        self.assertEqual(res.decision.presented_tier, "FINE")
        self.assertFalse(res.decision.notify)
        self.assertEqual(res.events, ())
        self.assertIsNone(res.group)

    def test_case2_train1_delay_confirms_watch(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        first = flow(jrn, st, box,
                     bundle(live_est(30.0, obs="a1"), T0),
                     bundle(live_est(12.0, 5.0, "a2"), T0),
                     S.fake_risk(0.35), T0)
        self.assertFalse(first.decision.notify)
        jrn2 = first.journey
        at = T0 + dt.timedelta(minutes=5)
        second = flow(jrn2, st, box,
                      bundle(live_est(30.0, obs="b1"), at),
                      bundle(live_est(12.0, 5.0, "b2"), at),
                      S.fake_risk(0.36), at)
        self.assertEqual(second.decision.transition, "FINE_to_WATCH")
        self.assertEqual(len(second.events), 1)
        self.assertEqual(second.events[0].event_kind, "RISK_TRANSITION")
        self.assertIsNotNone(second.group)
        self.assertEqual(len(second.group.member_event_ids), 1)
        msg = [m for m in second.messages
               if m["fields"]["template"] == "WATCH"][0]
        self.assertEqual(msg["fields"]["p_miss_raw"], 0.36)
        self.assertIn("uncalibrated", msg["fields"]["p_miss_note"])
        self.assertEqual(msg["fields"]["calibration_status"], "NOT_CALIBRATED")
        self.assertEqual(msg["fields"]["train1_arrival_delay_minutes"], 30.0)
        self.assertEqual(msg["fields"]["train1_evidence_provenance"], "LIVE")
        self.assertEqual(msg["fields"]["train2_evidence_provenance"], "LIVE")

    def test_case3_train2_delay_preserves_connection(self):
        # High Train 1 delay but a late Train 2 keeps risk low: no
        # Train-1-alone assumption may drive the decision.
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(45.0, obs="c1"), T0),
                   bundle(live_est(50.0, 5.0, "c2"), T0),
                   S.fake_risk(0.05), T0)
        self.assertEqual(res.decision.risk_tier, "FINE")
        self.assertFalse(res.decision.notify)

    def test_case4_recovery_clears(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        for i, obs in enumerate(("w1", "w3")):
            at = T0 + dt.timedelta(minutes=i * 5)
            out = flow(jrn, st, box,
                       bundle(live_est(35.0, obs=obs), at),
                       bundle(live_est(12.0, 5.0, "w%d" % (i * 2 + 2)), at),
                       S.fake_risk(0.35), at)
            jrn = out.journey
        self.assertEqual(jrn.risk_tier, "WATCH")
        for i, obs in enumerate(("r1", "r3")):
            at = T0 + dt.timedelta(minutes=10 + i * 5)
            out = flow(jrn, st, box,
                       bundle(live_est(2.0, obs=obs), at),
                       bundle(live_est(1.0, 1.0, "r%d" % (i * 2 + 2)), at),
                       S.fake_risk(0.10), at)
            jrn = out.journey
        self.assertEqual(jrn.risk_tier, "CLEARED")
        cleard = [m for m in out.messages
                  if m["fields"]["template"] == "CLEARED"]
        self.assertTrue(cleard)

    def test_case5_train2_delay_reduces_risk(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        for i in range(2):
            at = T0 + dt.timedelta(minutes=i * 5)
            out = flow(jrn, st, box,
                       bundle(live_est(9.0, obs="v%d" % i), at),
                       bundle(live_est(12.0, 5.0, "u%d" % i), at),
                       S.fake_risk(0.65), at)
            jrn = out.journey
        self.assertEqual(jrn.risk_tier, "ACT_NOW")
        for i in range(2):
            at = T0 + dt.timedelta(minutes=10 + i * 5)
            out = flow(jrn, st, box,
                       bundle(live_est(9.0, obs="x%d" % i), at),
                       bundle(live_est(60.0, 5.0, "y%d" % i), at),
                       S.fake_risk(0.05), at)
            jrn = out.journey
        self.assertEqual(jrn.risk_tier, "CLEARED")


class HardFactCases(unittest.TestCase):
    """Cases 6–9: accepted hard facts bypass confirmation."""

    def test_case6_train1_cancel_immediate(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(9.0, obs="k1"), T0),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.02), T0,
                   facts=[cancel_fact(key="NTES-12243-cancel")])
        self.assertEqual(res.decision.risk_tier, "ACT_NOW")
        self.assertEqual(res.decision.transition, "")
        self.assertTrue(res.decision.notify)
        self.assertEqual(len(res.events), 1)
        self.assertEqual(res.events[0].reason_code,
                         "hard_fact_train1_cannot_reach_transfer")
        msg = [m for m in res.messages
               if m["fields"]["template"] == "HARD_FACT"][0]
        self.assertEqual(msg["fields"]["hard_fact_source"], "MANUAL_NTES")

    def test_case7_train2_cancel_immediate(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(), T0), bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.02), T0,
                   facts=[cancel_fact(role="TRAIN2", event="CANCELLED",
                                       key="NTES-12639-cancel")])
        self.assertEqual(res.decision.risk_tier, "ACT_NOW")
        self.assertEqual(res.events[0].reason_code,
                         "hard_fact_train2_unavailable_at_transfer")

    def test_case8_platform_change_is_not_a_hard_fact(self):
        from crossover.identity import PolicyError
        with self.assertRaises(PolicyError):
            H.validate_pair("TRAIN1", "TRANSFER_PLATFORM_CHANGED")
        # The journey is recomputed with the wider cross-platform
        # transfer instead: probability path, no hard-fact machinery.
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(), T0), bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.10), T0)
        self.assertEqual(res.decision.hard_facts_applied, ())
        self.assertEqual(res.decision.risk_tier, "FINE")

    def test_case9_departed_missed_with_alternatives(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        cands = [
            alt_mod.ServiceCandidate(
                train_number="06577", train_run_id="R-06577",
                departure_station_code="KPD",
                destination_station_code="SBC",
                scheduled_departure_utc=dt.datetime(
                    2026, 12, 17, 4, 50, tzinfo=dt.timezone.utc),
                scheduled_arrival_utc=None),
            alt_mod.ServiceCandidate(
                train_number="12640", train_run_id="R-12640",
                departure_station_code="KPD",
                destination_station_code="SBC",
                scheduled_departure_utc=dt.datetime(
                    2026, 12, 17, 5, 30, tzinfo=dt.timezone.utc),
                scheduled_arrival_utc=None),
        ]
        res = flow(
            jrn, st, box, bundle(live_est(60.0, obs="k1"), T0),
            bundle(live_est(12.0, 5.0, "k2"), T0), S.fake_risk(0.02), T0,
            facts=[cancel_fact(
                role="TRAIN2", event="DEPARTED_TRANSFER_STATION",
                key="STN-KPD-dep-12639",
                actual_departure_at_utc=dt.datetime(
                    2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc))],
            cands=cands)
        self.assertEqual(res.journey.lifecycle_status.value, "MISSED")
        self.assertEqual(res.decision.risk_tier, "ACT_NOW")
        kinds = sorted(e.event_kind for e in res.events)
        self.assertEqual(kinds, ["LIFECYCLE_TRANSITION", "RISK_TRANSITION"])
        self.assertIsNotNone(res.group)
        self.assertEqual(len(res.group.member_event_ids), 2)
        msg = [m for m in res.messages
               if m["fields"]["template"] == "MISSED"][0]
        self.assertTrue(msg["headline"])
        self.assertIsNotNone(res.alternatives)
        self.assertTrue(res.alternatives.usable)
        self.assertEqual(res.alternatives.primary.train_number, "06577")
        self.assertEqual(res.alternatives.safer.train_number, "12640")
        # Frozen Case 9: exactly one combined passenger message, and the
        # group identity is the frozen GROUP formula for this fact.
        self.assertEqual(len(res.messages), 1)
        fact_id = H.accept(
            cancel_fact(role="TRAIN2", event="DEPARTED_TRANSFER_STATION",
                        key="STN-KPD-dep-12639",
                        actual_departure_at_utc=dt.datetime(
                            2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc)),
            transfer_station_code="KPD",
            expected_train1_run_id="R1",
            expected_train2_run_id="R2").hard_fact_id
        self.assertEqual(
            res.group.group_id,
            N.case9_group_id(journey_id="J1", hard_fact_id=fact_id))


class GapAndPriorCases(unittest.TestCase):
    """Cases 10–12, 14: stale, unavailable and validated-prior evidence."""

    def test_case10_stale_thin_buffer_not_sure(self):
        jrn, st, box = tight_journey(), S.state(), N.InMemoryOutbox()
        at = T0 + dt.timedelta(minutes=60)
        res = flow(jrn, st, box,
                   bundle(live_est(9.0, obs="s1"), at, age_min=40),
                   bundle(live_est(12.0, 5.0, "s2"), at, age_min=40),
                   S.fake_risk(0.5), at)
        self.assertFalse(res.decision.usable)
        self.assertEqual(res.decision.presented_tier, "NOT_SURE")
        self.assertEqual(res.journey.risk_tier, "FINE")
        self.assertEqual(res.decision.confidence, "STALE")
        warnings = [e for e in res.events
                    if e.event_kind == "CONFIDENCE_WARNING"]
        self.assertEqual(len(warnings), 1)
        msg = [m for m in res.messages
               if m["fields"]["template"] == "NOT_SURE"][0]
        self.assertTrue(msg["headline"])

    def test_case11_stale_loose_buffer_quiet(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        at = T0 + dt.timedelta(minutes=60)
        res = flow(jrn, st, box,
                   bundle(live_est(9.0, obs="s1"), at, age_min=40),
                   bundle(live_est(12.0, 5.0, "s2"), at, age_min=40),
                   S.fake_risk(0.5), at)
        self.assertFalse(res.decision.usable)
        self.assertEqual(res.decision.presented_tier, "FINE")
        self.assertEqual(res.decision.confidence, "STALE")
        self.assertFalse(any(e.event_kind == "RISK_TRANSITION"
                             for e in res.events))

    def test_case12_validated_prior_usable_degraded(self):
        # The catalogue authorizes no Train 1 prior in the MVP, so the
        # default policy rejects it; an explicitly allowlisted future
        # policy version may admit it as ESTIMATED/DEGRADED.
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        window = (T0 - dt.timedelta(days=30), T0 + dt.timedelta(days=1))
        denied = flow(
            jrn, st, box,
            bundle(live_est(14.0, obs="p0"), T0, kind="VALIDATED_PRIOR",
                   prior_method="L1_HISTORICAL_EMPIRICAL_V1",
                   prior_window=window),
            bundle(live_est(12.0, 5.0, "k2"), T0),
            S.fake_risk(0.20), T0)
        self.assertFalse(denied.decision.usable)
        self.assertIn("train_prior_validation_missing",
                      denied.decision.unusable_reasons)
        res = flow(
            S.journey(), S.state(), N.InMemoryOutbox(),
            bundle(live_est(14.0, obs="p0"), T0, kind="VALIDATED_PRIOR",
                   prior_method="L1_HISTORICAL_EMPIRICAL_V1",
                   prior_window=window, prior_version="val-1"),
            bundle(live_est(12.0, 5.0, "k2"), T0),
            S.fake_risk(0.20), T0, cfg=PRIOR_CONFIG)
        self.assertTrue(res.decision.usable)
        self.assertEqual(res.decision.confidence, "DEGRADED")
        self.assertEqual(res.decision.risk_tier, "FINE")

    def test_case14_pre_start_estimated_labelled(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        est = live_est(14.0, 6.0, obs="e0", prov=Provenance.ESTIMATED,
                       conf=DataConfidence.DEGRADED, method="L3_FORECAST")
        res = flow(jrn, st, box,
                   bundle(est, T0, kind="VALIDATED_PRIOR",
                          prior_method="L1_HISTORICAL_EMPIRICAL_V1",
                          prior_window=(T0 - dt.timedelta(days=30),
                                        T0 + dt.timedelta(days=1)),
                          prior_version="val-1"),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.30), T0, cfg=PRIOR_CONFIG)
        self.assertTrue(res.decision.usable)
        self.assertEqual(res.decision.p_miss_used, 0.30)
        self.assertEqual(res.decision.calibration_status, "NOT_CALIBRATED")

    def test_fresh_but_undistributable_means_are_unavailable(self):
        # Catalogue boundary subfixtures for Cases 10/11/12: a fresh
        # observation without a constructible delay mean is
        # UNAVAILABLE, carries the train-specific reason code, leaves
        # probability null and resets counters. No zero inference.
        for role, event, code in (
                ("TRAIN1", "ARRIVAL", "TRAIN1_ARRIVAL_DELAY_UNAVAILABLE"),
                ("TRAIN2", "DEPARTURE", "TRAIN2_DEPARTURE_DELAY_UNAVAILABLE")):
            meanless = DelayEstimate(
                train_role=role, event=event, usable=True,
                sigma_minutes=8.0, mean_provenance=Provenance.LIVE,
                confidence=DataConfidence.HIGH, observation_id="fresh1")
            jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
            t1 = bundle(meanless if role == "TRAIN1"
                        else live_est(9.0, obs="ok1"), T0)
            t2 = bundle(meanless if role == "TRAIN2"
                        else live_est(12.0, 5.0, "ok2"), T0)
            res = flow(jrn, st, box, t1, t2, S.fake_risk(0.5), T0)
            self.assertFalse(res.decision.usable, role)
            self.assertIn(code, res.decision.unusable_reasons, role)
            self.assertEqual(res.decision.confidence, "UNAVAILABLE", role)
            self.assertIsNone(res.decision.p_miss_used, role)
            self.assertEqual(st.watch_streak, 0, role)
            self.assertEqual(st.act_streak, 0, role)


class RobustnessCases(unittest.TestCase):
    """Cases 13, 15, 16 plus provenance and replay guards."""

    def test_case13_implausible_spike_quarantined_then_corroborated(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        base = flow(jrn, st, box,
                    bundle(live_est(9.0, obs="n1"), T0),
                    bundle(live_est(12.0, 5.0, "n2"), T0),
                    S.fake_risk(0.05), T0)
        jrn = base.journey
        at = T0 + dt.timedelta(minutes=5)
        spike = flow(jrn, st, box,
                     bundle(live_est(130.0, obs="n3"), at),
                     bundle(live_est(12.0, 5.0, "n4"), at),
                     S.fake_risk(0.9), at)
        self.assertFalse(spike.decision.usable)
        self.assertIn("d1_implausible_quarantined",
                      spike.decision.unusable_reasons)
        at2 = T0 + dt.timedelta(minutes=10)
        confirm = flow(spike.journey, st, box,
                       bundle(live_est(125.0, obs="n5"), at2),
                       bundle(live_est(12.0, 5.0, "n6"), at2),
                       S.fake_risk(0.9), at2)
        self.assertTrue(confirm.decision.usable)

    def test_case15_replay_is_idempotent_and_claimable(self):
        from crossover.notify import VersionConflict
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        at = T0
        first = flow(jrn, st, box,
                     bundle(live_est(35.0, obs="d1"), at),
                     bundle(live_est(12.0, 5.0, "d2"), at),
                     S.fake_risk(0.35), at)
        at2 = T0 + dt.timedelta(minutes=5)
        second = flow(first.journey, st, box,
                      bundle(live_est(35.0, obs="d3"), at2),
                      bundle(live_est(12.0, 5.0, "d4"), at2),
                      S.fake_risk(0.36), at2)
        self.assertEqual(second.decision.transition, "FINE_to_WATCH")
        self.assertEqual(len(box.events), 1)
        group = second.group
        self.assertIsNotNone(group)
        self.assertEqual(len(second.events), 1)
        # Exact replay: no duplicate event, no state change.
        replay = flow(second.journey, st, box,
                      bundle(live_est(35.0, obs="d3"), at2),
                      bundle(live_est(12.0, 5.0, "d4"), at2),
                      S.fake_risk(0.36), at2)
        self.assertTrue(replay.decision.duplicate)
        self.assertEqual(len(box.events), 1)
        # Group-level claim/ack; a second claimer is rejected.
        claimed = box.claim_group(group.group_id, owner="worker-1")
        self.assertEqual(len(claimed.member_event_ids), 1)
        with self.assertRaises(VersionConflict):
            box.claim_group(group.group_id, owner="worker-2")
        acked = box.ack_group(group.group_id, owner="worker-1")
        self.assertEqual(acked.status, "PUBLISH_ACCEPTED")

    def test_case16_outcome_contract_exposed_not_implemented(self):
        # Phase 6 owns outcome ingestion. Phase 5 exposes the stable join
        # keys an outcome record will need and nothing more.
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(), T0), bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.02), T0)
        self.assertTrue(res.decision.evaluation_id)
        self.assertEqual(res.evaluated_input_hash, "h")
        self.assertFalse(hasattr(res.decision, "outcome"))

    def test_simulated_provenance_rejected_without_replay_mode(self):
        from crossover.domain import Journey as _J  # noqa: F401 (anchor)
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        est = live_est(9.0, obs="sim1", prov=Provenance.SIMULATED)
        res = flow(jrn, st, box,
                   bundle(est, T0, kind="LIVE_OBSERVATION",
                          scope_ok=True), bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.5), T0)
        self.assertFalse(res.decision.usable)
        self.assertIn("train1_replay_provenance_not_permitted",
                      res.decision.unusable_reasons)

    def test_simulated_allowed_in_replay_mode(self):
        from crossover import transfer as T
        dist = T.build_transfer_distribution(T.TransferInputs(
            station_code="KPD", familiarity="REGULAR",
            extra_time_required=False))
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        est = live_est(9.0, obs="sim1", prov=Provenance.SIMULATED,
                       conf=DataConfidence.DEGRADED)
        out = U.evaluate_journey(
            jrn, st, train1=U.EvidenceBundle(
                estimate=est, evidence_kind=P.EVIDENCE_LIVE,
                quality="ACCEPTED", scope_ok=True,
                source_observed_at=T0, fetched_at=T0),
            train2=U.EvidenceBundle(
                estimate=live_est(12.0, 5.0, "k2"),
                evidence_kind=P.EVIDENCE_LIVE, quality="ACCEPTED",
                scope_ok=True, source_observed_at=T0, fetched_at=T0),
            risk=S.fake_risk(0.1), transfer=dist,
            transfer_median_seconds=dist.mean_seconds,
            transfer_p90_seconds=dist.mean_seconds * 1.3,
            schedule_snapshot_id="snap-1", model_version="L1",
            outbox=box, evaluated_at=T0, replay_mode=True)
        self.assertTrue(out.decision.usable)
        self.assertEqual(out.decision.prediction_status, "AVAILABLE")
        # SIMULATED provenance is permitted in replay mode but can never
        # produce HIGH confidence.
        self.assertEqual(out.decision.confidence, "DEGRADED")

    def test_estimate_none_is_unavailable_not_sure_on_thin_buffer(self):
        jrn, st, box = tight_journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   U.EvidenceBundle(estimate=None, quality="MISSING_FIELDS",
                                    source_observed_at=T0, fetched_at=T0),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.5), T0)
        self.assertFalse(res.decision.usable)
        self.assertEqual(res.decision.prediction_status, "UNAVAILABLE")
        self.assertIsNone(res.decision.p_miss_used)
        self.assertIn("train_evidence_unavailable",
                      res.decision.unusable_reasons)
        self.assertIn("TRAIN1_ARRIVAL_DELAY_UNAVAILABLE",
                      res.decision.unusable_reasons)
        self.assertEqual(res.decision.confidence, "UNAVAILABLE")
        # Missing evidence still yields slack (zero-default medians), so a
        # thin buffer presents NOT_SURE rather than a false FINE.
        self.assertEqual(res.decision.presented_tier, "NOT_SURE")
        self.assertEqual(res.decision.slack_basis, "PARTIAL_FALLBACK")

    def test_stale_only_median_uses_safe_direction_slack(self):
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        no_median = DelayEstimate(
            train_role="TRAIN1", event="ARRIVAL", usable=True,
            sigma_minutes=8.0, mean_provenance=Provenance.LIVE,
            confidence=DataConfidence.DEGRADED, observation_id="old1")
        res = flow(jrn, st, box,
                   U.EvidenceBundle(
                       estimate=no_median, evidence_kind=P.EVIDENCE_LIVE,
                       quality="ACCEPTED", scope_ok=True,
                       source_observed_at=T0 - dt.timedelta(minutes=40),
                       fetched_at=T0, stale_median_minutes=40.0),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.05), T0)
        self.assertFalse(res.decision.usable)
        self.assertEqual(res.decision.slack_basis, "DISTRIBUTION_MEDIAN")
        # Stale Train 1 median enters only via the safe direction.
        self.assertAlmostEqual(res.decision.slack_seconds,
                               3120.0 - 40.0 * 60.0 - 330.0 - 180.0)

    def test_missing_schedule_never_crashes_slack(self):
        jrn = S.journey(train1_scheduled_arrival=None,
                        train2_scheduled_departure=None)
        st, box = S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(), T0),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.05), T0, sched=False)
        self.assertTrue(res.decision.usable)
        self.assertIsNone(res.decision.slack_seconds)
        self.assertEqual(res.decision.slack_basis, "")
        self.assertEqual(res.decision.presented_tier, "FINE")

    def test_real_phase4_output_flows_through(self):
        from crossover import risk as R
        from crossover import transfer as T
        dist = T.build_transfer_distribution(T.TransferInputs(
            station_code="KPD", familiarity="REGULAR",
            extra_time_required=False, arrival_platform="1",
            departure_platform="1"))
        e1 = live_est(9.0, 10.0, obs="r1", method="TRAIN1_L0_V1")
        e2 = live_est(12.0, 5.0, "r2", role="TRAIN2", event="DEPARTURE",
                      method="TRAIN2_LIVE_BASELINE_V1")
        rk = R.evaluate_connection(R.RiskInputs(
            train1=e1, train2=e2, transfer=dist,
            scheduled_arrival_1_utc=S.A1, scheduled_departure_2_utc=S.D2,
            seed=7))
        self.assertTrue(rk.usable)
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        out = flow(jrn, st, box,
                   bundle(e1, T0), bundle(e2, T0), rk, T0,
                   transfer_med=dist.mean_seconds)
        self.assertTrue(out.decision.usable)
        self.assertEqual(out.decision.p_miss_used, rk.p_miss)
        self.assertEqual(out.evaluated_input_hash, rk.evaluated_input_hash)


class PredicateAndScopeRegressions(unittest.TestCase):
    """H-2, H-3, M-1, M-2 and L-1 end-to-end regressions."""

    def test_probability_transition_survives_seen_fact(self):
        # H-2: CLEARED -> ACT_NOW re-escalation with a previously seen
        # fact re-presented must still emit event, group and message.
        fact = cancel_fact(key="NTES-12243-seen")
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        for i, p in enumerate((0.72, 0.72)):
            at = T0 + dt.timedelta(minutes=5 * i)
            res = flow(jrn, st, box,
                       bundle(live_est(30.0, obs=f"s{i}"), at),
                       bundle(live_est(12.0, 5.0, f"t{i}"), at),
                       S.fake_risk(p), at)
            jrn = res.journey
        self.assertEqual(jrn.risk_tier, "ACT_NOW")
        for i, p in enumerate((0.05, 0.05)):
            at = T0 + dt.timedelta(minutes=10 + 5 * i)
            res = flow(jrn, st, box,
                       bundle(live_est(2.0, obs=f"c{i}"), at),
                       bundle(live_est(1.0, 1.0, f"d{i}"), at),
                       S.fake_risk(p), at,
                       facts=[fact] if i == 0 else [])
            jrn = res.journey
        self.assertEqual(jrn.risk_tier, "CLEARED")
        box_count = len(box.events)
        for i, p in enumerate((0.72, 0.72)):
            at = T0 + dt.timedelta(minutes=20 + 5 * i)
            res = flow(jrn, st, box,
                       bundle(live_est(45.0, obs=f"r{i}"), at),
                       bundle(live_est(12.0, 5.0, f"u{i}"), at),
                       S.fake_risk(p), at, facts=[fact])
            jrn = res.journey
        self.assertEqual(res.decision.transition, "CLEARED_to_ACT_NOW")
        self.assertTrue(res.decision.notify)
        self.assertEqual(len(res.events), 1)
        self.assertEqual(res.events[0].event_kind, "RISK_TRANSITION")
        self.assertIsNotNone(res.group)
        self.assertEqual(len(res.messages), 1)
        self.assertGreater(len(box.events), box_count)
        # Exact replay duplicates nothing.
        replay = flow(jrn, st, box,
                      bundle(live_est(45.0, obs="r1"),
                             T0 + dt.timedelta(minutes=25)),
                      bundle(live_est(12.0, 5.0, "u1"),
                             T0 + dt.timedelta(minutes=25)),
                      S.fake_risk(0.72), T0 + dt.timedelta(minutes=25),
                      facts=[fact])
        self.assertTrue(replay.decision.duplicate)
        self.assertEqual(replay.events, ())

    def test_departed_predicate_false_downgrades_without_missed(self):
        # H-3: departure the passenger could still have made (Train 1
        # nearly on time) is ACT_NOW without the MISSED lifecycle.
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(
            jrn, st, box, bundle(live_est(9.0, obs="k1"), T0),
            bundle(live_est(12.0, 5.0, "k2"), T0), S.fake_risk(0.02), T0,
            facts=[cancel_fact(
                role="TRAIN2", event="DEPARTED_TRANSFER_STATION",
                key="STN-KPD-dep-late",
                actual_departure_at_utc=dt.datetime(
                    2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc))])
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        self.assertNotEqual(res.journey.lifecycle_status.value, "MISSED")
        self.assertFalse(res.decision.lifecycle_changed)
        kinds = [e.event_kind for e in res.events]
        self.assertEqual(kinds, ["RISK_TRANSITION"])
        self.assertEqual(
            res.events[0].reason_code, "hard_fact_train2_already_departed")

    def test_wrong_run_fact_never_applies(self):
        # M-1 end to end: a corroborated fact for another run is
        # rejected; the probability path continues undisturbed.
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(9.0, obs="k1"), T0),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.05), T0,
                   facts=[cancel_fact(key="NTES-x-wrong", run="OTHER-RUN")])
        self.assertEqual(res.decision.hard_facts_applied, ())
        self.assertEqual(res.journey.risk_tier, "FINE")
        self.assertEqual(res.decision.prediction_status, "AVAILABLE")

    def test_postdating_fact_rejected_for_dated_journey(self):
        dated = S.journey(service_date=S.DAY)
        st, box = S.state(), N.InMemoryOutbox()
        late_fact = cancel_fact(
            key="NTES-late", source_observed_at_utc=T0 + dt.timedelta(days=2))
        res = flow(dated, st, box,
                   bundle(live_est(9.0, obs="k1"), T0),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.05), T0, facts=[late_fact])
        self.assertEqual(res.decision.hard_facts_applied, ())
        self.assertEqual(res.journey.risk_tier, "FINE")

    def test_unknown_train1_delay_yields_no_feasible_alternative(self):
        # M-2: hard-fact ACT_NOW with undistributable Train 1 delay
        # must not present a timetable-only candidate as feasible.
        from crossover.forecast import DelayEstimate
        meanless = DelayEstimate(
            train_role="TRAIN1", event="ARRIVAL", usable=True,
            sigma_minutes=8.0, mean_provenance=Provenance.LIVE,
            confidence=DataConfidence.DEGRADED, observation_id="x1")
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        cands = [alt_mod.ServiceCandidate(
            train_number="06655", train_run_id="R-06655",
            departure_station_code="KPD", destination_station_code="SBC",
            scheduled_departure_utc=dt.datetime(
                2026, 12, 17, 6, 0, tzinfo=dt.timezone.utc),
            scheduled_arrival_utc=None)]
        res = U.evaluate_journey(
            jrn, st,
            train1=U.EvidenceBundle(
                estimate=meanless, evidence_kind=P.EVIDENCE_LIVE,
                quality="ACCEPTED", scope_ok=True,
                source_observed_at=T0, fetched_at=T0),
            train2=bundle(live_est(12.0, 5.0, "k2"), T0),
            risk=S.fake_risk(0.02), transfer_median_seconds=330.0,
            transfer_p90_seconds=429.0, schedule_snapshot_id="snap-1",
            model_version="L1",
            facts=[cancel_fact(role="TRAIN2", event="CANCELLED",
                               key="NTES-12639-x")],
            outbox=box, alternatives=cands, destination_station_code="SBC",
            evaluated_at=T0)
        self.assertEqual(res.journey.risk_tier, "ACT_NOW")
        self.assertIsNotNone(res.alternatives)
        self.assertFalse(res.alternatives.usable)
        self.assertIsNone(res.alternatives.primary)
        self.assertIn("train1_delay_unknown_for_ready_time",
                      res.alternatives.reasons)

    def test_transfer_object_median_used_when_argument_absent(self):
        # L-1: explicit argument wins; otherwise the transfer object's
        # median drives slack instead of the configured fallback.
        from crossover import transfer as T
        dist = T.build_transfer_distribution(T.TransferInputs(
            station_code="KPD", familiarity="REGULAR",
            extra_time_required=False))
        jrn, st, box = S.journey(), S.state(), N.InMemoryOutbox()
        res = flow(jrn, st, box,
                   bundle(live_est(9.0, obs="k1"), T0),
                   bundle(live_est(12.0, 5.0, "k2"), T0),
                   S.fake_risk(0.02), T0, transfer_med=None,
                   transfer_obj=dist)
        self.assertTrue(res.decision.usable)
        self.assertEqual(res.decision.slack_basis, "DISTRIBUTION_MEDIAN")
        self.assertAlmostEqual(
            res.decision.slack_seconds,
            3120.0 - 9.0 * 60.0 - dist.mean_seconds - 180.0)


if __name__ == "__main__":
    unittest.main()
