"""Deterministic end-to-end demo: register -> evaluate -> alert -> recover.

Everything is synthetic (SIMULATED fixtures, fixed seed). No provider
calls, no AWS, no network. Run from the repository root:

    /usr/bin/python3 -B demo/corridor_demo.py

Each step prints one JSON response consumed by the same contracts the
frontend handoff documents.
"""
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import alternatives as A
from crossover import hardfacts as H
from crossover import notify as N
from crossover import policy as P
from crossover import registration as G
from crossover import risk as R
from crossover import transfer as T
from crossover import usecase as U
from crossover.domain import (
    Journey,
    ScheduleSnapshot,
    StationScheduleEntry,
)
from crossover.enums import DataConfidence, Provenance
from crossover.forecast import DelayEstimate

T0 = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.timezone.utc)
A1 = dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
D2 = dt.datetime(2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc)
SEED = 20261217


def entry(code, seq, halt=True):
    return StationScheduleEntry(station_code=code, sequence=seq, is_halt=halt)


def snapshots():
    kw = dict(source_namespace="DEMO", captured_at=T0,
              service_date=dt.date(2026, 12, 17),
              station_timezone="Asia/Kolkata",
              operator_namespace="DEMO")
    t1 = ScheduleSnapshot(schedule_snapshot_id="demo-t1",
                          train_number="12243", entries=(
                              entry("MAS", 1), entry("KPD", 2)), **kw)
    t2 = ScheduleSnapshot(schedule_snapshot_id="demo-t2",
                          train_number="12639", entries=(
                              entry("KPD", 1), entry("SBC", 2)), **kw)
    return t1, t2


def transfer_dist():
    return T.build_transfer_distribution(T.TransferInputs(
        station_code="KPD", familiarity="REGULAR",
        extra_time_required=False))


def estimate(role, event, mean, sigma, obs):
    return DelayEstimate(
        train_role=role, event=event, usable=True, mean_minutes=mean,
        sigma_minutes=sigma, q10_minutes=mean - sigma,
        q50_minutes=mean, q90_minutes=mean + sigma, method="L0-DEMO",
        model_version="v1", mean_provenance=Provenance.LIVE,
        confidence=DataConfidence.HIGH, observation_id=obs)


DIST = transfer_dist()
P90 = float(__import__("math").exp(
    DIST.mu_log + 1.2815515655446004 * DIST.sigma_log))


def bundle(est, at, stale_min=2.0):
    src = at - dt.timedelta(minutes=stale_min)
    return U.EvidenceBundle(
        estimate=est, evidence_kind=P.EVIDENCE_LIVE, quality="ACCEPTED",
        scope_ok=True, source_observed_at=src, fetched_at=at)


def summarize(label, result):
    d = result.decision
    payload = {
        "step": label,
        "lifecycle": result.journey.lifecycle_status.value,
        "risk_tier": result.journey.risk_tier.value,
        "presented_tier": result.journey.presented_tier.value,
        "confidence": result.journey.data_confidence.value,
        "p_miss": d.p_miss_used,
        "calibration": d.calibration_status,
        "transition": d.transition,
        "usable": d.usable,
        "events": [e.event_kind for e in result.events],
        "messages": [m["headline"] for m in result.messages],
        "alternatives": (result.alternatives.primary.train_number
                         if result.alternatives and result.alternatives.usable
                         else None),
    }
    print(json.dumps(payload, indent=1))
    return result


def main():
    journey = Journey(
        journey_id="DEMO-J1", train1_run_key="DEMO-R1",
        train2_run_key="DEMO-R2", transfer_station_code="KPD",
        train1_number="12243", train2_number="12639",
        service_date=dt.date(2026, 12, 17),
        train1_scheduled_arrival=A1, train2_scheduled_departure=D2)
    t1snap, t2snap = snapshots()
    reg = G.register_journey(
        journey, train1_snapshot=t1snap, train2_snapshot=t2snap,
        transfer_station_code="KPD", boarding_cutoff_seconds=180)
    print(json.dumps({"step": "register", "registered": reg.registered,
                      "lifecycle": reg.journey.lifecycle_status.value,
                      "reason": reg.reason}))
    journey = reg.journey
    state = P.JourneyPolicyState(journey_id=journey.journey_id)
    box = N.InMemoryOutbox()

    def evaluate(d1, at, obs, facts=(), cands=None, dest=""):
        e1 = estimate("TRAIN1", "ARRIVAL", d1, 10.0, "d1-" + obs)
        risk = R.evaluate_connection(R.RiskInputs(
            train1=e1,
            train2=estimate("TRAIN2", "DEPARTURE", 12.0, 5.0, "d2-" + obs),
            transfer=DIST, scheduled_arrival_1_utc=A1,
            scheduled_departure_2_utc=D2, seed=SEED))
        return U.evaluate_journey(
            journey, state, train1=bundle(e1, at), train2=bundle(
                estimate("TRAIN2", "DEPARTURE", 12.0, 5.0, "d2-" + obs), at),
            risk=risk, transfer=DIST, transfer_median_seconds=None,
            transfer_p90_seconds=P90, schedule_snapshot_id="demo-t1",
            model_version="L1", facts=list(facts), outbox=box,
            alternatives=cands, destination_station_code=dest,
            evaluated_at=at)

    out = evaluate(9.0, T0, "on-time")
    journey = summarize("on-time FINE", out).journey
    out = evaluate(55.0, T0 + dt.timedelta(minutes=5), "d1")
    journey = summarize("first delay (no escalation yet)", out).journey
    out = evaluate(55.0, T0 + dt.timedelta(minutes=10), "d2")
    journey = summarize("WATCH confirmed", out).journey
    out = evaluate(60.0, T0 + dt.timedelta(minutes=15), "d3")
    journey = summarize("further delay", out).journey
    out = evaluate(9.0, T0 + dt.timedelta(minutes=20), "r1")
    journey = summarize("recovering (needs two clears)", out).journey
    out = evaluate(9.0, T0 + dt.timedelta(minutes=25), "r2")
    journey = summarize("CLEARED", out).journey

    fact = H.HardFactEvidence(
        train_role="TRAIN1", operational_event_type="CANCELLED",
        train_run_id="DEMO-R1", journey_id="DEMO-J1",
        transfer_station_code="KPD", source_namespace="MANUAL_NTES",
        source_fact_key="DEMO-cancel", source_observed_at_utc=T0,
        event_station_code="KPD", corroborated=True,
        verification_provenance="demo")
    out = evaluate(9.0, T0 + dt.timedelta(minutes=30), "h1", facts=[fact])
    summarize("hard-fact ACT_NOW (permanent lock)", out)


if __name__ == "__main__":
    main()
