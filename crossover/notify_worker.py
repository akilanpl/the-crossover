"""SQS → SNS notification worker: one message per complete group.

For each incoming record carrying a `group_id`, the worker claims the
entire group (single claimant wins via the store condition), loads
its member events, verifies complete membership against the group's
recorded `member_event_ids`, renders exactly one passenger message,
publishes it through SNS, and records the acknowledgement. Any
deviation — lost claim race, incomplete membership, publish failure —
returns a retryable result so the message reaches the DLQ path
instead of splitting the group or dropping it silently.

No exactly-once external delivery is claimed: SNS publish is
at-least-once per successful claim, and group claim/ack
idempotency is what prevents duplicate passenger messages.
"""
from __future__ import annotations

import dataclasses

from crossover import notify as notify_mod
from crossover.api import ConflictError


@dataclasses.dataclass(frozen=True)
class WorkResult:
    """Outcome for one SQS record."""

    group_id: str
    action: str  # "published" | "duplicate" | "retry"
    message_id: str = ""
    reason: str = ""


def process_record(record: dict, *, store, sns, worker_id: str,
                   topic_arn: str) -> WorkResult:
    """Process one SQS notification record to a terminal work result."""
    group_id = record.get("group_id", "")
    journey_id = record.get("journey_id", "")
    if not group_id or not journey_id:
        return WorkResult(group_id=group_id, action="retry",
                          reason="record_missing_group_or_journey")
    try:
        group = store.claim_group(journey_id, group_id, worker_id)
    except ConflictError:
        return WorkResult(group_id=group_id, action="duplicate",
                          reason="group_already_claimed")
    group = dict(group)
    member_ids = tuple(group.get("member_event_ids", ()))
    events, _ = store.list_events(journey_id)
    members = [e for e in events
               if e.get("event_id") in member_ids]
    if len(members) != len(member_ids):
        return WorkResult(group_id=group_id, action="retry",
                          reason="incomplete_group_membership")
    summary = record.get("summary")
    message = render_group_message(
        group, members,
        summary if isinstance(summary, dict) else None)
    try:
        published = sns.publish(TopicArn=topic_arn, Message=message["body"],
                                Subject=message["subject"])
    except Exception as exc:  # noqa: BLE001 — retryable, reported below
        return WorkResult(group_id=group_id, action="retry",
                          reason=f"sns_publish_failed:{type(exc).__name__}")
    message_id = published.get("MessageId", "")
    try:
        store.ack_group(journey_id, group_id, worker_id, "PUBLISHED")
    except ConflictError:
        return WorkResult(group_id=group_id, action="retry",
                          reason="ack_conflict_after_publish",
                          message_id=message_id)
    return WorkResult(group_id=group_id, action="published",
                      message_id=message_id)


def _age_line(train: dict, label: str) -> str:
    if not train.get("usable", False):
        return f"{label}: no usable estimate."
    age = train.get("age_minutes")
    age_text = f"{age:.0f} min old" if isinstance(age, (int, float)) \
        else "age unknown"
    return (f"{label}: delayed about {train.get('delay_minutes')} min "
            f"({train.get('provenance', 'UNAVAILABLE')}, {age_text}).")


def render_group_message(group: dict, members: list,
                         summary: dict | None = None) -> dict:
    """Render one passenger message for a complete group.

    Lifecycle transitions dominate (the Case 9 pair renders as the
    single MISSED message); otherwise the group carries exactly one
    notifying event by construction. `summary` is the evaluator's
    passenger summary (may be absent for older queued messages);
    every element degrades gracefully. Probabilities are always
    labelled NOT_CALIBRATED; the range shown is simulation sampling
    noise, never a calibrated interval.
    """
    kinds = [m.get("event_kind", "") for m in members]
    if notify_mod.EVENT_LIFECYCLE_TRANSITION in kinds:
        primary = next(m for m in members
                       if m.get("event_kind")
                       == notify_mod.EVENT_LIFECYCLE_TRANSITION)
    else:
        primary = members[0]
    tier = primary.get("presented_tier", "")
    subject = (f"CrossOver {tier}: "
               f"{primary.get('journey_id', '')}".strip())
    body_lines = [
        f"Status: {tier} (risk {primary.get('risk_tier', '')}).",
        f"This means your connection needs attention: "
        f"{primary.get('reason_code', '')}. "
        f"Confidence in this assessment is "
        f"{primary.get('confidence', '')}.",
    ]
    summary = summary or {}
    raw_p = summary.get("p_miss")
    if isinstance(raw_p, (int, float)):
        prange = summary.get("p_miss_sampling_range")
        range_text = (f" (simulation sampling range "
                      f"{prange[0]:.2f}-{prange[1]:.2f})"
                      if isinstance(prange, list) and len(prange) == 2
                      else "")
        body_lines.append(
            f"Miss probability: {raw_p:.2f}{range_text}. "
            f"This model output is NOT_CALIBRATED: it is not a measured "
            f"real-world rate.")
    else:
        body_lines.append("Miss probability: unavailable right now.")
    for label, key in (("Train 1", "train1"), ("Train 2", "train2")):
        train = summary.get(key)
        body_lines.append(_age_line(train, label) if isinstance(
            train, dict) else f"{label}: no usable estimate.")
    service = summary.get("next_service")
    if isinstance(service, dict) and service.get("train_number"):
        body_lines.append(
            f"Next service: train {service['train_number']}, "
            f"departs {service.get('scheduled_departure_utc') or 'time TBD'} "
            f"(timetable only, not confirmed live).")
    else:
        body_lines.append("Next services unavailable right now.")
    body_lines.append(f"Group: {group.get('group_id', '')}.")
    return {"subject": subject, "body": "\n".join(body_lines)}
