# Phase 3 — Backtest Results (locally reproduced aggregates)

Source: pinned `2026-10-10_` revision `6a0c2617…`; 59 reported 12243/KPD
arrivals, 69 reported 12639/KPD departures. Full per-split tables live in
the git-ignored local run (`local-data/dataset-candidate/phase3/`);
only aggregates are recorded here. No raw rows published.

## Corridor L1 profiles

- 12243/KPD/ARRIVAL (`hqp-4554332e9361e8f5`, n=59, 1 excluded unreported):
  q10/q50/q90 = 6 / 14 / 22.6, mean 14.6, min 2, max 42.
- 12639/KPD/DEPARTURE (`hqp-33c9ea289fc02abb`, n=69, 0 excluded):
  q10/q50/q90 = 9 / 18 / 27, mean 18.7, min 4, max 52.

## 12243 arrival — 6 expanding splits (train 20→55, test 7/7/7/7/7/4)

| Split | L0 MAE | Persist MAE | L1 MAE | L1 cover | L1 width |
|---|---|---|---|---|---|
| 0 | 13.57 | 7.57 | 2.57 | 1.00 | 14.8 |
| 1 | 14.29 | 5.00 | 5.00 | 0.86 | 13.4 |
| 2 | 19.14 | 7.43 | 7.29 | 0.71 | 13.7 |
| 3 | 15.29 | 2.57 | 3.14 | 1.00 | 21.0 |
| 4 | 18.86 | 4.14 | 4.86 | 0.71 | 15.4 |
| 5 | 12.75 | 12.25 | 2.25 | 1.00 | 17.8 |

L1 beats the schedule baseline on all 6 splits; persistence wins split 3
and split 4 on MAE (day-to-day autocorrelation is real).

## 12639 departure — 7 expanding splits (train 20→62, test 7 each)

| Split | L0 MAE | Persist MAE | L1 MAE | L1 cover | L1 width |
|---|---|---|---|---|---|
| 0 | 17.14 | 4.43 | 6.36 | 0.86 | 18.6 |
| 1 | 19.29 | 5.57 | 5.43 | 0.71 | 17.8 |
| 2 | 16.29 | 3.43 | 3.29 | 1.00 | 19.0 |
| 3 | 22.71 | 9.29 | 8.86 | 0.86 | 19.0 |
| 4 | 23.29 | 5.29 | 7.79 | 1.00 | 19.0 |
| 5 | 25.43 | 4.43 | 8.43 | 0.71 | 18.6 |
| 6 | 17.00 | 11.00 | 2.43 | 1.00 | 18.0 |

L1 beats the schedule baseline on all 7 splits; persistence wins splits
0, 3, 4, 5 on MAE. L2 converges to L1 here (multi-day gaps drive the
freshness weight to ~0), as documented.

## Reading the results honestly

- Directional: empirical history beats assuming on-time, for both trains,
  on every held-out split. That supports L1 as the corridor baseline.
- Small samples: 4–7 test runs per split; coverage 0.71–1.00 on such
  windows is descriptive, not a calibration claim.
- Intervals are wide (13–21 min): honest uncertainty for a first
  baseline, not precision.
- Persistence competitiveness confirms short-term autocorrelation worth
  modelling in Phase 4+, not a reason to skip history.
- L3 remains gated: 59/69 runs ≪ 500-run minimum, no held-out advantage
  demonstrated for any high-capacity model.
