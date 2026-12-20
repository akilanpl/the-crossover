# SIMULATED model ladder (synthetic stress test, not validation)

Status: SIMULATED synthetic stress test. Buckets fitted on the sim
train split (support 0-2: 780, 3-5: 1151, 6-10: 1965, 11+: 425;
zero fallbacks). L1 aggregates are train-split empirics (q10/q50/q90
= -2/4/23, n=425). Full numbers: `sim_model_ladder.json`.

## MAE by stops remaining (test split; val behaves the same)

| r | L0 | L1 | L2 | L2b | persistence |
|---|---:|---:|---:|---:|---:|
| 8 | 10.18 | 12.92 | 10.73 | 10.05 | 18.40 |
| 5 | 7.07 | 14.03 | 8.30 | 7.07 | 18.40 |
| 3 | 4.83 | 12.44 | 5.61 | 4.83 | 18.40 |
| 1 | 2.23 | 13.68 | 3.47 | 2.23 | 18.40 |

## 80% interval coverage / mean width (test)

| r | L1 cov/w | L2 cov/w (normal approx) | L2b cov/w |
|---|---:|---:|---:|
| 8 | 0.66 / 25.0 | 0.55 / 13.8 | 0.69 / 21.0 |
| 5 | 0.61 / 25.0 | 0.74 / 14.7 | 0.72 / 13.0 |
| 3 | 0.67 / 25.0 | 0.84 / 15.2 | 0.80 / 13.0 |
| 1 | 0.65 / 25.0 | 0.92 / 13.9 | 0.87 / 6.0 |

## Gate result: PASS (on synthetic data)

L2b beats L1 and persistence on test MAE at all four horizons, so
the L3-style gate passes. Plainly stated limits: L2b MAE is
essentially L0's (bucket-median change ≈ 0, as expected); its win
is the interval (narrower than L1 at equal-or-better coverage on
val, narrower everywhere on test except r=8). The test split is
fog-heavier by design and L1's static train quantiles degrade
there (coverage 0.61–0.67). A model fitted to the same process
family looking good here is expected — this is a stress test of
the machinery, not evidence about real trains.
