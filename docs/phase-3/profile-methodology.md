# Phase 3 — Profile & Estimator Methodology

## Empirical profiles (`profiles.py`)

- Scope: train number, operator/provider namespace, station, stop
  sequence, event (`ARRIVAL`/`DEPARTURE`), service-date range, dataset
  revision, transform version. Out-of-scope samples raise; only reported
  samples enter.
- Quantiles use linear interpolation between sorted order statistics
  (`QUANTILE_LINEAR_INTERPOLATION_V1`, numpy-`linear` equivalent).
- Support: means/medians need n≥1; q10/q90 need n≥5
  (`MIN_SUPPORT_QUANTILES`). Below support, counts persist but quantiles
  are null and L1 falls back explicitly.
- Identity: `hqp-<sha16>` over the canonical scope plus n and quantiles;
  identical inputs reproduce identical IDs.

## L0 (frozen rules, `forecast.py`)

- Train 1: newest ACCEPTED fresh (age ≤ 25 min) observation for the exact
  run with stop sequence at or below the transfer stop; direct transfer
  evidence is a LIVE mean, upstream carry-forward is ESTIMATED. Missing
  delay, stale evidence, wrong run, downstream station or non-accepted
  quality → `TRAIN1_ARRIVAL_DELAY_UNAVAILABLE`. No zero, no older
  fallback, no cross-run borrowing. Sigma is the validated residual
  profile std, else `TRAIN1_BASELINE_SIGMA_MINUTES=10` (provisional).
- Train 2: same selection on the departure signal; sigma follows
  `sqrt(3² + (4·hours_until_departure)²)` with the growth term floored at
  zero once scheduled departure has passed.

## L1 (`L1_HISTORICAL_EMPIRICAL_V1`)

- The later versioned Train 1 model method the frozen spec requires
  before any Train 1 historical prior may be used (recorded here, with
  scope, lineage, validation window and DEGRADED confidence cap).
- Train 1: in-support profile quantiles as the arrival distribution;
  q10 ≤ q50 ≤ q90 and finiteness enforced, never repaired.
- Train 2: stays anchored to the live departure baseline. History fills
  only the validated-prior role: ESTIMATED mean, DEGRADED cap, explicit
  validity window; a prior never silently replaces a fresh live mean and
  is not used to reshape live variance in this version.

## L2 (`L2_FRESHNESS_ESTIMATOR_V1`, implementation-owned)

For one selected live estimate (mean mₗ, sigma σₗ, age a minutes) and an
optional prior (median mₚ, sigma σₚ):

- Freshness weight `w = exp(−a / 25)`.
- Posterior mean `w·mₗ + (1−w)·mₚ`; posterior variance
  `w²·σₗ² + (1−w)²·σₚ² + (4·a/60)²`.
- Prior-only when live is unusable; UNAVAILABLE when both are missing.
- Confidence never improves as the selected live evidence ages: HIGH
  only for fresh source-timed live blends (w ≥ 0.8), else DEGRADED.
  Predictive sigma is NOT guaranteed monotonic in age — under the
  implemented blend it can narrow as weight shifts from a wider live
  estimate toward a tighter historical prior (demonstrated on the
  corridor cohorts: L2 sigma falls as age rises from 0 to 25 minutes).
  Sigma alone must never be read as a freshness signal, and this
  historical backtest does not prove live-freshness calibration.
- Trains stay independent: the function is called once per train/event.

## L3 (gated)

`l3_gate_status` requires ≥500 independent runs plus a leakage-safe
held-out win over L0/L1. Corridor scale (59/69) fails the first clause,
so L3 is disabled with reason `insufficient_independent_runs`. The frozen
inverse-CDF reconstruction is implemented for deterministic quantile
consumption but claims no tail calibration.
