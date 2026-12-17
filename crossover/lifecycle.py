"""Deterministic lifecycle state machines (frozen v0.8 semantics).

Train operational state, journey lifecycle, risk and confidence are kept
separate. Missing or stale evidence never erases a confirmed hard state:
terminal states are sticky and every transition is explicit.
"""
from __future__ import annotations

import dataclasses

from crossover.domain import Clock, Journey, utcnow
from crossover.enums import (
    TERMINAL_LIFECYCLE_STATES,
    TERMINAL_TRAIN_STATES,
    LifecycleStatus,
    TrainState,
)


@dataclasses.dataclass(frozen=True)
class Transition:
    changed: bool
    reason: str
    from_state: str = ""
    to_state: str = ""


def apply_train_status(current: TrainState, observed: TrainState,
                       delay_minutes: float | None = None) -> Transition:
    """Fold one normalized live status into train operational state.

    Terminal states (cancelled/diverted/short-terminated) never leave.
    UNKNOWN observations never move state. A positive delay while running
    reads as DELAYED; zero/negative/unknown delay keeps RUNNING.
    """
    if current in TERMINAL_TRAIN_STATES:
        return Transition(False, "terminal_state_sticky", current.value, current.value)
    if observed == TrainState.UNKNOWN:
        return Transition(False, "unknown_observation_ignored",
                          current.value, current.value)
    target = observed
    if observed == TrainState.RUNNING and delay_minutes is not None and delay_minutes > 0:
        target = TrainState.DELAYED
    if observed == TrainState.DELAYED and not (delay_minutes is not None and delay_minutes > 0):
        target = TrainState.RUNNING
    if target == current:
        return Transition(False, "duplicate", current.value, current.value)
    if current == TrainState.NOT_STARTED and target not in (
            TrainState.RUNNING, TrainState.DELAYED, TrainState.CANCELLED,
            TrainState.DIVERTED, TrainState.UNKNOWN):
        return Transition(False, "invalid_from_not_started",
                          current.value, target.value)
    return Transition(True, "status_update", current.value, target.value)


def validate_registration(order_ok: bool, buffer_ok: bool) -> Transition:
    """Map route/schedule validation onto the registration outcome."""
    if order_ok and buffer_ok:
        return Transition(True, "registration_valid", "PENDING_VALIDATION", "ACTIVE")
    return Transition(True, "registration_invalid", "PENDING_VALIDATION", "INVALID")


def activate_journey(journey: Journey, *, order_ok: bool, buffer_ok: bool,
                     expected_version: int, clock: Clock | None = None) -> Transition:
    """Move PENDING_VALIDATION to ACTIVE or INVALID with version check."""
    if journey.lifecycle_status != LifecycleStatus.PENDING_VALIDATION:
        return Transition(False, "not_pending",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    if journey.state_version != expected_version:
        return Transition(False, "version_conflict",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    outcome = validate_registration(order_ok, buffer_ok)
    journey.lifecycle_status = LifecycleStatus(outcome.to_state)
    journey.state_version += 1
    journey.updated_at = clock.now() if clock is not None else utcnow()
    return outcome


def cancel_journey(journey: Journey, *, expected_version: int,
                   clock: Clock | None = None) -> Transition:
    """User-requested deactivation; terminal states stay put."""
    if journey.lifecycle_status in TERMINAL_LIFECYCLE_STATES:
        return Transition(False, "terminal_lifecycle_sticky",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    if journey.state_version != expected_version:
        return Transition(False, "version_conflict",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    previous = journey.lifecycle_status
    journey.lifecycle_status = LifecycleStatus.CANCELLED
    journey.state_version += 1
    journey.updated_at = clock.now() if clock is not None else utcnow()
    return Transition(True, "user_cancelled", previous.value, "CANCELLED")


def record_journey_outcome(journey: Journey, outcome: LifecycleStatus, *,
                           expected_version: int,
                           clock: Clock | None = None) -> Transition:
    """Close an ACTIVE journey as MISSED or COMPLETED from outcome evidence."""
    if outcome not in (LifecycleStatus.MISSED, LifecycleStatus.COMPLETED):
        return Transition(False, "not_an_outcome",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    if journey.lifecycle_status in TERMINAL_LIFECYCLE_STATES:
        return Transition(False, "terminal_lifecycle_sticky",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    if journey.lifecycle_status != LifecycleStatus.ACTIVE:
        return Transition(False, "journey_not_active",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    if journey.state_version != expected_version:
        return Transition(False, "version_conflict",
                          journey.lifecycle_status.value, journey.lifecycle_status.value)
    previous = journey.lifecycle_status
    journey.lifecycle_status = outcome
    journey.state_version += 1
    journey.updated_at = clock.now() if clock is not None else utcnow()
    return Transition(True, "outcome_recorded", previous.value, outcome.value)
