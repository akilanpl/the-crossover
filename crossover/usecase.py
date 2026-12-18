"""Passenger-facing application use case (Phase 5).

Framework-independent orchestration: policy evaluation, logical
notification events and groups, messages, and next-service alternatives.
No HTTP server, auth, transport, storage implementation or UI lives here;
stores are injected interfaces with deterministic in-memory defaults.

Calibration is never claimed: `p_miss_used` is the raw Phase 4 estimate
with status NOT_CALIBRATED, and the zero-miss bound travels with its
documented meaning only.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover import alternatives as alt_mod
from crossover import hardfacts as hardfacts_mod
from crossover import notify as notify_mod
from crossover import policy as policy_mod
from crossover.domain import Journey, ensure_utc
from crossover.identity import POLICY_VERSION, PolicyError
from crossover.enums import LifecycleStatus, RiskTier

RISK_POLICY_VERSION = POLICY_VERSION


@dataclasses.dataclass(frozen=True)
class EvidenceBundle:
    """Raw caller inputs for one train's evidence descriptor."""

    estimate: object = None  # crossover.forecast.DelayEstimate | None
    evidence_kind: str = policy_mod.EVIDENCE_UNAVAILABLE
    quality: str = "ACCEPTED"
    scope_ok: bool = True
    source_observed_at: dt.datetime | None = None
    fetched_at: dt.datetime | None = None
    quarantined: bool = False
    stale_median_minutes: float | None = None
    prior_method: str = ""
    prior_validation_version: str = ""
    prior_valid_from: dt.datetime | None = None
    prior_valid_until: dt.datetime | None = None


def adapt_evidence(bundle: EvidenceBundle) -> policy_mod.TrainEvidence:
    """Translate Phase 2/3 outputs into the policy input contract.

    The caller selects scope and freshness; nothing is inferred here.
    """
    estimate = bundle.estimate
    if estimate is None or not getattr(estimate, "usable", False):
        return policy_mod.TrainEvidence(
            evidence_kind=policy_mod.EVIDENCE_UNAVAILABLE,
            quality=bundle.quality, provenance="ESTIMATED",
            role="", event="", scope_ok=False,
            observation_id=getattr(estimate, "observation_id", "") or "",
            prior_id=getattr(estimate, "profile_id", "") or "",
            source_observed_at=bundle.source_observed_at,
            fetched_at=bundle.fetched_at, quarantined=bundle.quarantined,
            stale_median_minutes=bundle.stale_median_minutes)
    q50 = getattr(estimate, "q50_minutes", None)
    median = q50 if q50 is not None else getattr(estimate, "mean_minutes", None)
    provenance = getattr(estimate.mean_provenance, "value", "ESTIMATED")
    return policy_mod.TrainEvidence(
        evidence_kind=bundle.evidence_kind,
        quality=bundle.quality, provenance=provenance,
        role=getattr(estimate, "train_role", ""),
        event=getattr(estimate, "event", ""),
        scope_ok=bundle.scope_ok,
        observation_id=getattr(estimate, "observation_id", "") or "",
        prior_id=getattr(estimate, "profile_id", "") or "",
        delay_mean_minutes=getattr(estimate, "mean_minutes", None),
        delay_median_minutes=median,
        delay_sigma_minutes=getattr(estimate, "sigma_minutes", None),
        source_observed_at=bundle.source_observed_at,
        fetched_at=bundle.fetched_at, quarantined=bundle.quarantined,
        stale_median_minutes=bundle.stale_median_minutes,
        prior_method=bundle.prior_method,
        prior_validation_version=bundle.prior_validation_version,
        prior_valid_from=bundle.prior_valid_from,
        prior_valid_until=bundle.prior_valid_until)


@dataclasses.dataclass
class InMemoryJourneyStore:
    """Deterministic Journey persistence with version-guarded writes."""

    journeys: dict = dataclasses.field(default_factory=dict)

    def save_if_version(self, journey: Journey, expected_version: int) -> Journey:
        current = self.journeys.get(journey.journey_id)
        current_version = current.state_version if current is not None else 0
        if current is not None and current_version != expected_version:
            from crossover.notify import VersionConflict
            raise VersionConflict(
                f"journey {journey.journey_id} version {current_version} "
                f"!= expected {expected_version}")
        if journey.journey_id in self.journeys and current is None:
            from crossover.notify import VersionConflict
            raise VersionConflict(f"journey {journey.journey_id} missing")
        self.journeys[journey.journey_id] = journey
        return journey

    def load(self, journey_id: str) -> Journey | None:
        return self.journeys.get(journey_id)


