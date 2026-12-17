# Phase 3 — Backtest Methodology

Version: `CHRONOLOGICAL_BACKTEST_V1`. Train-delay forecasting only.

## Splits

- Expanding window over service dates (`min_train_runs=20`,
  `test_window=7` on real data). Every test date strictly exceeds every
  train date in its split; profiles train on strictly prior runs only.
- One target per (train, service date): duplicate station visits fold to
  the earliest stop sequence; the fold count is reported (0 folds on both
  corridor cohorts — one KPD visit per run).
- Entire runs live on one side of every split; no run, station visit or
  profile aggregate crosses the cutoff. Cutoff dates and train/test date
  lists are stored per split.

## Methods compared

- `L0_SCHEDULE_BASELINE`: zero-delay timetable forecast.
- `PERSISTENCE_PROXY_FOR_L0`: previous completed run's same-event delay.
  Explicit proxy: live L0 needs prediction-time observations that history
  cannot reconstruct. It measures autocorrelation, not the live rule.
- `L1_HISTORICAL_EMPIRICAL_V1`: expanding-window empirical quantiles.
- `L2_FRESHNESS_ESTIMATOR_V1`: L1 quantiles with the persistence value
  as the live proxy, aged by the gap to the previous train date (gaps of
  days drive the freshness weight to ~0, so L2 converges to L1 here —
  the machinery, not an advantage, is what this demonstrates).

## Metrics (per split, per method, with n)

- MAE of the median forecast.
- Mean pinball loss at q10, q50, q90 (point forecasts score all three).
- q10–q90 interval coverage and mean interval width.
- `beaten_by`: which methods beat the schedule baseline MAE per split.

## Limitations stated up front

- Test windows hold 4–7 runs; coverage on such windows is descriptive.
- Intervals are wide (13–21 min); small-sample superiority is not a
  significance claim and no calibration is asserted.
- No passenger transfer times, no joint `P(miss)`, no L3 (gate fails).
