# ADR-005 — Operator Evidence Correction for Hard Facts

Status: accepted (implementation: `crossover/corrections.py`).

## Context

Phase 5 verification accepted the M-3 permanent hard-fact lock: once
a proven hard fact sets `ACT_NOW`, later probability estimates can
never clear it. That is correct against flapping data but unsafe
against a wrong fact — a mis-scoped or mistaken manual NTES/station
report — with no authorized way back before live passenger service.

## Decision

Exactly one release path exists, and it is evidence, never
probability:

1. Only an identified operator (`operator_id` non-empty) may submit
   a correction; anonymous and probability-only releases are
   rejected.
2. The correction references the exact original `hard_fact_id` and
   carries a reason.
3. `RETRACT` voids the fact; `SUPERSEDE` replaces it with evidence
   that passes the frozen `hardfacts.accept()` path unchanged.
4. The original record is never mutated; the correction is an
   immutable, deterministically identified audit entry.
5. `CorrectionLedger.active_facts()` filters later evaluations, so
   the journey moves on fresh evidence after correction.
6. Duplicate corrections for the same fact are rejected.

## Consequences

- The lock still holds by default; probability-only evidence still
  cannot clear anything (existing tests unchanged).
- Live launch requires an operator identity/authorization story in
  the application layer; the API maps corrections to an authorized
  operator endpoint (future: operator role claim).
- Corrections themselves are audit data and must be retained with
  the same provenance discipline as facts.
