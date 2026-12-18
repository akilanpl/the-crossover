"""Phase 6 journey registration: PENDING_VALIDATION -> ACTIVE | INVALID.

Uses the accepted Phase 2 deterministic timetable engine to enforce
the frozen data-contract lifecycle rule: successful route/schedule
validation moves a journey to ACTIVE; an invalid route/order or
impossible scheduled connection moves it to INVALID and monitoring
never starts. Only PENDING_VALIDATION journeys are eligible; every
other state passes through unchanged, and terminal states stay
terminal.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover import timetable as timetable_mod
from crossover.domain import Journey, ScheduleSnapshot
from crossover.enums import LifecycleStatus
from crossover.identity import PolicyError


@dataclasses.dataclass(frozen=True)
class RegistrationResult:
    """Outcome of one deterministic registration attempt."""

    journey: Journey
    registered: bool
    reason: str


def register_journey(journey: Journey, *,
                     train1_snapshot: ScheduleSnapshot,
                     train2_snapshot: ScheduleSnapshot,
                     transfer_station_code: str,
                     boarding_cutoff_seconds: int) -> RegistrationResult:
    """Validate route/schedule and move PENDING_VALIDATION journeys.

    Raises PolicyError for caller errors (wrong journey state is
    returned unchanged, not raised; malformed snapshots raise from
    the timetable engine).
    """
    if journey.lifecycle_status != LifecycleStatus.PENDING_VALIDATION:
        return RegistrationResult(journey=journey, registered=False,
                                  reason="journey_not_pending_validation")
    if not transfer_station_code:
        raise PolicyError("transfer station code must be non-empty")
    if boarding_cutoff_seconds is None or not isinstance(
            boarding_cutoff_seconds, int) or isinstance(
            boarding_cutoff_seconds, bool) or boarding_cutoff_seconds < 0:
        raise PolicyError("boarding cutoff must be a non-negative integer")

    ok1, reason1 = timetable_mod.validate_transfer_stop(
        train1_snapshot, transfer_station_code)
    if not ok1:
        invalid = dataclasses.replace(
            journey, lifecycle_status=LifecycleStatus.INVALID,
            updated_at=dt.datetime.now(dt.timezone.utc))
        return RegistrationResult(journey=invalid, registered=False,
                                  reason=f"train1_{reason1}")
    ok2, reason2 = timetable_mod.validate_transfer_stop(
        train2_snapshot, transfer_station_code)
    if not ok2:
        invalid = dataclasses.replace(
            journey, lifecycle_status=LifecycleStatus.INVALID,
            updated_at=dt.datetime.now(dt.timezone.utc))
        return RegistrationResult(journey=invalid, registered=False,
                                  reason=f"train2_{reason2}")

    arrival = journey.train1_scheduled_arrival
    departure = journey.train2_scheduled_departure
    if arrival is None or departure is None:
        invalid = dataclasses.replace(
            journey, lifecycle_status=LifecycleStatus.INVALID,
            updated_at=dt.datetime.now(dt.timezone.utc))
        return RegistrationResult(journey=invalid, registered=False,
                                  reason="missing_scheduled_connection")
    validity = timetable_mod.validate_connection(
        arrival, departure,
        boarding_cutoff_seconds=boarding_cutoff_seconds)
    if not validity.valid:
        invalid = dataclasses.replace(
            journey, lifecycle_status=LifecycleStatus.INVALID,
            updated_at=dt.datetime.now(dt.timezone.utc))
        return RegistrationResult(journey=invalid, registered=False,
                                  reason=f"schedule_{validity.reason}")
    active = dataclasses.replace(
        journey, lifecycle_status=LifecycleStatus.ACTIVE,
        schedule_snapshot_id=train1_snapshot.schedule_snapshot_id,
        updated_at=dt.datetime.now(dt.timezone.utc))
    return RegistrationResult(journey=active, registered=True, reason="ok")
