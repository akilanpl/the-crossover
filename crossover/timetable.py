"""Deterministic railway engine: timetables, routes, slack, cutoffs.

Pure functions over frozen value objects. No probabilities, no forecasting,
no transfer distributions in this phase.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
from zoneinfo import ZoneInfo

from crossover.domain import (
    DEFAULT_BOARDING_CUTOFF_SECONDS,
    ScheduleSnapshot,
    StationScheduleEntry,
    ensure_utc,
)


@dataclasses.dataclass(frozen=True)
class ConnectionValidity:
    valid: bool
    reason: str
    slack_seconds: float | None = None
    usable_buffer_seconds: float | None = None


def local_to_utc(service_date: dt.date, hhmm: str, timezone_name: str,
                 day_offset: int = 1) -> dt.datetime:
    """Build a UTC instant from a local HH:MM, IANA zone and day offset.

    Day offset 1 is the service date itself; 2 is the following local day
    (overnight services).
    """
    hour, _, minute = hhmm.partition(":")
    zone = ZoneInfo(timezone_name)
    day = service_date + dt.timedelta(days=max(1, day_offset) - 1)
    local = dt.datetime(day.year, day.month, day.day, int(hour), int(minute or 0),
                        tzinfo=zone)
    return local.astimezone(dt.timezone.utc)


def validate_transfer_stop(snapshot: ScheduleSnapshot,
                           station_code: str) -> tuple[bool, str]:
    """Confirm the transfer station is a halting stop on this route."""
    entry = snapshot.find_station(station_code)
    if entry is None:
        return False, "transfer_station_not_on_route"
    if not entry.is_halt:
        return False, "transfer_station_not_a_halt"
    return True, "ok"


def validate_connection(train1_arrival_utc: dt.datetime,
                        train2_departure_utc: dt.datetime,
                        boarding_cutoff_seconds: int = DEFAULT_BOARDING_CUTOFF_SECONDS
                        ) -> ConnectionValidity:
    """Check scheduled event order and a boardable buffer.

    A connection is possible only when Train 1 arrives before Train 2
    departs with strictly more than the boarding cutoff between them.
    """
    arrival = ensure_utc(train1_arrival_utc, "train1_arrival_utc")
    departure = ensure_utc(train2_departure_utc, "train2_departure_utc")
    slack = (departure - arrival).total_seconds()
    if slack <= 0:
        return ConnectionValidity(False, "arrival_not_before_departure", slack, None)
    usable = slack - boarding_cutoff_seconds
    if usable <= 0:
        return ConnectionValidity(False, "insufficient_buffer_for_boarding",
                                  slack, usable)
    return ConnectionValidity(True, "ok", slack, usable)


def scheduled_slack_seconds(train1_arrival_utc: dt.datetime,
                            train2_departure_utc: dt.datetime) -> float:
    return (ensure_utc(train2_departure_utc, "train2_departure_utc")
            - ensure_utc(train1_arrival_utc, "train1_arrival_utc")).total_seconds()


def stop_order_ok(snapshot: ScheduleSnapshot, from_code: str,
                  to_code: str) -> tuple[bool, str]:
    """Confirm travel direction along the route order."""
    from_index = snapshot.transfer_index(from_code)
    to_index = snapshot.transfer_index(to_code)
    if from_index is None or to_index is None:
        return False, "station_not_on_route"
    if from_index >= to_index:
        return False, "wrong_station_order"
    return True, "ok"


def overnight_span_days(snapshot: ScheduleSnapshot) -> int:
    """Count distinct local service days touched by this route."""
    days = {e.arrival_day_offset for e in snapshot.entries}
    days |= {e.departure_day_offset for e in snapshot.entries}
    return len(days)


def entry_by_sequence(snapshot: ScheduleSnapshot,
                      sequence: int) -> StationScheduleEntry | None:
    for entry in snapshot.entries:
        if entry.sequence == sequence:
            return entry
    return None
