# Phase 3 — Acceptance Report

Date: 2026-12-17. Scope: train intelligence and forecasting on the
accepted Phase 2 core. No live provider calls, no AWS, no Phase 4+ work.

## Gate results

| Gate | Result | Evidence |
|---|---|---|
| 198 existing tests green | MET | Full suite run (see totals) |
| New Phase 3 tests pass | MET | 62 new tests: 18 quota-header, 16 history, 20 forecast, 8 backtest |
| L0 follows frozen selection rules | MET | Exact eligibility, no-zero, no-fallback, stale-exclusion tests |
| L1 empirical baseline with lineage | MET | Pinned-scope profiles, q10≤q50≤q90, support rule, real-data IDs recorded |
| L2 freshness estimator | MET | Weight equation, age-monotonic uncertainty, confidence caps tested |
| L3 correctly gated | MET | Disabled at 59/69 runs; 500-run + held-out-advantage rule documented |
| Chronological backtest, no leakage | MET | Run-grouped expanding splits, fold counting, leakage-audit tests |
| Quota reconciliation fail-closed | MET | Header validation, staleness, zero-balance, epoch, restart tests |
| Exceptions stay default-disabled | MET | Forecasts never wait on `exceptions`; NTES fallback documented |
| Retention/provenance intact | MET | Aggregates only; raw data git-ignored; Phase 1/2 evidence untouched |
| Security scans clean | MET | No network/cloud/key imports; no raw data in Git |

## Test totals

260 tests, OK (`python3 -B -m unittest discover -s tests`).

## Real-data evidence (locally reproduced, aggregates only)

- 12243/KPD arrival profile `hqp-4554332e9361e8f5` (n=59): q10/q50/q90 6/14/22.6.
- 12639/KPD departure profile `hqp-33c9ea289fc02abb` (n=69): q10/q50/q90 9/18/27.
- Backtest: L1 beats the schedule baseline on all 13 held-out splits;
  persistence competitive on some (autocorrelation noted, not hidden).
- Intervals wide (13–21 min), test windows tiny (4–7 runs): descriptive,
  not calibration.

## Remaining limitations

- Seasonal effects unmeasurable in a ~10-week window.
- L2's live-proxy convergence to L1 on multi-day gaps is documented, not
  a live-freshness proof.
- Train 2 has no ML model (per frozen spec, none required).
- Rights: bounded-experiment approval only; production retention,
  redistribution, commercial use and model release remain uncleared.
- External Phase 2 gates A–C carry forward unchanged.

## Verdict

Phase 3 implementation complete as an offline-tested increment with the
documented limitations. L3 stays gated; no Phase 4 work started.
