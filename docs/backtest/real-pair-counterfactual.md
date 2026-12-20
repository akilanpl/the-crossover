# Real-pair counterfactual (REPLAY-COUNTERFACTUAL, not validation)

Status: **REPLAY-COUNTERFACTUAL on real delays** under a fixed assumed
20-minute transfer and 180 s cutoff. 59 corridor days (12243→12639 via KPD)
from the audited local dataset. No model was trained or tuned here.

Method: `alert_backtest.sweep` with counterfactual buffers. Each day's Train 2
scheduled departure is shifted to the stated buffer while real delays are
kept; the "model" column is the sweep's built-in Gaussian carry-forward
estimate (day-actual mean, fixed spread — neither L1 nor L2), confirmed
through two same-evidence evaluations mirroring the two-update rule. Miss
labels use actual instants only, so they are buffer-independent.

| Buffer | Misses | Model alerts (FP) | Model FA/journey | Naive alerts |
|---|---:|---:|---:|---:|
| 15 | 0 | 11 | 0.186 | 59 |
| 20 | 0 | 4 | 0.068 | 59 |
| 25 | 0 | 0 | 0.000 | 54 |
| 30 | 0 | 0 | 0.000 | 45 |
| 40 | 0 | 0 | 0.000 | 7 |
| 52 | 0 | 0 | 0.000 | 1 |

Precision is 0.0 (no true positives possible) and recall is n/a wherever
misses are zero; Brier falls from 0.0626 at buffer 15 to ~0 at buffer 52.

## Why every buffer shows zero misses

A miss needs (Train 1 delay − Train 2 delay) > buffer − 20 − 3 minutes. The
largest observed gap in the 59 audited days is 10.0 min, while even the
tightest counterfactual buffer needs more than that against these actuals —
and at the real scheduled buffer of 52 min, 29 min of gap would be needed.
The corridor's actuals never came close, so there is nothing for
precision/recall to measure: this table bounds false-alarm behaviour only.
L1/L2 per-stop replay is not run for the real pair (no per-stop real
observation stream exists in this harness), and with zero misses it could
not yield precision/recall either.

Reproduce: `load_days` + `sweep` in `crossover/alert_backtest.py` with the
`real` pair entry from `crossover/config.py`.
