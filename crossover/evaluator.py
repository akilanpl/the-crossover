"""Scheduled per-journey evaluation worker (delivery loop).

`run_evaluation()` is the framework-free core, fully testable with
fakes: load journey → load latest stored observations per train run
→ build samplers → `risk.evaluate_connection` →
`usecase.evaluate_journey` → persist journey/events/groups with the
store's conditional writes → send ONE SQS message per genuinely new
group.

Missing observations never become zero delay: a train with no
stored observation yields an explicitly unusable estimate with a
reason. Cross-invocation idempotency comes from persisted
`processed_eval_ids`: a repeat run with unchanged inputs creates no
new group and sends no message. The version-match journey write
makes concurrent invocations safe (loser returns `version_conflict`
and sends nothing).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import math
import zlib

from crossover import policy as policy_mod
from crossover import risk as risk_mod
from crossover import transfer as transfer_mod
from crossover import usecase as usecase_mod
from crossover.api import ConflictError
from crossover.forecast import DelayEstimate
from crossover.identity import PolicyError

EVALUATOR_VERSION = "EVALUATOR_V1"


class TableObservations:
    """Latest-stored-observation reader over a DynamoDB table client.

    Items are keyed by `train_run_key` and hold the stored
    observation dict consumed by `estimate_from_stored`. Used by the
    deployed evaluator; tests use `DictObservations` below.
    """

    def __init__(self, table):
        self.table = table

    def get_latest(self, train_run_key: str):
        response = self.table.get_item(Key={"train_run_key": train_run_key})
        item = response.get("Item")
        return dict(item) if item else None


class DictObservations:
    """In-memory latest-observation reader for tests and replay."""

    def __init__(self, by_run: dict | None = None):
        self.by_run = dict(by_run or {})

    def get_latest(self, train_run_key: str):
        item = self.by_run.get(train_run_key)
        return dict(item) if item else None


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(
        value, bool) and math.isfinite(value)


def estimate_from_stored(stored: dict | None, *, role: str,
                         event: str, reason: str) -> DelayEstimate:
    """Build a DelayEstimate from one stored observation dict.

    `stored` carries delay_mean/delay_sigma/observation_id/
    provenance/confidence/source_observed_at/fetched_at. Anything
    absent or non-finite yields an unusable estimate with a reason —
    never a zero delay.
    """
    base = {"train_role": role, "event": event,
            "method": "STORED_OBSERVATION_V1", "model_version": "L0"}
    if not stored:
        return DelayEstimate(usable=False,
                             reasons=(reason, "no_stored_observation"),
                             **base)
    mean, sigma = stored.get("delay_mean"), stored.get("delay_sigma")
    if not _finite(mean) or not _finite(sigma) or sigma < 0:
        return DelayEstimate(usable=False,
                             observation_id=str(
                                 stored.get("observation_id", "")),
                             reasons=(reason, "stored_delay_unusable"),
                             **base)
    from crossover.enums import DataConfidence, Provenance
    try:
        provenance = Provenance(str(stored.get("provenance", "REPLAY")))
    except ValueError:
        provenance = Provenance.REPLAY
    try:
        confidence = DataConfidence(
            str(stored.get("confidence", "DEGRADED")))
    except ValueError:
        confidence = DataConfidence.DEGRADED
    return DelayEstimate(
        usable=True, mean_minutes=float(mean),
        sigma_minutes=float(sigma), mean_provenance=provenance,
        confidence=confidence,
        observation_id=str(stored.get("observation_id", "")), **base)


def _instant(value):
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value)
        except ValueError:
            return None
    if isinstance(value, dt.datetime) and value.tzinfo is not None:
        return value.astimezone(dt.timezone.utc)
    return None


def _bundle(estimate: DelayEstimate, stored: dict | None = None):
    stored = stored or {}
    provenance = (estimate.mean_provenance.value
                  if estimate.mean_provenance else "")
    kind = (policy_mod.EVIDENCE_LIVE
            if estimate.usable and provenance == "LIVE"
            else policy_mod.EVIDENCE_UNAVAILABLE)
    return usecase_mod.EvidenceBundle(
        estimate=estimate if estimate.usable else None,
        evidence_kind=kind,
        quality="ACCEPTED" if estimate.usable else "MISSING_FIELDS",
        scope_ok=True,
        source_observed_at=_instant(stored.get("source_observed_at")),
        fetched_at=_instant(stored.get("fetched_at")))


def _jsonable(value):
    if isinstance(value, dt.datetime):
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if hasattr(value, "value"):
        return value.value
    return value


def _restore_state(journey_id: str, saved: dict):
    state = policy_mod.JourneyPolicyState(journey_id=journey_id)
    for field in ("watch_streak", "act_streak", "clear_streak",
                  "last_notified_tier", "last_confidence",
                  "last_risk_transition_id"):
        if field in saved:
            setattr(state, field, saved[field])
    if "hard_fact_lock" in saved:
        state.hard_fact_lock = bool(saved["hard_fact_lock"])
    for field in ("last_accepted_d1", "last_accepted_d2"):
        if field in saved:
            delay, obs = saved[field]
            setattr(state, field, policy_mod.AcceptedDelay(
                delay_minutes=float(delay), observation_id=str(obs)))
    return state


def _save_state(state) -> dict:
    return {
        "watch_streak": state.watch_streak,
        "act_streak": state.act_streak,
        "clear_streak": state.clear_streak,
        "last_notified_tier": state.last_notified_tier,
        "last_confidence": state.last_confidence,
        "last_risk_transition_id": state.last_risk_transition_id,
        "hard_fact_lock": state.hard_fact_lock,
        "last_accepted_d1": [state.last_accepted_d1.delay_minutes,
                             state.last_accepted_d1.observation_id],
        "last_accepted_d2": [state.last_accepted_d2.delay_minutes,
                             state.last_accepted_d2.observation_id],
    }


def _summary(result, est1: DelayEstimate, est2: DelayEstimate,
             risk) -> dict:
    """JSON-safe passenger summary for the SQS message body."""
    def train(est: DelayEstimate) -> dict:
        return {
            "delay_minutes": est.mean_minutes,
            "provenance": (est.mean_provenance.value
                           if est.mean_provenance else "UNAVAILABLE"),
            "age_minutes": est.age_minutes,
            "usable": est.usable,
        }
    raw_p = result.decision.p_miss_used
    sampling_error = getattr(risk, "mc_standard_error", None)
    if raw_p is None or not _finite(raw_p) or not _finite(
            sampling_error if sampling_error is not None else float("nan")):
        p_range = None
    else:
        p_range = [max(0.0, raw_p - sampling_error),
                   min(1.0, raw_p + sampling_error)]
    summary = {
        "presented_tier": result.journey.presented_tier.value,
        "risk_tier": result.journey.risk_tier.value,
        "p_miss": raw_p,
        "p_miss_sampling_range": p_range,
        "calibration": result.decision.calibration_status,
        "train1": train(est1),
        "train2": train(est2),
        "reasons": list(result.decision.transition_reason
                        and [result.decision.transition_reason] or []),
    }
    alternatives = result.alternatives
    if alternatives is not None and getattr(alternatives, "usable", False) \
            and alternatives.primary is not None:
        primary = alternatives.primary
        summary["next_service"] = {
            "train_number": primary.train_number,
            "scheduled_departure_utc":
                primary.scheduled_departure_utc.isoformat()
                if getattr(primary, "scheduled_departure_utc", None)
                else None,
        }
    else:
        summary["next_service"] = None
    return _jsonable(summary)


def run_evaluation(journey_id: str, *, store, observations, sqs,
                   queue_url: str, now: dt.datetime | None = None,
                   seed: int | None = None) -> dict:
    """Evaluate one journey once; persist; message new groups only."""
    instant = now.astimezone(dt.timezone.utc) if now is not None \
        else dt.datetime.now(dt.timezone.utc)
    record = store.get_journey(journey_id)
    if record is None:
        return {"ok": False, "reason": "unknown_journey"}
    journey = record.journey
    last_status = dict(record.last_status or {})
    saved_state = dict(last_status.get("policy_state", {}))
    processed_ids = list(last_status.get("processed_eval_ids", []))

    obs1 = observations.get_latest(journey.train1_run_key)
    obs2 = observations.get_latest(journey.train2_run_key)
    est1 = estimate_from_stored(
        obs1, role="TRAIN1", event="ARRIVAL",
        reason="TRAIN1_ARRIVAL_DELAY_UNAVAILABLE")
    est2 = estimate_from_stored(
        obs2, role="TRAIN2", event="DEPARTURE",
        reason="TRAIN2_DEPARTURE_DELAY_UNAVAILABLE")
    replay = not (obs1 and obs2) or any(
        str((o or {}).get("provenance", "REPLAY")) in ("REPLAY", "SIMULATED")
        for o in (obs1, obs2))
    dist = transfer_mod.build_transfer_distribution(
        transfer_mod.TransferInputs(
            station_code=journey.transfer_station_code,
            familiarity=journey.familiarity.value
            if hasattr(journey.familiarity, "value")
            else str(journey.familiarity),
            extra_time_required=bool(journey.extra_time_required)))
    useed = (seed if seed is not None else zlib.crc32(
        f"{journey_id}:{est1.observation_id}:{est2.observation_id}".encode()
        ) % (2 ** 31))
    risk = risk_mod.evaluate_connection(risk_mod.RiskInputs(
        train1=est1, train2=est2, transfer=dist,
        scheduled_arrival_1_utc=journey.train1_scheduled_arrival,
        scheduled_departure_2_utc=journey.train2_scheduled_departure,
        seed=useed))
    import math as _math
    p90 = float(_math.exp(dist.mu_log + 1.2815515655446004 * dist.sigma_log))
    bundle1 = _bundle(est1, obs1)
    bundle2 = _bundle(est2, obs2)

    from crossover import notify as notify_mod
    outbox = notify_mod.InMemoryOutbox()
    policy_state = _restore_state(journey_id, saved_state)
    try:
        result = usecase_mod.evaluate_journey(
            journey, policy_state,
            train1=bundle1, train2=bundle2, risk=risk, transfer=dist,
            transfer_median_seconds=None,
            transfer_p90_seconds=p90,
            schedule_snapshot_id=journey.schedule_snapshot_id,
            model_version="L1", outbox=outbox, evaluated_at=instant,
            replay_mode=replay)
    except (ValueError, PolicyError) as exc:
        return {"ok": False, "reason": f"evaluation_failed:{exc}"}

    if result.decision.evaluation_id in processed_ids:
        return {"ok": True, "duplicate": True,
                "transition": result.decision.transition}
    kept_ids = (processed_ids + [result.decision.evaluation_id])[-200:]
    try:
        stored = store.update_journey(
            result.journey, record.version,
            {**last_status,
             "policy_state": _save_state(policy_state),
             "processed_eval_ids": kept_ids})
    except ConflictError:
        return {"ok": False, "reason": "version_conflict"}
    new_groups = 0
    messages_sent = 0
    for event in result.events:
        store.put_event_if_absent(
            journey_id, _jsonable(dataclasses.asdict(event)))
    if result.group is not None:
        group = _jsonable(dataclasses.asdict(result.group))
        known_ids = {g.get("group_id")
                     for _, groups in [store.list_events(journey_id)]
                     for g in groups}
        if group["group_id"] not in known_ids:
            store.put_group_if_absent(journey_id, group)
            new_groups = 1
            # Only alert transitions push-notify. Confidence-only and
            # audit-only groups stay queryable via the events API but
            # never page the passenger.
            member_kinds = {e.event_kind for e in result.events
                            if getattr(e, "group_id", "")
                            == group["group_id"]}
            if member_kinds & {
                    notify_mod.EVENT_RISK_TRANSITION,
                    notify_mod.EVENT_LIFECYCLE_TRANSITION}:
                sqs.send_message(
                    QueueUrl=queue_url,
                    MessageBody=json.dumps(
                        {"group_id": group["group_id"],
                         "journey_id": journey_id,
                         "summary": _summary(
                             result, est1, est2, risk)}))
                messages_sent = 1
    # Persist the mutated policy state from this run.
    return {"ok": True, "duplicate": False,
            "transition": result.decision.transition,
            "usable": result.decision.usable,
            "new_groups": new_groups,
            "messages_sent": messages_sent,
            "stored_version": stored.version}
