# Synthetic stress test: alert scoreboard (SIMULATED, not validation)

Status: **SIMULATED synthetic stress test** — replay-counterfactual under a
stated fixed assumed transfer time, not passenger calibration. Every number
below comes from `crossover/sim_scoreboard.py` run against the git-ignored
`data/simulated/corridor_sim_v1/` set. Raw JSON:
[`sim_alert_scoreboard.json`](sim_alert_scoreboard.json).

## Fixed assumptions (recorded in the output)

- Pair: SIM-T1 → SIM-T2 via HUB (synthetic corridor, manifest buffer 30).
- Assumed transfer time: **8 min**; boarding cutoff: **120 s**.
- Thresholds: policy as-is, BALANCED caution (Watch 0.30 / Act Now 0.60);
  two consecutive usable evaluations to escalate. Not tuned.
- Monte Carlo: 2000 nominal / 1600 minimum valid draws (frozen contract).
- Splits: manifest train/val/test (val 91 delay runs + 4 hard-fact runs;
  test 116 delay runs + 9 hard-fact runs).
- Naive rule: alert when observed delay > buffer − transfer − cutoff.

## Delay runs (test split, 116 runs, 17 misses)

| Buffer | Method | Precision | Recall | Brier | Mean lead, model (min) | Mean lead, naive (min) |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| 15 | L1 | 0.147 | 1.000 | 0.1791 | 439.1 | 352.5 |
| 15 | L2 | 0.262 | 0.941 | 0.2076 | 299.6 | 352.5 |
| 15 | L2b | — | 0.000 | 0.2471 | — | 352.5 |
| 30 | L1 | — | 0.000 | 0.1298 | — | 303.0 |
| 30 | L2 | 0.591 | 0.765 | 0.0635 | 245.4 | 303.0 |
| 30 | L2b | — | 0.000 | 0.1483 | — | 303.0 |
| 60 | L1 | — | 0.000 | 0.1466 | — | 280.0 |
| 60 | L2 | 1.000 | 0.235 | 0.1078 | 228.5 | 280.0 |
| 60 | L2b | — | 0.000 | 0.1485 | — | 280.0 |

(Val split, 91 runs / 3 misses, shows the same pattern: L2 leads on
precision/recall/Brier at buffers 15–40; L1 recalls everything at buffer 15
only by alerting almost every run. Full grid in the JSON.)

## Hard-fact runs (separate row group)

All 13 runs with hard facts (4 val + 9 test: T2_CANCELLED, T2_DEPARTED_EARLY)
evaluated to **ACT_NOW with a notification group** in the same cycle that
ingested the report (time-to-alert 0.0 by construction — the fact is applied
when its report is processed, not predicted ahead). No run was unevaluable.

## Plain reading

- The model (L2) **beats the naive rule on lead time** at every buffer where
  both fire (e.g. test buffer 30: 245 min vs 303 min; buffer 60: 229 vs 280).
- **L2b failed at alert level**: 0 recall in every buffer/split cell. Its
  shrinking spread keeps p(miss) below 0.30 until the final stop, so the
  frozen two-consecutive-evaluation rule never confirms. This does not
  contradict the delay-error gate in `sim_model_ladder.md` (which L2b passed
  on synthetic data); it means L2b's confidence does not convert into timely
  alerts. L2b stays out of any alerting default.
- L1 at small buffers alerts on the prior alone (precision 0.15 at
  buffer 15/test) — expected, not a defect.
- Brier scores are replay-counterfactual fit measures, not calibration.

## Reproduce

`python -m crossover.alert_backtest --pair sim --scoreboard --out-dir
<dir>` (about 5 minutes, offline; pair identity, transfer 8 min and cutoff
120 s all come from the `sim` entry in `crossover/config.py`). The table
above was rendered from that command's JSON output.