@dataclasses.dataclass(frozen=True)
class JourneyResult:
    """Complete passenger-facing outcome for one evaluation."""

    journey: Journey
    decision: policy_mod.PolicyDecision
    events: tuple
    group: object | None
    messages: tuple
    alternatives: object | None
    evaluated_input_hash: str = ""


def _str(value) -> str:
    return value.value if hasattr(value, "value") else str(value)


def evaluate_journey(journey: Journey, state: policy_mod.JourneyPolicyState,
                     *, train1: EvidenceBundle, train2: EvidenceBundle,
                     risk=None, transfer=None,
                     transfer_median_seconds: float | None = None,
                     transfer_p90_seconds: float | None = None,
                     schedule_snapshot_id: str = "",
                     model_version: str = "",
                     facts: list | None = None,
                     config: policy_mod.PolicyConfig | None = None,
                     outbox: notify_mod.InMemoryOutbox | None = None,
                     alternatives: list | None = None,
                     destination_station_code: str = "",
                     replay_mode: bool = False,
                     evaluated_at: dt.datetime | None = None) -> JourneyResult:
    """Run the full passenger flow for one evaluation.

    Assembles the policy evaluation, runs the engine, materializes
    logical events/groups/messages, selects alternatives when the
    connection needs them, and returns everything without side effects
    outside the injected stores ( journey persistence is the caller's ).
    """
    config = config or policy_mod.PolicyConfig()
    outbox = outbox if outbox is not None else notify_mod.InMemoryOutbox()
    facts = facts if facts is not None else []
    evaluated_at = ensure_utc(evaluated_at or policy_mod.utcnow(), "evaluated_at")

    ev1 = adapt_evidence(train1)
    ev2 = adapt_evidence(train2)
    transfer_prov = getattr(transfer, "provenance", "") or ""
    # Precedence: an explicit median argument wins; otherwise the
    # transfer object's median is used. Missing means no distribution
    # median is available at all, so the configured fallback applies.
    transfer_median = (transfer_median_seconds
                       if transfer_median_seconds is not None
                       else getattr(transfer, "mean_seconds", None))
    evaluation = policy_mod.PolicyEvaluation(
        journey_id=journey.journey_id, train1=ev1, train2=ev2, risk=risk,
        transfer_median_seconds=transfer_median,
        transfer_p90_seconds=transfer_p90_seconds,
        transfer_missing=(transfer_median is None),
        schedule_snapshot_id=schedule_snapshot_id,
        scheduled_arrival_1_utc=journey.train1_scheduled_arrival,
        scheduled_departure_2_utc=journey.train2_scheduled_departure,
        boarding_cutoff_seconds=journey.boarding_cutoff_seconds,
        transfer_profile_version=getattr(transfer, "config_version", ""),
        transfer_provenance=transfer_prov,
        model_version=model_version, evaluated_at=evaluated_at,
        replay_mode=replay_mode)

    prev_confidence = state.last_confidence
    prev_lifecycle = _str(journey.lifecycle_status)

    new_journey, decision, accepted_facts = policy_mod.evaluate(
        journey, state, evaluation, facts, config, evaluated_at)

    if decision.duplicate:
        # Exact replay: deterministic no-op. No new events, no
        # counter increments, no outbox writes, no messages.
        return JourneyResult(
            journey=new_journey, decision=decision, events=(), group=None,
            messages=(), alternatives=None,
            evaluated_input_hash=getattr(risk, "evaluated_input_hash", "")
            or "")

    # --- Materialize logical events. Frozen §7 identities. ---
    created: list = []
    group = None
    missed_fact_id: str | None = None
    if decision.notify or decision.hard_fact_evidence_events:
        applied = dict(decision.hard_facts_applied)
        for accepted in accepted_facts:
            if accepted.hard_fact_id not in applied:
                continue
            label = applied[accepted.hard_fact_id]
            if label == "hard_fact_to_MISSED":
                # Risk tier already ACT_NOW: lifecycle event only.
                missed_fact_id = accepted.hard_fact_id
                alert = notify_mod.lifecycle_event_id(
                    journey_id=journey.journey_id,
                    from_lifecycle=prev_lifecycle, to_lifecycle="MISSED",
                    trigger_kind=notify_mod.TRIGGER_HARD_FACT,
                    trigger_id=accepted.hard_fact_id,
                    policy_version=RISK_POLICY_VERSION)
                created.append(_lifecycle_event(
                    new_journey, decision, accepted, evaluated_at, alert))
            else:
                alert = notify_mod.risk_transition_id(
                    journey_id=journey.journey_id,
                    from_tier=_str(decision.previous_risk_tier),
                    to_tier="ACT_NOW",
                    trigger_kind=notify_mod.TRIGGER_HARD_FACT,
                    trigger_id=accepted.hard_fact_id,
                    policy_version=RISK_POLICY_VERSION)
                created.append(_risk_event(
                    new_journey, decision, accepted, alert, evaluated_at))
                state.last_risk_transition_id = alert
                if decision.lifecycle_changed:
                    # Case 9: the same DEPARTED fact moved both tiers;
                    # both events share this evaluation's group.
                    missed_fact_id = accepted.hard_fact_id
                    lifecycle_alert = notify_mod.lifecycle_event_id(
                        journey_id=journey.journey_id,
                        from_lifecycle=prev_lifecycle, to_lifecycle="MISSED",
                        trigger_kind=notify_mod.TRIGGER_HARD_FACT,
                        trigger_id=accepted.hard_fact_id,
                        policy_version=RISK_POLICY_VERSION)
                    created.append(_lifecycle_event(
                        new_journey, decision, accepted, evaluated_at,
                        lifecycle_alert))
        # A probability transition materializes even when previously
        # seen facts are re-presented: only a fact that actually drove
        # this round's tier (hard_applied) suppresses the estimate path,
        # and such rounds never carry a probability transition.
        if decision.transition and not applied:
            from_tier, to_tier = decision.transition.split("_to_")
            alert = notify_mod.risk_transition_id(
                journey_id=journey.journey_id, from_tier=from_tier,
                to_tier=to_tier,
                trigger_kind=notify_mod.TRIGGER_PREDICTION,
                trigger_id=decision.evaluation_id,
                policy_version=RISK_POLICY_VERSION)
            created.append(_risk_event(
                new_journey, decision, None, alert, evaluated_at))
            state.last_risk_transition_id = alert
        if decision.notify_kind == "COOLDOWN_REMINDER":
            alert = notify_mod.reminder_event_id(
                journey_id=journey.journey_id,
                current_risk_tier=_str(new_journey.risk_tier),
                last_risk_transition_id=state.last_risk_transition_id,
                reminder_due_at_utc=evaluated_at.isoformat())
            created.append(notify_mod.AlertEvent(
                event_id=notify_mod.event_id(
                    event_kind=notify_mod.EVENT_COOLDOWN_REMINDER,
                    alert_id=alert),
                event_kind=notify_mod.EVENT_COOLDOWN_REMINDER,
                journey_id=journey.journey_id, evaluation_id=decision.evaluation_id,
                alert_id=alert, risk_tier=_str(new_journey.risk_tier),
                presented_tier=_str(new_journey.presented_tier),
                confidence=_str(new_journey.data_confidence),
                reason_code="cooldown_reminder_same_tier",
                created_at_utc=evaluated_at,
                reminder_due_at_utc=evaluated_at))
        if decision.notify_kind == "CONFIDENCE_WARNING":
            obs_ids = tuple(ref for ref in (
                ev1.observation_id or ev1.prior_id,
                ev2.observation_id or ev2.prior_id) if ref)
            alert = notify_mod.confidence_event_id(
                journey_id=journey.journey_id,
                from_confidence=prev_confidence,
                to_confidence=_str(new_journey.data_confidence),
                reason_code="confidence_state_transition",
                observation_ids=obs_ids,
                policy_version=RISK_POLICY_VERSION)
            created.append(notify_mod.AlertEvent(
                event_id=notify_mod.event_id(
                    event_kind=notify_mod.EVENT_CONFIDENCE_WARNING,
                    alert_id=alert),
                event_kind=notify_mod.EVENT_CONFIDENCE_WARNING,
                journey_id=journey.journey_id, evaluation_id=decision.evaluation_id,
                alert_id=alert, risk_tier=_str(new_journey.risk_tier),
                presented_tier=_str(new_journey.presented_tier),
                confidence=_str(new_journey.data_confidence),
                reason_code="confidence_state_transition",
                created_at_utc=evaluated_at))
        for fact_id in decision.hard_fact_evidence_events:
            accepted = next(a for a in accepted_facts if a.hard_fact_id == fact_id)
            alert = hardfacts_mod.hard_fact_evidence_id(
                journey_id=journey.journey_id, fact_id=fact_id,
                normalized_reason=accepted.normalized_reason_code,
                policy_version=RISK_POLICY_VERSION)
            created.append(notify_mod.AlertEvent(
                event_id=notify_mod.event_id(
                    event_kind=notify_mod.EVENT_HARD_FACT_EVIDENCE,
                    alert_id=alert),
                event_kind=notify_mod.EVENT_HARD_FACT_EVIDENCE,
                journey_id=journey.journey_id, evaluation_id=decision.evaluation_id,
                alert_id=alert, risk_tier=_str(new_journey.risk_tier),
                presented_tier=_str(new_journey.presented_tier),
                confidence=_str(new_journey.data_confidence),
                reason_code="hard_fact_evidence_recorded",
                hard_fact_id=fact_id, created_at_utc=evaluated_at))
        notifying = [e for e in created
                     if e.event_kind != notify_mod.EVENT_HARD_FACT_EVIDENCE]
        if notifying:
            if missed_fact_id is not None and any(
                    e.event_kind == notify_mod.EVENT_LIFECYCLE_TRANSITION
                    for e in notifying):
                group_id = notify_mod.case9_group_id(
                    journey_id=journey.journey_id,
                    hard_fact_id=missed_fact_id)
            else:
                group_id = notify_mod.notification_group_id(
                    journey_id=journey.journey_id,
                    evaluation_id=decision.evaluation_id,
                    event_ids=tuple(e.event_id for e in notifying))
            group = notify_mod.NotificationGroup(
                group_id=group_id,
                journey_id=journey.journey_id,
                evaluation_id=decision.evaluation_id,
                member_event_ids=tuple(e.event_id for e in notifying),
                created_at_utc=evaluated_at)
            for event in notifying:
                outbox.put_event_if_absent(event)
            outbox.put_group_if_absent(group)
            created = [dataclasses.replace(e, group_id=group.group_id)
                       if e.event_kind != notify_mod.EVENT_HARD_FACT_EVIDENCE
                       else e for e in created]
        for event in created:
            if event.event_kind == notify_mod.EVENT_HARD_FACT_EVIDENCE:
                outbox.put_event_if_absent(event)

    # --- Messages. One passenger message per group for the Case 9 pair;
    # otherwise one per notifying event. ---
    message_events = [e for e in created
                      if e.event_kind != notify_mod.EVENT_HARD_FACT_EVIDENCE]
    if any(e.event_kind == notify_mod.EVENT_LIFECYCLE_TRANSITION
           for e in message_events):
        message_events = [e for e in message_events
                          if e.event_kind
                          == notify_mod.EVENT_LIFECYCLE_TRANSITION]
    messages = tuple(
        notify_mod.render_message(
            template=_template_for(event, new_journey),
            journey_id=journey.journey_id,
            transfer_station_code=journey.transfer_station_code,
            presented_tier=_str(new_journey.presented_tier),
            risk_tier=_str(new_journey.risk_tier),
            p_miss_raw=decision.p_miss_used,
            calibration_status=decision.calibration_status,
            zero_miss_bound=getattr(risk, "mc_upper_bound_95", None)
            if decision.p_miss_used == 0.0 else None,
            train1_delay_minutes=ev1.delay_mean_minutes,
            train1_provenance=ev1.provenance,
            train2_delay_minutes=ev2.delay_mean_minutes,
            train2_provenance=ev2.provenance,
            transfer_seconds=transfer_median_seconds,
            alternatives=(),
            hard_fact_source=getattr(
                next((a.evidence for a in accepted_facts
                      if a.hard_fact_id == event.hard_fact_id), None),
                "source_namespace", "") if event.hard_fact_id else "",
            hard_fact_time="",
            confidence=_str(new_journey.data_confidence),
            cutoff_seconds=journey.boarding_cutoff_seconds)
        for event in message_events)

    # --- Alternatives when the connection needs them. ---
    alternatives_result = None
    if new_journey.presented_tier in ("ACT_NOW", "MISSED"):
        ready_inputs = (ev1.delay_mean_minutes, ev1.delay_sigma_minutes)
        if (alternatives is not None and destination_station_code
                and journey.train1_scheduled_arrival is not None):
            p90 = (transfer_p90_seconds
                   if transfer_p90_seconds is not None
                   else float(config.transfer_fallback_p90_seconds))
            if ready_inputs[0] is None or ready_inputs[1] is None:
                # Unknown Train 1 delay is never treated as zero: no
                # late-side bound can be formed, so no candidate is
                # presented as feasible.
                alternatives_result = alt_mod.AlternativesResult(
                    usable=False, primary=None, safer=None,
                    ready_at_utc="",
                    reasons=("train1_delay_unknown_for_ready_time",))
            else:
                try:
                    ready_at = alt_mod.conservative_ready_at(
                        scheduled_arrival_1_utc=journey.train1_scheduled_arrival,
                        d1_mean_minutes=ready_inputs[0],
                        d1_sigma_minutes=ready_inputs[1],
                        transfer_p90_seconds=p90)
                except PolicyError as exc:
                    alternatives_result = alt_mod.AlternativesResult(
                        usable=False, primary=None, safer=None,
                        ready_at_utc="",
                        reasons=("ready_time_invalid", str(exc)))
                else:
                    alternatives_result = alt_mod.select_alternatives(
                        alternatives, transfer_station_code=journey.transfer_station_code,
                        destination_station_code=destination_station_code,
                        ready_at_utc=ready_at,
                        boarding_cutoff_seconds=journey.boarding_cutoff_seconds)

    return JourneyResult(journey=new_journey, decision=decision,
                         events=tuple(created), group=group,
                         messages=messages, alternatives=alternatives_result,
                         evaluated_input_hash=getattr(
                             risk, "evaluated_input_hash", "") or "")


