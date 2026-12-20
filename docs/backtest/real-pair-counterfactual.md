# Real-pair counterfactual (REPLAY-COUNTERFACTUAL, not validation)

Status: **REPLAY-COUNTERFACTUAL on real delays** under a fixed assumed
20-minute transfer and 180 s cutoff. 59 audited corridor days
(12243→12639 via KPD). Labels are counterfactual: Train 2's scheduled
departure is shifted to `T1 sched arrival + buffer` with its real delay
preserved, i.e. miss ⟺ (T1 delay − T2 delay) > buffer − 20 − 3. Buffers
below transfer + cutoff (23 min) are DEGENERATE — even on-time trains miss —
and are excluded from precision/recall tables.

## Full-sweep misses (59 days, swept labels)

| Buffer | Misses | Degenerate |
|---|---:|:---:|
| 25 | 9 | no |
| 30 | 4 | no |
| 35 | 0 | no |
| 40 | 0 | no |
| 52 | 0 | no |

Gap context: distribution over the 59 days (min −19.0, q10 −12.0,
q50 −5.0, q90 5.2, max 10.0) against required gaps of 2 / 7 / 12 / 17 / 29
min. Only buffers 25 and 30 admit counterfactual misses.

## Second-half scoring (30 days, 2026-11-12–2026-12-16; first half context)

L1 = audited corridor profiles (T1 arrival q10/q50/q90 6/14/22.6, n=59;
T2 departure 9/18/27, n=69) with REPLAY provenance. L2 = freshness blend at
the age-0 boundary (at-transfer observation, weight 1 on the live day-actual
with σ=5.0), so it equals the live estimate by construction — a boundary
reference, not a mid-journey forecast. Naive = single-threshold on the
Train 1 delay (pre-existing definition, unchanged).

| Buffer | Method | Misses | Alerts | Precision | Recall | FA/journey | Brier |
|---|:---|---:|---:|:---:|:---:|:---:|:---:|
| 25 | L1 | 4 | 0 | — | 0.000 | 0.000 | 0.1294 |
| 25 | L2@age0 | 4 | 0 | — | 0.000 | 0.000 | 0.1278 |
| 25 | naive | 4 | 29 | 0.138 | 1.000 | 0.833 | — |
| 30 | L1 | 2 | 0 | — | 0.000 | 0.000 | 0.0661 |
| 30 | L2@age0 | 2 | 0 | — | 0.000 | 0.000 | 0.0658 |
| 30 | naive | 2 | 27 | 0.074 | 1.000 | 0.833 | — |
| 35–52 | all | 0 | ≤17/5/1 (naive only) | — | — | — | ~0 |

Reading: the profile-based methods are conservative on real data — they
never reach the 0.30 Watch threshold even on the 4 counterfactual-miss days
(recall 0, zero false alarms). The naive rule catches every miss (recall 1)
at the cost of 25–29 false alarms per 30 journeys. No threshold was tuned;
no calibration is claimed. The zero recall is explained by the assumption
gap: labels demand a fixed 20 min transfer + 180 s cutoff (23 min), while
the engine's LogNormal transfer distribution has median 5.0 min (q10 2.3,
q90 10.9) — engine p on the miss days is 0.095–0.261, below 0.30, and would
need a gap of 11.4/16.4 min at buffers 25/30.

Reproduce: `load_days` + `sweep` in `crossover/alert_backtest.py` with the
`real` pair entry from `crossover/config.py` (sweep uses buffered labels;
`evaluate_day(..., estimates=...)` selects L1/L2 inputs).
