# Phase 4 — Train-Delay Sampling Adapters

`crossover/risk.py::select_sampler`. Adapters consume Phase 3
`DelayEstimate` values without changing their semantics. An unusable,
stale, mismatched or out-of-scope estimate never becomes a zero-delay
substitute: the evaluation returns unusable with explicit reasons.

## Selection order

1. **Quantile path** (`QUANTILE_INTERPOLATION`) — when finite ordered
   q10/q50/q90 are present. Samples via the frozen
   `PIECEWISE_LINEAR_Q10_Q50_Q90_WITH_LINEAR_TAIL_EXTRAPOLATION_V1`
   reconstruction (the same method Phase 3 uses for L3 consumption).
   This is the adapter for L1 empirical quantile estimates. Negative
   draws are valid (early running) and never clipped. Non-finite or
   unordered quantiles are rejected (unordered inputs are already
   refused by the `DelayEstimate` constructor).
2. **Gaussian path** (`NORMAL`) — when a finite mean and finite
   non-negative sigma exist but no quantiles do. Samples via the
   Gaussian inverse-CDF. This is a documented approximation, not a
   fitted model: symmetric tails are assumed. This is the adapter for
   L0 carry-forward estimates and validated Train 2 priors. Sigma 0 is
   an exact constant (deterministic tests use this).
3. **Paired path** (`PAIRED_EMPIRICAL`, opt-in) — uniform draw over an
   audited same-date (D1, D2) pair list. See `dependence-audit.md`.

## Scope guards

The caller declares the expected `(train_role, event)` slot
(`TRAIN1`/`ARRIVAL`, `TRAIN2`/`DEPARTURE`). A role/event mismatch, a
missing estimate, a missing mean/sigma, or a missing quantile set each
produce an unavailable adapter with a named reason

What the engine does NOT validate: train number, namespaced run
identity, service date, transfer station and stop sequence. A
`DelayEstimate` carries only lineage pointers (`observation_id`,
`profile_id`); it has no run/date/station fields to check. Before
invoking the engine, the caller must verify both estimates against the
intended connection legs — train number, run identity, service date,
transfer station, event type (arrival for Train 1, departure for
Train 2), applicable stop sequence, role/provenance, and freshness and
quality eligibility under the Phase 3 contract. The engine's role/event
check and hashed lineage do not independently establish any of the
above; wrong-leg inputs compute the wrong connection's risk without
warning. See `scenario-mapping.md` for the frozen-scenario coverage.
(`train_role_event_mismatch`, `no_usable_delay_mean`, …). Train 2 is
never fed an arrival signal and Train 1 never a departure signal.

## Confidence consequences

Quantile inputs preserve empirical tail shape but inherit the
small-sample limits of their profile (59/69 corridor runs) and the
unvalidated linear tail extrapolation. Gaussian inputs add symmetric-
tail and shape assumptions on top of the estimate's own uncertainty.
Neither adapter calibrates or validates the underlying distribution;
both record family, method, profile/observation IDs, provenance and
confidence on every output for downstream audit.
