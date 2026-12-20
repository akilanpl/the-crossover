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
| 15 | L2b | 0.180 | 0.941 | 0.2428 | 401.0 | 352.5 |
| 30 | L1 | — | 0.000 | 0.1298 | — | 303.0 |
| 30 | L2 | 0.591 | 0.765 | 0.0635 | 245.4 | 303.0 |
| 30 | L2b | 0.378 | 0.824 | 0.0747 | 320.4 | 303.0 |
| 60 | L1 | — | 0.000 | 0.1466 | — | 280.0 |
| 60 | L2 | 1.000 | 0.235 | 0.1078 | 228.5 | 280.0 |
| 60 | L2b | 0.667 | 0.235 | 0.1115 | 289.0 | 280.0 |

(Val split, 91 runs / 3 misses, shows the same pattern: L2 leads on
precision/recall/Brier at buffers 15–40; L1 recalls everything at buffer 15
only by alerting almost every run. Full grid in the JSON.)

## Hard-fact runs (separate row group)

All 13 runs with hard facts (4 val + 9 test: T2_CANCELLED, T2_DEPARTED_EARLY)
evaluated to **ACT_NOW with a notification group** in the same cycle that
ingested the report (time-to-alert 0.0 by construction — the fact is applied
when its report is processed, not predicted ahead). No run was unevaluable.

## What "lead time" means

Lead time is minutes from the first alert report to the latest boardable
instant (Train 2 actual departure minus cutoff); **larger means an earlier
alert**. Positive values alert before the train can no longer be boarded.

## Plain reading (corrected)

- The naive rule fires **earlier** (larger lead) than L2 at every buffer,
  because it needs only one threshold crossing while L2 pays ~50–60 min for
  the frozen two-consecutive-evaluation confirmation (test buffer 30: naive
  303 min vs L2 245 min). L2 wins on precision and false alarms instead
  (buffer 30: P 0.59 vs 0.45, FA/journey 0.08 vs 0.18).

## Lead-time audit (test split; means match the grid above)

| Buffer | Side | Alerts (first-stop / later) | Precision | Recall | FA/journey | Lead mean | Lead median |
|---|---:|---:|:---:|:---:|:---:|:---:|:---:|
| 20 | L2 | 48 (0 / 48) | 0.333 | 0.941 | 0.276 | 276.4 | 292.5 |
| 20 | naive | 61 (18 / 43) | 0.279 | 1.000 | 0.379 | 336.4 | 364.0 |
| 25 | L2 | 32 (0 / 32) | 0.438 | 0.824 | 0.155 | 269.0 | 290.0 |
| 25 | naive | 48 (14 / 34) | 0.354 | 1.000 | 0.267 | 326.3 | 364.5 |
| 30 | L2 | 22 (0 / 22) | 0.591 | 0.765 | 0.078 | 245.4 | 255.5 |
| 30 | naive | 38 (9 / 29) | 0.447 | 1.000 | 0.181 | 303.0 | 313.0 |
| 40 | L2 | 11 (0 / 11) | 0.636 | 0.412 | 0.034 | 212.8 | 184.0 |
| 40 | naive | 19 (2 / 17) | 0.632 | 0.706 | 0.060 | 249.8 | 229.0 |

L2 first-stop alerts are structurally zero: confirmation needs two
consecutive qualifying evaluations, impossible at the first stop. The naive
rule's first-stop alerts (18 at buffer 20, falling to 2 at buffer 40) are
prior-free single-threshold crossings on thin early evidence.
- **L2b was first scored at 0 recall everywhere because of a harness bug,
  now fixed**: its estimates carried no per-stop observation id, so the
  policy dedup replayed each run's first stop forever (flat p per run; the
  L2b mathematics was never the problem). With per-stop lineage, test recall
  is 0.94 / 0.88 / 0.82 at buffers 20 / 25 / 30. L2b fires earlier than L2
  (320 vs 245 min at buffer 30) but with worse precision (0.38 vs 0.59) and
  slightly worse Brier (0.075 vs 0.064) — a measurable contender, still not
  an alerting default. At buffer 40 it matches L2 on recall (0.65 vs 0.41)
  with equal precision (0.65 vs 0.64).
- L1 at small buffers alerts on the prior alone (precision 0.15 at
  buffer 15/test) — expected, not a defect.
- Brier scores are replay-counterfactual fit measures, not calibration.

## Reproduce

`python -m crossover.alert_backtest --pair sim --scoreboard --out-dir
<dir>` (about 5 minutes, offline; pair identity, transfer 8 min and cutoff
120 s all come from the `sim` entry in `crossover/config.py`). The table
above was rendered from that command's JSON output.
