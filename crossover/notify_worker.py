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
    message = render_group_message(group, members)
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


def render_group_message(group: dict, members: list) -> dict:
    """Render one passenger message for a complete group.

    Lifecycle transitions dominate (the Case 9 pair renders as the
    single MISSED message); otherwise the group carries exactly one
    notifying event by construction.
    """
    kinds = [m.get("event_kind", "") for m in members]
    if notify_mod.EVENT_LIFECYCLE_TRANSITION in kinds:
        primary = next(m for m in members
                       if m.get("event_kind")
                       == notify_mod.EVENT_LIFECYCLE_TRANSITION)
    else:
        primary = members[0]
    subject = (f"CrossOver {primary.get('presented_tier', '')}: "
               f"{primary.get('journey_id', '')}".strip())
    body_lines = [
        f"Status: {primary.get('presented_tier', '')} "
        f"(risk {primary.get('risk_tier', '')}).",
        f"Reason: {primary.get('reason_code', '')}.",
        f"Confidence: {primary.get('confidence', '')}.",
        f"Group: {group.get('group_id', '')}.",
    ]
    return {"subject": subject, "body": "\n".join(body_lines)}
