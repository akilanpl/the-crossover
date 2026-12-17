"""Shared builders for Phase 2 offline tests (synthetic data only)."""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import domain as D
from crossover import timetable as T
from crossover.enums import ObservationQuality, Provenance, TrainState

DAY = dt.date(2026, 12, 17)
TZ = "Asia/Kolkata"


def utc(hour, minute=0, second=0, day=17):
    return dt.datetime(2026, 12, day, hour, minute, second,
                       tzinfo=dt.timezone.utc)


def run_id(number="90001", date=DAY, provider="RAILRADAR", operator="SYN"):
    return D.TrainRunId(provider_namespace=provider,
                        operator_namespace=operator,
                        train_number=str(number), service_date=date)


def raw_obs(**overrides):
    base = {
        "observation_id": "obs-1",
        "train_run_id": "RAILRADAR|SYN|90001|2026-12-17",
        "source": "RAILRADAR",
        "provenance": "LIVE",
        "status_raw": "running",
        "source_observed_at": "2026-12-17T05:20:00+00:00",
        "delay_minutes": 5,
        "station_code": "KPD",
        "station_sequence": 42,
    }
    base.update(overrides)
    return base


def corridor_snapshot(number="90001", snapshot_id="syn-test"):
    entries = [
        D.StationScheduleEntry(
            station_code="MAS", sequence=1, is_halt=True,
            scheduled_departure_utc=T.local_to_utc(DAY, "07:15", TZ, 1)),
        D.StationScheduleEntry(
            station_code="KPD", sequence=42, is_halt=True,
            scheduled_arrival_utc=T.local_to_utc(DAY, "08:43", TZ, 1),
            scheduled_departure_utc=T.local_to_utc(DAY, "08:45", TZ, 1)),
        D.StationScheduleEntry(
            station_code="CBE", sequence=88, is_halt=True,
            scheduled_arrival_utc=T.local_to_utc(DAY, "12:30", TZ, 1)),
    ]
    return D.ScheduleSnapshot(
        schedule_snapshot_id=snapshot_id, source_namespace="SYNTHETIC",
        captured_at=utc(0, 0), service_date=DAY, station_timezone=TZ,
        train_number=str(number), operator_namespace="SYN",
        entries=tuple(entries), provenance=Provenance.SIMULATED)
