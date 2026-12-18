"""Shared Phase 5 test factories (offline, deterministic)."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import policy as P
from crossover.domain import Journey
from crossover.enums import CautionLevel, DataConfidence, Provenance
from crossover import risk as R

DAY = dt.date(2026, 12, 17)
A1 = dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)  # 08:43 IST
D2 = dt.datetime(2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc)   # 09:35 IST
T0 = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.timezone.utc)


def journey(**kw):
    params = {"journey_id": "J1", "train1_run_key": "R1", "train2_run_key": "R2",
              "transfer_station_code": "KPD",
              "train1_scheduled_arrival": A1,
              "train2_scheduled_departure": D2,
              "caution_level": CautionLevel.BALANCED,
              "boarding_cutoff_seconds": 180}
    params.update(kw)
    return Journey(**params)


def live_evidence(obs_id="o1", mean=9.0, sigma=10.0, role="TRAIN1", event="ARRIVAL",
                 evaluated_at=None, age_min=2.0, quality="ACCEPTED",
                 scope_ok=True, provenance="LIVE", kind="LIVE_OBSERVATION"):
    evaluated_at = evaluated_at or T0
    source = evaluated_at - dt.timedelta(minutes=age_min)
    return P.TrainEvidence(
        evidence_kind=kind, quality=quality, provenance=provenance,
        role=role, event=event, scope_ok=scope_ok, observation_id=obs_id,
        delay_mean_minutes=mean, delay_median_minutes=mean,
        delay_sigma_minutes=sigma, source_observed_at=source,
        fetched_at=evaluated_at)


def prior_evidence(prior_id="p1", mean=14.0, median=14.0,
                   evaluated_at=None, method="L1_HISTORICAL_EMPIRICAL_V1",
                   role="TRAIN1", event="ARRIVAL"):
    evaluated_at = evaluated_at or T0
    return P.TrainEvidence(
        evidence_kind=P.EVIDENCE_PRIOR, quality="ACCEPTED",
        provenance=Provenance.ESTIMATED.value, role=role, event=event,
        scope_ok=True, prior_id=prior_id, delay_mean_minutes=mean,
        delay_median_minutes=median, delay_sigma_minutes=6.0,
        fetched_at=evaluated_at, prior_method=method,
        prior_validation_version="val-1",
        prior_valid_from=evaluated_at - dt.timedelta(days=30),
        prior_valid_until=evaluated_at + dt.timedelta(days=1))


def missing_evidence(role="TRAIN1", event="ARRIVAL"):
    return P.TrainEvidence(
        evidence_kind=P.EVIDENCE_UNAVAILABLE, quality="MISSING_FIELDS",
        provenance=Provenance.ESTIMATED.value, role=role, event=event,
        scope_ok=True)


def fake_risk(p_miss=0.1, usable=True, n_valid=2000, upper=None):
    return R.ConnectionRisk(
        usable=usable, p_miss=p_miss, n_samples=2000, n_valid=n_valid,
        n_missed=int((p_miss or 0) * n_valid),
        invalid_reasons={}, mc_standard_error=0.01,
        mc_upper_bound_95=upper, mc_bound_method="M" if upper else None,
        seed=7, runtime_implementation="CPython", runtime_version="3.9",
        rng_algorithm="X", dependence="INDEPENDENT",
        train1_summary={}, train2_summary={}, transfer_summary={},
        provenances={}, overall_provenance="LIVE", overall_confidence="HIGH",
        reasons=(), evaluated_input_hash="h")


def evaluation(t1=None, t2=None, risk=None, evaluated_at=None,
               transfer_median=330.0, schedule=True, replay_mode=False,
               journey_id="J1", model_version="L1", snapshot="snap-1",
               transfer_prov="ESTIMATED"):
    evaluated_at = evaluated_at or T0
    return P.PolicyEvaluation(
        journey_id=journey_id,
        train1=t1 or live_evidence(evaluated_at=evaluated_at),
        train2=t2 or live_evidence(obs_id="o2", mean=12.0, sigma=5.0,
                                   role="TRAIN2", event="DEPARTURE",
                                   evaluated_at=evaluated_at),
        risk=risk if risk is not None else fake_risk(),
        transfer_median_seconds=transfer_median,
        transfer_p90_seconds=(transfer_median or 0) * 1.3,
        transfer_missing=transfer_median is None,
        transfer_provenance=transfer_prov,
        schedule_snapshot_id=snapshot,
        scheduled_arrival_1_utc=A1 if schedule else None,
        scheduled_departure_2_utc=D2 if schedule else None,
        boarding_cutoff_seconds=180,
        transfer_profile_version="TRANSFER_PROFILE_V1",
        model_version=model_version, evaluated_at=evaluated_at,
        replay_mode=replay_mode)


def state(journey_id="J1"):
    return P.JourneyPolicyState(journey_id=journey_id)


def config(**kw):
    return P.PolicyConfig(**kw)
