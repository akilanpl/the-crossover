"""Deterministic next-service alternatives (Phase 5).

Selects the earliest feasible onward service from the transfer station
(and optionally a safer later one) using caller-supplied timetable
candidates. Feasibility is timetable-only unless a candidate carries
its own validated delay evidence, in which case it is recorded as
metadata but never used to manufacture a calibrated P(make).

Never invents a train, time, platform or probability. The route and
stopping-pattern correctness of candidates is the timetable caller's
responsibility; the engine filters on station, destination and time
only, and says so.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

from crossover.domain import ensure_utc
from crossover.identity import PolicyError


@dataclasses.dataclass(frozen=True)
class ServiceCandidate:
    """One timetable service the caller offers as a fallback."""

    train_number: str
    train_run_id: str
    departure_station_code: str
    destination_station_code: str
    scheduled_departure_utc: dt.datetime
    scheduled_arrival_utc: dt.datetime | None
    route_snapshot_id: str = ""


@dataclasses.dataclass(frozen=True)
class AlternativeOption:
    kind: str  # PRIMARY or SAFER
    train_number: str
    train_run_id: str
    departure_station_code: str
    destination_station_code: str
    scheduled_departure_utc: dt.datetime
    scheduled_arrival_utc: dt.datetime | None
    passenger_ready_at_utc: str
    feasibility_basis: str = "TIMETABLE_ONLY"
    buffer_seconds: float = 0.0
    delay_evidence: str = ""


@dataclasses.dataclass(frozen=True)
class AlternativesResult:
    usable: bool
    primary: AlternativeOption | None
    safer: AlternativeOption | None
    ready_at_utc: str = ""
    reasons: tuple = ()


def conservative_ready_at(*, scheduled_arrival_1_utc: dt.datetime,
                          d1_mean_minutes: float | None,
                          d1_sigma_minutes: float | None,
                          transfer_p90_seconds: float | None) -> dt.datetime:
    """Conservative passenger-ready instant: late-side Train 1 arrival plus P90 transfer.

    Uses mean + 2σ floored at zero for Train 1 (documented, not fitted)
    and the transfer P90. All inputs recorded on the output by the caller.
    """
    a1 = ensure_utc(scheduled_arrival_1_utc, "scheduled_arrival_1_utc")
    if d1_mean_minutes is None or d1_sigma_minutes is None:
        # An unknown Train 1 delay is never treated as zero: without
        # a mean and sigma no late-side bound can be formed.
        raise PolicyError("ready-time requires Train 1 delay mean and sigma")
    mean = d1_mean_minutes
    sigma = d1_sigma_minutes if d1_sigma_minutes != 0 else 0.0
    if (isinstance(mean, bool) or isinstance(sigma, bool)
            or not isinstance(mean, (int, float))
            or not isinstance(sigma, (int, float))
            or not math.isfinite(float(mean)) or not math.isfinite(float(sigma))):
        raise PolicyError("ready-time inputs must be finite numbers")
    late = max(float(mean) + 2.0 * float(sigma), 0.0)
    transfer = float(transfer_p90_seconds or 0.0)
    if not math.isfinite(transfer) or transfer < 0:
        raise PolicyError("transfer P90 must be a finite non-negative number")
    return a1 + dt.timedelta(minutes=late, seconds=transfer)


def select_alternatives(candidates: list,
                        *, transfer_station_code: str,
                        destination_station_code: str,
                        ready_at_utc: dt.datetime,
                        boarding_cutoff_seconds: int) -> AlternativesResult:
    """Rank caller-supplied candidates by departure time and feasibility.

    A candidate is feasible when its scheduled departure is strictly
    after ready time plus the boarding cutoff, at the transfer station
    for the journey destination. Midnight rollover and timezones are
    handled on instants, never wall times.
    """
    if not transfer_station_code or not destination_station_code:
        raise PolicyError("alternative search requires transfer and destination stations")
    ready = ensure_utc(ready_at_utc, "ready_at_utc")
    if boarding_cutoff_seconds < 0:
        raise PolicyError("boarding cutoff must be non-negative")
    parsed: list = []
    for candidate in candidates:
        if candidate.departure_station_code != transfer_station_code:
            continue
        if candidate.destination_station_code != destination_station_code:
            continue
        departure = ensure_utc(candidate.scheduled_departure_utc,
                               "candidate_departure_utc")
        earliest = ready + dt.timedelta(seconds=boarding_cutoff_seconds)
        if departure <= earliest:
            continue
        parsed.append((departure, candidate))
    # Stable sort: earliest duplicate of a run wins regardless of input
    # order. One run departs once; repeats are timetable data errors,
    # never a second distinct service.
    parsed.sort(key=lambda item: item[0])
    feasible: list = []
    seen_runs: set = set()
    duplicates = 0
    for departure, candidate in parsed:
        if candidate.train_run_id in seen_runs:
            duplicates += 1
            continue
        seen_runs.add(candidate.train_run_id)
        feasible.append((departure, candidate))
    if not feasible:
        return AlternativesResult(
            usable=False, primary=None, safer=None,
            ready_at_utc=ready.isoformat(),
            reasons=("no_feasible_alternative",))

    def option(kind: str, departure: dt.datetime,
               candidate: ServiceCandidate) -> AlternativeOption:
        return AlternativeOption(
            kind=kind, train_number=candidate.train_number,
            train_run_id=candidate.train_run_id,
            departure_station_code=candidate.departure_station_code,
            destination_station_code=candidate.destination_station_code,
            scheduled_departure_utc=departure,
            scheduled_arrival_utc=(ensure_utc(candidate.scheduled_arrival_utc,
                                              "candidate_arrival_utc")
                                   if candidate.scheduled_arrival_utc is not None else None),
            passenger_ready_at_utc=ready.isoformat(),
            buffer_seconds=(departure - ready).total_seconds())

    primary = option("PRIMARY", *feasible[0])
    safer = option("SAFER", *feasible[1]) if len(feasible) > 1 else None
    return AlternativesResult(usable=True, primary=primary, safer=safer,
                              ready_at_utc=ready.isoformat(),
                              reasons=(("duplicate_candidates_ignored",)
                                       if duplicates else ()))
