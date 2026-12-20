# Sweep reliability on the synthetic corridor (SIMULATED, not calibration)

Status: **REPLAY-COUNTERFACTUAL / SIMULATED**. Measurement only: no
calibrator fitted, nothing promoted, P(miss) stays NOT_CALIBRATED.
`fit_platt` refuses SIMULATED labels outright (tested); that refusal is
unchanged.

Method: per-run final P(miss) from the L2 policy replay at buffer 30
(fixed assumed 8-minute transfer, 120 s cutoff, BALANCED thresholds),
scored against the delay-based miss labels with `calibration.brier_score`
and `calibration.reliability_table`. Splits are time-ordered
(val 2025-08, test 2025-11–2026-02).

| Split | Runs | Usable | Misses | Brier |
|---|---:|---:|---:|---:|
| val | 91 | 91 | 3 | 0.0200 |
| test | 116 | 116 | 17 | 0.0635 |

Test-split reliability (5 bins):

| Forecast bin | Mean forecast | Empirical rate | Count |
|---|---:|---:|---:|
| 0.0–0.2 | 0.028 | 0.033 | 90 |
| 0.2–0.4 | 0.272 | 0.125 | 8 |
| 0.4–0.6 | 0.568 | 0.500 | 4 |
| 0.6–0.8 | 0.764 | 1.000 | 1 |
| 0.8–1.0 | 0.971 | 0.769 | 13 |

Reading: the low bin is well populated and close; every upper bin holds at
most 13 runs, so no calibration claim follows — several bins contain a
single-digit count and the top bin over-forecasts (0.97 vs 0.77). This table
describes replay self-consistency on fabricated labels, not predictive
calibration. Genuine outcome labels remain the blocker (see
`docs/calibration/report.md`).
