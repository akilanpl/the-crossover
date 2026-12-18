"""Operator evidence-correction workflow (M-3 live-launch requirement).

The accepted backend holds a proven hard fact permanently: later
probability estimates can never clear it. That is safe against
flapping data but unsafe against a wrong fact (mis-scoped or
mistaken manual evidence) with no authorized way back.

This module adds the only sanctioned release path, without touching
frozen policy semantics:

- Only an identified operator (`operator_id` non-empty) may submit.
- The correction references the exact original `hard_fact_id`.
- It either retracts the fact (with a reason) or supersedes it with
  replacement evidence that passes the same acceptance rules as any
  new hard fact.
- The original record is never mutated; the correction is an
  immutable audit entry with a deterministic id.
- `active_facts()` filters a fact list through the ledger, so later
  evaluations exclude retracted/superseded facts and the journey can
  then move on fresh evidence.
- Probability-only evidence still cannot clear anything; without a
  correction record the lock behaves exactly as before.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover import hardfacts as hardfacts_mod
from crossover.identity import (
    IDENTITY_SCHEMA_VERSION,
    PolicyError,
    encode_canonical,
    sha256_hex,
)

CORRECTION_TAG = "HARD_FACT_CORRECTION_V1"


@dataclasses.dataclass(frozen=True)
class FactCorrection:
    """Immutable audit record of one operator correction."""

    correction_id: str
    hard_fact_id: str
    journey_id: str
    action: str  # "RETRACT" | "SUPERSEDE"
    operator_id: str
    reason: str
    replacement_fact_id: str = ""
    recorded_at: dt.datetime | None = None


@dataclasses.dataclass
class CorrectionLedger:
    """Which facts remain in force. Starts empty (nothing corrected)."""

    corrections: dict = dataclasses.field(default_factory=dict)

    def active_facts(self, facts: list) -> list:
        """Return only facts not retracted or superseded."""
        voided = {c.hard_fact_id for c in self.corrections.values()}
        return [f for f in facts if _fact_id(f) not in voided]

    def get(self, hard_fact_id: str):
        return self.corrections.get(hard_fact_id)


def _fact_id(fact) -> str:
    return getattr(fact, "hard_fact_id", "") or ""


def correction_id(*, hard_fact_id: str, journey_id: str, action: str,
                  operator_id: str, recorded_at: dt.datetime) -> str:
    """Deterministic correction identity."""
    return sha256_hex(encode_canonical(
        CORRECTION_TAG, IDENTITY_SCHEMA_VERSION, hard_fact_id,
        journey_id, action, operator_id, recorded_at.isoformat()))


def submit_correction(*, ledger: CorrectionLedger, hard_fact_id: str,
                      journey_id: str, action: str, operator_id: str,
                      reason: str, replacement=None,
                      expected_journey=None,
                      recorded_at: dt.datetime | None = None):
    """Record an operator correction after validating it.

    `replacement` (for SUPERSEDE) must be accepted hard-fact
    evidence for the same journey; it is re-validated here through
    the frozen acceptance path. Raises PolicyError for missing
    operator/reason, unknown action, duplicate correction, or an
    invalid replacement. Returns (correction, accepted_replacement).
    """
    if not operator_id:
        raise PolicyError("corrections require an operator_id")
    if not reason:
        raise PolicyError("corrections require a reason")
    if action not in ("RETRACT", "SUPERSEDE"):
        raise PolicyError("correction action must be RETRACT or SUPERSEDE")
    if not hard_fact_id or not journey_id:
        raise PolicyError("correction must reference a fact and journey")
    if hard_fact_id in ledger.corrections:
        raise PolicyError("fact already has a correction")
    accepted_replacement = None
    replacement_fact_id = ""
    if action == "SUPERSEDE":
        if replacement is None:
            raise PolicyError("SUPERSEDE requires replacement evidence")
        accepted_replacement = hardfacts_mod.accept(
            replacement,
            transfer_station_code=getattr(
                replacement, "transfer_station_code", ""),
            expected_train1_run_id=getattr(
                expected_journey, "train1_run_key", None),
            expected_train2_run_id=getattr(
                expected_journey, "train2_run_key", None),
            expected_service_date=getattr(
                expected_journey, "service_date", None),
            transfer_stop_sequence=getattr(
                replacement, "transfer_stop_sequence", None))
        replacement_fact_id = accepted_replacement.hard_fact_id
    if recorded_at is not None and (
            not isinstance(recorded_at, dt.datetime)
            or recorded_at.tzinfo is None):
        raise PolicyError("recorded_at must be timezone-aware")
    recorded = (recorded_at.astimezone(dt.timezone.utc)
                if recorded_at is not None
                else dt.datetime.now(dt.timezone.utc))
    correction = FactCorrection(
        correction_id=correction_id(
            hard_fact_id=hard_fact_id, journey_id=journey_id,
            action=action, operator_id=operator_id, recorded_at=recorded),
        hard_fact_id=hard_fact_id, journey_id=journey_id, action=action,
        operator_id=operator_id, reason=reason,
        replacement_fact_id=replacement_fact_id, recorded_at=recorded)
    ledger.corrections[hard_fact_id] = correction
    return correction, accepted_replacement
