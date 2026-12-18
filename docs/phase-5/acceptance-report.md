# Phase 5 — Acceptance Report

## Build status

Implementation repaired in the working tree, uncommitted pending
independent verification. Full suite: **445/445** tests pass with
`/usr/bin/python3 -B -m unittest discover -s tests` (342-test Phase
4 baseline + 103 new: 27 policy, 23 hard-fact, 12 notify,
12 alternatives, 29 use-case/scenario).

## Repaired findings (independent verification H-1–H-3, M-1–M-3)

- H-1: dual-qualifying evaluations now start only the ACT streak
  (frozen §10); all §10 sequences re-verified by execution.
- H-2: probability events key on what caused the transition
  (`applied`), not mere fact presence; re-escalation with a seen
  fact emits event, group and message; replay stays a no-op.
- H-3: DEPARTED now enforces the frozen ready-time predicate;
  unproven or unevaluable predicates downgrade to ACT_NOW without
  the MISSED lifecycle; predicate outcomes are audited on the
  decision context.
- M-1: run-key equality is fail-closed, service-date postdating
  rejected, DEPARTED event station checked; scope flows from the
  journey into acceptance.
- M-2: unknown Train 1 delay never defaults to zero; ready-time
  math rejects missing inputs and the use case returns an explicit
  unavailable alternative result.
- M-3: the hard-fact lock is permanent for the journey — the frozen
  contract defines no revocation path and inventing one would weaken
  hard-fact integrity. Documented; regression proves probability
  cannot reverse it.

## Verified behaviours (preserved)

- Frozen thresholds, two-update confirmation, ACT precedence,
  hysteresis, 15-minute cooldown, duplicate-evaluation no-op.
- Frozen RISK/LIFECYCLE/CONFIDENCE/REMINDER/EVENT/GROUP identity
  formulas against the single `POLICY_V1`; six golden vectors pinned
  after independent recomputation.
- Usability with the frozen `TRAIN*_UNAVAILABLE` reason codes,
  null probability on unusable evaluations, and counter resets.
- Fresh-but-undistributable evidence → UNAVAILABLE (no zero
  inference); HIGH confidence requires LIVE evidence on both trains.
- Hard-fact vocabulary, corroboration, route proof, bypass/cooldown
  semantics, and audit-only evidence events.
- Conservative alternatives with timetable-only labelling and
  run-level deduplication.
- `NOT_CALIBRATED` probability presentation with zero-miss bound.
- Populated decision message context (lineage, config hash,
  predicate outcomes) instead of an empty field.

## Intentional limitations and deferrals

- Train 1 prior substitution denied by default per the catalogue;
  prior validation version and window are enforced whenever the
  mechanism is allowlisted in a future policy version.
- Plausibility jump/corroboration tolerances (90/15 min) are
  provisional; no verified provider semantics exist.
- Transfer-station/run/date scoping is enforced at acceptance, but
  the caller still selects and scopes the underlying observations.
- Calibration remains unavailable: no valid independent
  leakage-safe outcome set exists, so no calibrator was fitted.
- Phase 6 owns: outcome ingestion, deployed outbox transactions,
  transport/DLQ, API/auth, and the final demonstration.

## Verdict basis

`PHASE 5 REPAIR PASS`: all three HIGH findings are closed with
passing regressions, M-1/M-2 are safely resolved, M-3 is aligned
with the actual frozen semantics and documented, and every
applicable low-severity item is fixed or explicitly justified.
Formal acceptance awaits the separate independent verification
and its commit/push gate.