def _risk_event(new_journey, decision, accepted, alert, evaluated_at):
    return notify_mod.AlertEvent(
        event_id=notify_mod.event_id(
            event_kind=notify_mod.EVENT_RISK_TRANSITION, alert_id=alert),
        event_kind=notify_mod.EVENT_RISK_TRANSITION,
        journey_id=new_journey.journey_id, evaluation_id=decision.evaluation_id,
        alert_id=alert, risk_tier=_str(new_journey.risk_tier),
        presented_tier=_str(new_journey.presented_tier),
        confidence=_str(new_journey.data_confidence),
        reason_code=(f"hard_fact_{accepted.normalized_reason_code.lower()}"
                     if accepted is not None else decision.transition_reason),
        hard_fact_id=accepted.hard_fact_id if accepted is not None else "",
        created_at_utc=evaluated_at)


def _lifecycle_event(new_journey, decision, accepted, evaluated_at, alert):
    return notify_mod.AlertEvent(
        event_id=notify_mod.event_id(
            event_kind=notify_mod.EVENT_LIFECYCLE_TRANSITION,
            alert_id=alert),
        event_kind=notify_mod.EVENT_LIFECYCLE_TRANSITION,
        journey_id=new_journey.journey_id, evaluation_id=decision.evaluation_id,
        alert_id=alert, risk_tier=_str(new_journey.risk_tier),
        presented_tier=_str(new_journey.presented_tier),
        confidence=_str(new_journey.data_confidence),
        reason_code="train2_already_departed_missed",
        hard_fact_id=accepted.hard_fact_id if accepted is not None else "",
        created_at_utc=evaluated_at)


def _template_for(event, journey):
    mapping = {
        notify_mod.EVENT_RISK_TRANSITION: event.risk_tier,
        notify_mod.EVENT_LIFECYCLE_TRANSITION: "MISSED",
        notify_mod.EVENT_COOLDOWN_REMINDER: event.risk_tier,
        notify_mod.EVENT_CONFIDENCE_WARNING: "NOT_SURE",
    }
    tier = mapping.get(event.event_kind, "FINE")
    if tier == "ACT_NOW" and event.hard_fact_id:
        return "HARD_FACT"
    return tier if tier in ("FINE", "WATCH", "ACT_NOW", "CLEARED",
                           "NOT_SURE", "MISSED") else "FINE"



