"""Accepted hard-fact evidence and identities (Phase 5).

Implements the frozen vocabulary and identity rules from alert-policy §5.
A hard fact bypasses probability confirmation ONLY when it is accepted
and correctly scoped:

- Never inferred from a delay value, stale feed, missing exception
  field or missing observation alone. The disabled provider exceptions
  feed is never a source.
- Manual verification (official NTES information or station
  announcements) is accepted with source, event station, evidence time
  and verification provenance recorded, and must be corroborated.
- Platform changes are never hard facts.

Identity station is always the Journey's canonical transfer station;
the actual event station is separate audit evidence.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover.identity import IDENTITY_SCHEMA_VERSION, PolicyError, encode_canonical, sha256_hex

HARD_FACT_TAG = "HARD_FACT"
HARD_FACT_EVIDENCE_TAG = "HARD_FACT_EVIDENCE"

VALID_PAIRS = {
    ("TRAIN1", "CANCELLED"): "TRAIN1_CANNOT_REACH_TRANSFER",
    ("TRAIN1", "DIVERTED"): "TRAIN1_CANNOT_REACH_TRANSFER",
    ("TRAIN1", "SHORT_TERMINATED_BEFORE_TRANSFER"): "TRAIN1_CANNOT_REACH_TRANSFER",
    ("TRAIN1", "TRANSFER_STOP_SKIPPED"): "TRAIN1_CANNOT_REACH_TRANSFER",
    ("TRAIN2", "CANCELLED"): "TRAIN2_UNAVAILABLE_AT_TRANSFER",
    ("TRAIN2", "DIVERTED"): "TRAIN2_UNAVAILABLE_AT_TRANSFER",
    ("TRAIN2", "SHORT_TERMINATED_BEFORE_TRANSFER"): "TRAIN2_UNAVAILABLE_AT_TRANSFER",
    ("TRAIN2", "TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE"): "TRAIN2_UNAVAILABLE_AT_TRANSFER",
    ("TRAIN2", "TRANSFER_STOP_SKIPPED"): "TRAIN2_UNAVAILABLE_AT_TRANSFER",
    ("TRAIN2", "DEPARTED_TRANSFER_STATION"): "TRAIN2_ALREADY_DEPARTED",
}

# Namespaces accepted as hard-fact sources. Provider exception feeds are
# deliberately absent: that integration is disabled pending verification.
APPROVED_SOURCES = frozenset({
    "MANUAL_NTES",
    "MANUAL_STATION_ANNOUNCEMENT",
    "LIVE_OBSERVATION",
})


@dataclasses.dataclass(frozen=True)
class HardFactEvidence:
    """One candidate hard fact presented for acceptance."""

    train_role: str
    operational_event_type: str
    train_run_id: str
    journey_id: str
    transfer_station_code: str
    source_namespace: str
    source_fact_key: str
    source_observed_at_utc: dt.datetime | None = None
    event_station_code: str = ""
    termination_station_code: str = ""
    termination_station_sequence: int | None = None
    transfer_stop_sequence: int | None = None
    route_serves_transfer: bool | None = None
    booked_leg_requires_downstream: bool = False
    actual_departure_at_utc: dt.datetime | None = None
    corroborated: bool = False
    verification_provenance: str = ""


@dataclasses.dataclass(frozen=True)
class AcceptedHardFact:
    """An accepted fact with stable identity and normalized reason."""

    evidence: HardFactEvidence
    normalized_reason_code: str
    hard_fact_id: str


def hard_fact_id(evidence: HardFactEvidence, normalized_reason: str) -> str:
    observed = (evidence.source_observed_at_utc.isoformat()
                if evidence.source_observed_at_utc is not None else "")
    return sha256_hex(encode_canonical(
        HARD_FACT_TAG, IDENTITY_SCHEMA_VERSION, evidence.journey_id,
        evidence.train_run_id, evidence.train_role,
        evidence.source_fact_key, normalized_reason,
        evidence.transfer_station_code, evidence.operational_event_type,
        observed))


def hard_fact_evidence_id(*, journey_id: str, fact_id: str,
                          normalized_reason: str,
                          policy_version: str) -> str:
    return sha256_hex(encode_canonical(
        HARD_FACT_EVIDENCE_TAG, IDENTITY_SCHEMA_VERSION, journey_id,
        fact_id, normalized_reason, policy_version))


def validate_pair(train_role: str, event_type: str) -> str:
    try:
        return VALID_PAIRS[(train_role, event_type)]
    except KeyError as exc:
        raise PolicyError(
            f"invalid hard-fact pair {(train_role, event_type)!r}") from exc


def accept(evidence: HardFactEvidence, *, transfer_station_code: str,
           expected_train1_run_id: str | None = None,
           expected_train2_run_id: str | None = None,
           expected_service_date=None,
           transfer_stop_sequence: int | None = None) -> AcceptedHardFact:
    """Accept candidate evidence or raise PolicyError with the reason.

    Acceptance checks, in order: vocabulary, source, corroboration,
    identity station, train-run/service-date scope, then per-type
    route/schedule proof. Rejected evidence is never a hard fact;
    callers retain it as non-hard operational evidence. Scope is
    fail-closed: a missing expected or actual run identity rejects
    the fact rather than assuming the station match is sufficient.
    """
    reason = validate_pair(evidence.train_role, evidence.operational_event_type)
    if evidence.source_namespace not in APPROVED_SOURCES:
        raise PolicyError(
            f"hard-fact source {evidence.source_namespace!r} is not approved")
    if not evidence.corroborated:
        raise PolicyError("hard fact requires corroborated evidence")
    if not evidence.source_fact_key:
        raise PolicyError("hard fact requires a stable source fact key")
    if (evidence.transfer_station_code != transfer_station_code
            or not evidence.transfer_station_code):
        raise PolicyError("hard-fact identity station must equal the "
                          "Journey transfer station")
    expected_run = (expected_train1_run_id
                    if evidence.train_role == "TRAIN1"
                    else expected_train2_run_id)
    if not expected_run or not evidence.train_run_id:
        raise PolicyError("hard fact requires expected and actual "
                          "train-run scope")
    if evidence.train_run_id != expected_run:
        raise PolicyError("hard-fact train run does not match the "
                          "journey leg")
    if (expected_service_date is not None
            and evidence.source_observed_at_utc is not None
            and evidence.source_observed_at_utc.date() > expected_service_date):
        # Advance notice is permitted; evidence postdating the service
        # date belongs to another service or is erroneous.
        raise PolicyError("hard-fact evidence postdates the journey "
                          "service date")
    seq = (transfer_stop_sequence if transfer_stop_sequence is not None
           else evidence.transfer_stop_sequence)
    kind = evidence.operational_event_type
    if kind in ("DIVERTED", "TRANSFER_STOP_SKIPPED"):
        if kind == "DIVERTED":
            if evidence.route_serves_transfer is not False:
                raise PolicyError("diversion is hard only when accepted "
                                  "effective-route evidence proves the "
                                  "transfer is no longer served")
        else:
            if not evidence.event_station_code:
                raise PolicyError("skipped-stop fact requires the marked station")
            if evidence.event_station_code != transfer_station_code:
                raise PolicyError("skipped-stop fact must mark the transfer stop")
    if kind == "SHORT_TERMINATED_BEFORE_TRANSFER":
        if evidence.termination_station_sequence is None or seq is None:
            raise PolicyError("short-termination fact requires termination "
                              "and transfer stop sequences")
        if not evidence.termination_station_sequence < seq:
            raise PolicyError("short termination must be strictly upstream "
                              "of the transfer stop")
    if kind == "TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE":
        if evidence.train_role != "TRAIN2":
            raise PolicyError("terminal-at-transfer applies to Train 2 only")
        if evidence.termination_station_sequence is None or seq is None:
            raise PolicyError("terminal fact requires termination and "
                              "transfer stop sequences")
        if evidence.termination_station_sequence != seq:
            raise PolicyError("terminal fact requires the last served stop "
                              "to equal the transfer station")
        if not evidence.booked_leg_requires_downstream:
            raise PolicyError("terminal fact requires proof the booked leg "
                              "needs a downstream stop")
    if kind == "DEPARTED_TRANSFER_STATION":
        if evidence.actual_departure_at_utc is None:
            raise PolicyError("already-departed fact requires the actual "
                              "departure instant")
        if (evidence.event_station_code
                and evidence.event_station_code != transfer_station_code):
            raise PolicyError("already-departed fact must mark the "
                              "transfer station")
    return AcceptedHardFact(
        evidence=evidence, normalized_reason_code=reason,
        hard_fact_id=hard_fact_id(evidence, reason))
