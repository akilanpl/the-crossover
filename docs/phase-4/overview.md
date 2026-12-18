# Phase 4 — Passenger Transfer-Time Modelling and Joint Monte Carlo Connection Risk

## Scope

Phase 4 combines train-level intelligence (Phase 3) with a passenger
transfer-time distribution to estimate P(miss) by joint Monte Carlo
simulation. It owns the transfer distribution, the delay sampling
adapters, the Monte Carlo engine, provenance/confidence reporting and
an auditable replay. It does NOT own alert policy, thresholds,
notifications, alternatives or application integration (Phase 5/6).

## Architecture

Pure domain engine, no AWS/HTTP/scheduler/persistence dependencies:

- `crossover/transfer.py` — LogNormal transfer-time distribution from
  station/platform/familiarity/extra-time inputs (`TRANSFER_PROFILE_V1`).
- `crossover/risk.py` — sampling adapters plus the Monte Carlo engine
  (`JOINT_MONTE_CARLO_P_MISS_V1`, default 2000 draws, minimum 1600 valid).
- `tests/test_transfer.py`, `tests/test_risk.py` — 39 offline tests.
- `docs/phase-4/` — this documentation set.

Phase 3 outputs are consumed read-only through `DelayEstimate`.
Phase 3 equations, profiles, aggregates and L3 gating are unchanged.

## Input contract (frozen)

- `A1_sched`, `D2_sched`: scheduled transfer-station instants (UTC).
- `D1`: sampled Train 1 arrival delay; `D2`: sampled Train 2 departure delay.
- `T_transfer`: sampled passenger transfer duration (strictly positive).
- `C_board`: boarding cutoff, default 180 s (configurable assumption).
- Miss rule (strict): `A1_sched + D1 + T_transfer > D2_sched + D2 - C_board`.
- `P(miss) = missed_samples / valid_samples`, bounded to [0, 1].

## Key design decisions

- Transfer durations are LogNormal with an explicit versioned
  assumption table; unknown platforms widen sigma, never silently equal.
- Train 1 quantile inputs sample via the frozen piecewise-linear
  reconstruction; mean/sigma inputs sample via a documented Gaussian
  approximation; paired same-date sampling is opt-in (`PAIRED_EMPIRICAL`).
- Initial dependence is `INDEPENDENT` (frozen default). A 59-pair local
  audit shows same-day correlation (r≈0.62) but the sample is small and
  unvalidated, so paired sampling stays opt-in, not the default.
- Overall confidence caps at DEGRADED in V1 because transfer parameters
  are unmeasured assumptions (Phase 6 work). Transfer outputs are
  ESTIMATED/SIMULATED, never historical or calibrated.
- The corridor replay yields P(miss) ≈ 0 under all transfer variants:
  the 52-minute scheduled buffer dominates every uncertainty source.
  That is arithmetic, not calibration.

## Caller contract (precondition, not validated by the engine)

Before invoking the engine, the caller must verify both estimates
against the intended connection legs: train number, namespaced run
identity, service date, transfer station, event type, applicable stop
sequence, role/provenance, and freshness/quality eligibility under the
Phase 3 contract. The engine checks only the `(train_role, event)` slot
and usability; lineage hashes aid audit but do not establish run, date
or station correctness. See `sampling-adapters.md` and
`scenario-mapping.md`.

## Documents

- `transfer-design.md` — distribution, inputs, parameter table, lineage.
- `sampling-adapters.md` — adapter choice per Phase 3 estimate type.
- `monte-carlo-method.md` — equation, boundary, validity, error, hash.
- `dependence-audit.md` — paired-date evidence and mode decision.
- `corridor-replay.md` — worked KPD example (aggregates only).
- `scenario-mapping.md` — frozen Phase 0 case coverage and deferrals.
- `acceptance-report.md` — gates, test evidence, verdict.
