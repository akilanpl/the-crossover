"""Logical notification events, immutable groups and messages (Phase 5).

No transport happens here: this module builds deterministic logical
events with stable identities, records them in an in-memory store with
conditional (idempotent) writes, and renders passenger-facing message
payloads from frozen templates. Phase 6 owns queues, workers, retries
and delivery.

Identity rules (frozen §7):

- Every logical event carries `alert_id` plus `idempotency_key`
  `SHA256(ENCODE("EVENT", event_kind, alert_id))`.
- RISK transitions use `SHA256(ENCODE("RISK", ...))` with
  PREDICTION/HARD_FACT trigger kinds; a new triggering evaluation or
  fact makes re-escalation distinct while exact replay is a no-op.
- LIFECYCLE, CONFIDENCE and REMINDER events use their own frozen
  formulas; the Case 9 MISSED group uses the frozen GROUP formula.
- NOT_SURE presentation and HARD_FACT_EVIDENCE follow their distinct
  event semantics (confidence warning vs audit-only, never delivered).
- Claim/acknowledgement operate at group level so a crash/retry cannot
  split a combined group into partially delivered duplicates.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover.domain import ensure_utc
from crossover.identity import (
    IDENTITY_SCHEMA_VERSION,
    POLICY_VERSION,
    PolicyError,
    encode_canonical,
    sha256_hex,
)

EVENT_RISK_TRANSITION = "RISK_TRANSITION"
EVENT_LIFECYCLE_TRANSITION = "LIFECYCLE_TRANSITION"
EVENT_COOLDOWN_REMINDER = "COOLDOWN_REMINDER"
EVENT_CONFIDENCE_WARNING = "CONFIDENCE_WARNING"
EVENT_HARD_FACT_EVIDENCE = "HARD_FACT_EVIDENCE"

TRIGGER_PREDICTION = "PREDICTION"
TRIGGER_HARD_FACT = "HARD_FACT"

STATUS_PENDING = "PENDING"
STATUS_PUBLISH_ACCEPTED = "PUBLISH_ACCEPTED"
STATUS_SUPERSEDED = "SUPERSEDED"

DELIVERY_PENDING = "PENDING_DELIVERY"
DELIVERY_SUPPRESSED = "SUPPRESSED"

GROUP_OPEN = "OPEN"
GROUP_CLAIMED = "CLAIMED"


def risk_transition_id(*, journey_id: str, from_tier: str, to_tier: str,
                       trigger_kind: str, trigger_id: str,
                       policy_version: str = POLICY_VERSION) -> str:
    """Frozen §7 risk transition identity (trigger-distinguished)."""
    return sha256_hex(encode_canonical(
        "RISK", IDENTITY_SCHEMA_VERSION, journey_id, from_tier, to_tier,
        trigger_kind, trigger_id, policy_version))


def lifecycle_event_id(*, journey_id: str, from_lifecycle: str,
                       to_lifecycle: str, trigger_kind: str, trigger_id: str,
                       policy_version: str = POLICY_VERSION) -> str:
    """Frozen §7 lifecycle event identity."""
    return sha256_hex(encode_canonical(
        "LIFECYCLE", IDENTITY_SCHEMA_VERSION, journey_id, from_lifecycle,
        to_lifecycle, trigger_kind, trigger_id, policy_version))


def confidence_event_id(*, journey_id: str, from_confidence: str,
                        to_confidence: str, reason_code: str,
                        observation_ids: tuple,
                        policy_version: str = POLICY_VERSION) -> str:
    """Frozen §7 confidence event identity (sorted unique observations)."""
    return sha256_hex(encode_canonical(
        "CONFIDENCE", IDENTITY_SCHEMA_VERSION, journey_id, from_confidence,
        to_confidence, reason_code, *sorted(set(observation_ids)),
        policy_version))


def reminder_event_id(*, journey_id: str, current_risk_tier: str,
                      last_risk_transition_id: str,
                      reminder_due_at_utc: str) -> str:
    """Frozen §7 same-tier reminder identity."""
    return sha256_hex(encode_canonical(
        "REMINDER", IDENTITY_SCHEMA_VERSION, journey_id, current_risk_tier,
        last_risk_transition_id, reminder_due_at_utc))


def event_id(*, event_kind: str, alert_id: str) -> str:
    """Frozen §7 idempotency key: SHA256(ENCODE("EVENT", kind, alert))."""
    return sha256_hex(encode_canonical("EVENT", event_kind, alert_id))


def case9_group_id(*, journey_id: str, hard_fact_id: str) -> str:
    """Frozen §7 Case 9 group: SHA256(ENCODE("GROUP", ..., "MISSED"))."""
    return sha256_hex(encode_canonical(
        "GROUP", IDENTITY_SCHEMA_VERSION, journey_id, hard_fact_id,
        "MISSED"))


def notification_group_id(*, journey_id: str, evaluation_id: str,
                          event_ids: tuple, policy_version: str = POLICY_VERSION) -> str:
    """Generalized group identity (Phase 5 extension; the frozen GROUP
    formula covers only the Case 9 MISSED group, used verbatim there)."""
    return sha256_hex(encode_canonical(
        "GROUP", IDENTITY_SCHEMA_VERSION, journey_id, evaluation_id,
        policy_version, *sorted(event_ids)))


@dataclasses.dataclass(frozen=True)
class AlertEvent:
    """One logical notification event (not a delivery attempt)."""

    event_id: str
    event_kind: str
    journey_id: str
    evaluation_id: str
    alert_id: str
    risk_tier: str
    presented_tier: str
    confidence: str
    reason_code: str
    hard_fact_id: str = ""
    group_id: str = ""
    status: str = STATUS_PENDING
    created_at_utc: dt.datetime | None = None
    reminder_due_at_utc: dt.datetime | None = None


@dataclasses.dataclass(frozen=True)
class NotificationGroup:
    """Immutable parent aggregate; claiming is group-level and atomic."""

    group_id: str
    journey_id: str
    evaluation_id: str
    member_event_ids: tuple
    status: str = GROUP_OPEN
    owner: str = ""
    created_at_utc: dt.datetime | None = None


class VersionConflict(Exception):
    pass


class DuplicateEvent(Exception):
    pass


@dataclasses.dataclass
class InMemoryOutbox:
    """Deterministic logical store. Conditional writes, no transport."""

    events: dict = dataclasses.field(default_factory=dict)
    groups: dict = dataclasses.field(default_factory=dict)

    def put_event_if_absent(self, event: AlertEvent) -> AlertEvent:
        existing = self.events.get(event.event_id)
        if existing is not None:
            if existing != event:
                raise DuplicateEvent(
                    f"event identity collision for {event.event_id}")
            return existing
        self.events[event.event_id] = event
        return event

    def put_group_if_absent(self, group: NotificationGroup) -> NotificationGroup:
        existing = self.groups.get(group.group_id)
        if existing is not None:
            if (existing.member_event_ids != group.member_event_ids
                    or existing.evaluation_id != group.evaluation_id):
                raise DuplicateEvent(
                    f"group identity collision for {group.group_id}")
            return existing
        for member in group.member_event_ids:
            if member not in self.events:
                raise PolicyError(f"group {group.group_id} references "
                                  f"unknown event {member}")
        self.groups[group.group_id] = group
        return group

    def claim_group(self, group_id: str, owner: str) -> NotificationGroup:
        group = self.groups.get(group_id)
        if group is None:
            raise PolicyError(f"unknown group {group_id}")
        if group.status != GROUP_OPEN:
            raise VersionConflict(f"group {group_id} is {group.status}")
        claimed = dataclasses.replace(group, status=GROUP_CLAIMED, owner=owner)
        self.groups[group_id] = claimed
        return claimed

    def ack_group(self, group_id: str, owner: str,
                  status: str = STATUS_PUBLISH_ACCEPTED) -> NotificationGroup:
        group = self.groups.get(group_id)
        if group is None:
            raise PolicyError(f"unknown group {group_id}")
        if group.status != GROUP_CLAIMED or group.owner != owner:
            raise VersionConflict(f"group {group_id} not claimed by {owner}")
        acked = dataclasses.replace(group, status=status)
        self.groups[group_id] = acked
        return acked


def render_message(*, template: str, journey_id: str,
                   transfer_station_code: str,
                   presented_tier: str, risk_tier: str,
                   p_miss_raw: float | None,
                   calibration_status: str,
                   zero_miss_bound: float | None = None,
                   train1_delay_minutes: float | None = None,
                   train1_provenance: str = "",
                   train2_delay_minutes: float | None = None,
                   train2_provenance: str = "",
                   transfer_seconds: float | None = None,
                   alternatives: tuple = (),
                   hard_fact_source: str = "",
                   hard_fact_time: str = "",
                   confidence: str = "",
                   freshness_note: str = "",
                   cutoff_seconds: int | None = None) -> dict:
    """Render a passenger-facing payload from frozen templates.

    Only supplied fields appear; unavailable values are omitted, never
    invented. Raw probability is always labelled uncalibrated, and a
    relevant zero-miss bound travels with it.
    """
    if template not in ("FINE", "WATCH", "ACT_NOW", "CLEARED", "NOT_SURE",
                        "HARD_FACT", "MISSED"):
        raise PolicyError(f"unknown message template {template!r}")
    headlines = {
        "FINE": "Your connection looks fine.",
        "WATCH": "Your connection is at risk. Watch for updates.",
        "ACT_NOW": "Act now: your connection will likely miss.",
        "CLEARED": "Good news: your connection is back on track.",
        "NOT_SURE": "We cannot assess your connection right now.",
        "HARD_FACT": "Confirmed service change affects your connection.",
        "MISSED": "Your connection was missed.",
    }
    lines = [headlines[template]]
    fields: dict = {
        "template": template,
        "journey_id": journey_id,
        "transfer_station_code": transfer_station_code,
        "presented_tier": presented_tier,
        "risk_tier": risk_tier,
        "calibration_status": calibration_status,
        "confidence": confidence,
    }
    if p_miss_raw is not None:
        fields["p_miss_raw"] = p_miss_raw
        fields["p_miss_note"] = ("estimated connection-miss probability "
                                 "(uncalibrated model output, not a measured rate)")
        if zero_miss_bound is not None and p_miss_raw == 0.0:
            fields["zero_miss_upper_bound_95"] = zero_miss_bound
            fields["zero_miss_note"] = ("0/2000 simulated misses does not prove "
                                        "zero risk; see the 95% upper bound")
    if train1_delay_minutes is not None:
        fields["train1_arrival_delay_minutes"] = train1_delay_minutes
    if train1_provenance:
        fields["train1_evidence_provenance"] = train1_provenance
    if train2_delay_minutes is not None:
        fields["train2_departure_delay_minutes"] = train2_delay_minutes
    if train2_provenance:
        fields["train2_evidence_provenance"] = train2_provenance
    if transfer_seconds is not None:
        fields["transfer_duration_seconds"] = transfer_seconds
    if cutoff_seconds is not None:
        fields["boarding_cutoff_seconds"] = cutoff_seconds
    if hard_fact_source:
        fields["hard_fact_source"] = hard_fact_source
    if hard_fact_time:
        fields["hard_fact_time"] = hard_fact_time
    if freshness_note:
        fields["freshness_note"] = freshness_note
    if alternatives:
        fields["alternatives"] = list(alternatives)
    if template == "NOT_SURE":
        lines.append("Live updates are unavailable and the remaining buffer "
                     "is thin, so no tier is shown.")
    if template == "ACT_NOW" and alternatives:
        lines.append(f"{len(alternatives)} alternative(s) listed below.")
    if template == "CLEARED":
        lines.append("Two consecutive checks came back below the clear threshold.")
    return {"headline": lines, "fields": fields}
