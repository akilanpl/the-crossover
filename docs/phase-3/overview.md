# Phase 3 — Train Intelligence & Forecasting: Overview

Offline intelligence layer on the accepted Phase 2 core. No live provider
calls, no AWS, no Phase 4 transfer distributions or joint Monte Carlo.

## New modules (`crossover/`)

| Module | Responsibility |
|---|---|
| `quota_headers.py` | Provider response-header parsing, timestamped snapshot ledger, fail-closed pre-poll gate, epoch tracking, restart recovery |
| `history.py` | Approved-dataset adapter: reported-only selection per train/station/event, exclusion accounting, manifest verification; Parquet via lazily-imported pyarrow only |
| `profiles.py` | Empirical delay profiles: scope identity, linear-interpolation quantiles, support rule (q10/q90 need n≥5), reproducible profile IDs |
| `forecast.py` | L0 carry-forward (exact frozen rules), L1 empirical baseline (`L1_HISTORICAL_EMPIRICAL_V1`, the versioned Train 1 method the frozen spec requires), Train 2 live baseline + validated prior, L2 freshness estimator (`L2_FRESHNESS_ESTIMATOR_V1`), frozen L3 inverse-CDF reconstruction, L3 gate |
| `backtest.py` | Expanding-window chronological backtest with run-grouped splits, leakage audit, MAE/pinball/coverage/width |

## Method versions

- `TRAIN1_L0_CARRY_FORWARD_NORMAL`, `TRAIN2_LIVE_CARRY_FORWARD_NORMAL` (frozen).
- `L1_HISTORICAL_EMPIRICAL_V1` (new; authorizes Train 1 historical-prior use per the frozen spec's "later versioned model method" clause).
- `L2_FRESHNESS_ESTIMATOR_V1` (new, implementation-owned; equations in `profile-methodology.md`).
- `QUANTILE_LINEAR_INTERPOLATION_V1`, `HISTORICAL_QUANTILE_PROFILE_V1`,
  `HISTORY_ADAPTER_V1`, `CHRONOLOGICAL_BACKTEST_V1`,
  `QUOTA_HEADER_RECONCILIATION_V1`, `PROVIDER_QUOTA_SNAPSHOT_V1`.

## L3 status

Disabled: 59/69 independent runs are below the 500-run gate and no
held-out advantage exists. `l3_gate_status` records the reason and the
minimum evidence needed. No ML dependencies added.

## Key evidence

- Corridor L1 profiles from the pinned dataset: 12243/KPD arrival
  q10/q50/q90 = 6/14/22.6 (n=59, `hqp-4554332e9361e8f5`); 12639/KPD
  departure = 9/18/27 (n=69, `hqp-33c9ea289fc02abb`). See
  `backtest-results.md`.
- Expanding-window backtest: L1 beats the schedule baseline on every
  held-out split for both trains; persistence is competitive on some
  splits (expected autocorrelation). Intervals are wide and test windows
  tiny — reported, not overclaimed.

## Boundaries kept

- Exception capability stays default-disabled; forecasts never wait on
  `exceptions`. Passengers needing exceptional-change confirmation are
  directed to NTES and station announcements (see `overview.md`
  exception section in acceptance report and `data-provenance.md`).
- Raw dataset rows never leave `local-data/`; only aggregates committed.
- Train 2 stays anchored to the live departure signal; history fills only
  the documented prior role.
