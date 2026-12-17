# Phase 3 — Data Provenance

## Approved source

- Dataset: `pjay-in/indian-railways-delays`
  (https://huggingface.co/datasets/pjay-in/indian-railways-delays),
  publisher Priyanshu Jain (`pjay-in`).
- Configuration: `2026-10-10_` ONLY. The older `2025-02-08_2026-02-07`
  configuration is excluded entirely (unstated upstream source); the
  Parquet reader refuses any path resembling it.
- Pinned revision: `6a0c261774b710db3fe2287701ccfce67466f54f`, verified
  against `local-data/dataset-candidate/dataset-manifest.json` (66 files,
  105,213,798 bytes, checksums reconciled, row counts match the audit:
  10,690,951 rows; 8,975 KPD; 60/60 for 12243; 69/69 for 12639).
- Declared licence: CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/).
  Attribution and revision travel with every profile scope.

## Rights limitation (explicit)

The publisher's authority to license NTES/CRIS-derived records is NOT
independently confirmed. Owner approval covers bounded local experiment
only: profile construction, empirical forecasting and backtesting on the
pinned configuration. It does NOT create upstream rights or legal
clearance for production retention, redistribution, commercial use or
model release. Raw files stay in git-ignored storage; no raw rows are
committed, copied to AWS/production storage, or used for production ML.

## Transformation rules (auditable)

- Reported actuals (`*_reported is True`) are the only training targets.
- Estimated and missing actuals are excluded with counts; never zeroed.
- Train 1 consumes the arrival signal, Train 2 the departure signal;
  never interchanged, never pooled.
- Records key on (train run, station, stop sequence); repeated station
  visits stay distinct; backtest targets fold to the earliest visit with
  the fold count reported.
- Signed delays preserved (early running valid); delay arithmetic
  verified on the corridor (0 mismatches).
- Dataset quirks carried forward: `run_quality` exceeds 1.0 on 0.06% of
  rows; no halt flag exists (halt never inferred).
- Pipeline identifiers: adapter `HISTORY_ADAPTER_V1`, profiles
  `HISTORICAL_QUANTILE_PROFILE_V1` with quantile method
  `QUANTILE_LINEAR_INTERPOLATION_V1`, backtest
  `CHRONOLOGICAL_BACKTEST_V1`, quota reconciliation
  `QUOTA_HEADER_RECONCILIATION_V1`.
