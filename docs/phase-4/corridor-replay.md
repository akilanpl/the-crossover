# Phase 4 — Corridor Replay (KPD, 12243 → 12639)

Worked replay using only verified fixtures. All transfer durations are
configuration assumptions (SIMULATED/ESTIMATED), never measurements.
P(miss) values are arithmetic consequences of the inputs, not
calibrated predictions of real passenger outcomes.

## Fixed inputs

- Schedule: Train 1 KPD arrival 08:43 IST, Train 2 KPD departure
  09:35 IST on 2026-12-17 (52-minute buffer, Phase 1 evidence).
- Train 1: L1 empirical arrival profile `hqp-4554332e9361e8f5`
  (n=59, q10/q50/q90 6/14/22.6) via QUANTILE_INTERPOLATION.
- Train 2: validated-prior departure stats (mean 18.7, σ 8.32,
  n=69) via NORMAL approximation, ESTIMATED/DEGRADED.
- Cutoff: 180 s. Draws: 2000, seed 20261217, INDEPENDENT.

## Results by transfer assumption

| Familiarity | Extra time | Platform | T mean (s) | P(miss) | Missed |
|---|---|---|---|---|---|
| FIRST_TIME | yes | 1 → 1 (known same) | 750 | 0.0000 | 0/2000 |
| FIRST_TIME | no | 1 → 1 (known same) | 450 | 0.0000 | 0/2000 |
| REGULAR | no | 1 → 1 (known same) | 240 | 0.0000 | 0/2000 |
| FIRST_TIME | yes | unknown | 900 | 0.0005 | 1/2000 |

Overall confidence DEGRADED in all runs (assumption-based transfer);
MC standard error 0.0000–0.0005.

## Reading

The 52-minute scheduled buffer dominates every uncertainty source:
both delay distributions and the widest transfer assumption together
still leave P(miss) at essentially zero. This says the corridor, as
scheduled, is robust — not that the transfer model is validated.
Dependence mode changes nothing here (see `dependence-audit.md`).
Tighter hypothetical buffers raise P(miss) monotonically in Train 1
delay and transfer duration and lower it in Train 2 delay, as the
direction tests pin down.
