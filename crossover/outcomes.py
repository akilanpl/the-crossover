"""Phase 6 domain-level outcome recording (frozen Case 16).

Builds the smallest safe `JourneyOutcome` capability justified by the
frozen data contract: a pure function that records a *supplied* outcome
(actual Train 1 arrival / Train 2 departure evidence provided by the
caller) with explicit evidence source and provenance. It never infers
an outcome from delays, predictions, stale feeds or missing data, and
it performs no I/O, polling or provider access. Persistence remains the
caller's responsibility under the retention policy.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import enum

from crossover.enums import Provenance
from crossover.identity import (
    IDENTITY_SCHEMA_VERSION,
    PolicyError,
    encode_canonical,
    sha256_hex,
)

OUTCOME_TAG = "JOURNEY_OUTCOME_V1"


class ConnectionOutcome(str, enum.Enum):
    """Frozen outcome vocabulary (`data-contracts.md` JourneyOutcome)."""

    CONNECTION_MADE = "CONNECTION_MADE"
    CONNECTION_MISSED = "CONNECTION_MISSED"
    TRAIN1_FAILED = "TRAIN1_FAILED"
    TRAIN2_UNAVAILABLE = "TRAIN2_UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


@dataclasses.dataclass(frozen=True)
class JourneyOutcome:
    """Immutable recorded outcome for one journey (Case 16 LOGGED)."""

    outcome_id: str
    journey_id: str
    outcome: ConnectionOutcome
    actual_train1_arrival_utc: dt.datetime | None = None
    actual_train2_departure_utc: dt.datetime | None = None
    evidence_source: str = ""
    provenance: Provenance = Provenance.SIMULATED
    prediction_hashes: tuple = ()
    recorded_at: dt.datetime | None = None


def _utc(value: dt.datetime, name: str) -> dt.datetime:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise PolicyError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(dt.timezone.utc)


def outcome_id(*, journey_id: str, outcome: str,
               actual_train1_arrival_utc: dt.datetime | None,
               actual_train2_departure_utc: dt.datetime | None,
               evidence_source: str, provenance: str,
               recorded_at: dt.datetime) -> str:
    """Deterministic immutable outcome identity."""
    return sha256_hex(encode_canonical(
        OUTCOME_TAG, IDENTITY_SCHEMA_VERSION, journey_id, outcome,
        actual_train1_arrival_utc.isoformat()
        if actual_train1_arrival_utc is not None else "",
        actual_train2_departure_utc.isoformat()
        if actual_train2_departure_utc is not None else "",
        evidence_source, provenance, recorded_at.isoformat()))


def record_outcome(*, journey_id: str, outcome: ConnectionOutcome,
                   actual_train1_arrival_utc: dt.datetime | None = None,
                   actual_train2_departure_utc: dt.datetime | None = None,
                   evidence_source: str = "",
                   provenance: Provenance = Provenance.SIMULATED,
                   prediction_hashes: tuple = (),
                   recorded_at: dt.datetime | None = None) -> JourneyOutcome:
    """Record a caller-supplied journey outcome.

    The outcome value itself is supplied, never derived: MADE/MISSED
    require both actual instants, failure outcomes document which leg
    failed, and UNKNOWN explicitly records that the result is unknown.
    Raises PolicyError for missing source, bad provenance, naive
    timestamps, or MADE/MISSED without both actuals.
    """
    if not journey_id:
        raise PolicyError("journey_id must be non-empty")
    if not isinstance(outcome, ConnectionOutcome):
        raise PolicyError("outcome must be a ConnectionOutcome")
    if not evidence_source:
        raise PolicyError("evidence_source must be non-empty")
    if not isinstance(provenance, Provenance):
        raise PolicyError("provenance must be a Provenance")
    arrival = (_utc(actual_train1_arrival_utc, "actual_train1_arrival_utc")
               if actual_train1_arrival_utc is not None else None)
    departure = (_utc(actual_train2_departure_utc,
                      "actual_train2_departure_utc")
                 if actual_train2_departure_utc is not None else None)
    if outcome in (ConnectionOutcome.CONNECTION_MADE,
                   ConnectionOutcome.CONNECTION_MISSED):
        if arrival is None or departure is None:
            raise PolicyError(
                "CONNECTION_MADE/MISSED require both actual instants")
    recorded = (_utc(recorded_at, "recorded_at") if recorded_at is not None
                else dt.datetime.now(dt.timezone.utc))
    return JourneyOutcome(
        outcome_id=outcome_id(
            journey_id=journey_id, outcome=outcome.value,
            actual_train1_arrival_utc=arrival,
            actual_train2_departure_utc=departure,
            evidence_source=evidence_source,
            provenance=provenance.value, recorded_at=recorded),
        journey_id=journey_id, outcome=outcome,
        actual_train1_arrival_utc=arrival,
        actual_train2_departure_utc=departure,
        evidence_source=evidence_source, provenance=provenance,
        prediction_hashes=tuple(prediction_hashes), recorded_at=recorded)
