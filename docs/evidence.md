# Evidence

What was measured, on what data, with exact numbers and source files.

## Datasets

- Synthetic fog-season stress corridor: 638 labelled service days
  (`data/simulated/corridor_sim_v1/journey_labels.csv`,
  `data/simulated/corridor_sim_v1/manifest.json`). Train split 426 days,
  validation 92, test 120. Test split: 116 delay runs (17 misses) plus
  9 hard-fact runs. Labels use a fixed 8-minute assumed transfer and a
  120-second boarding cutoff.
- Real corridor replay: 59 audited service days
  (`local-data/dataset-candidate/train-coverage.csv`, git-ignored source;
  method in `docs/backtest/real-pair-counterfactual.md`). Counterfactual
  labels shift Train 2's scheduled departure to the swept buffer with real
  delays preserved (20-minute assumed transfer, 180-second cutoff).

## Results

| Setup | Method | Precision | Recall | False alarms / journey | Lead-time median |
|---|:---:|:---:|:---:|:---:|:---:|
| Synthetic test, buffer 30 | L2 | 0.591 | 0.765 | 0.078 | 255.5 min |
| Synthetic test, buffer 30 | Naive threshold | 0.447 | 1.000 | 0.181 | 313.0 min |
| Synthetic test, buffer 30 | L2b | 0.378 | 0.824 | 0.198 | 336.0 min |
| Synthetic hard-fact runs (13) | Policy hard-fact path | 13/13 ACT_NOW with group | — | — | applied in-cycle |
| Real replay, buffer 25, second half (30 days) | L1 / L2 | — | 0.000 | 0.000 | — |
| Real replay, buffer 30, second half (30 days) | Naive threshold | 0.074 | 1.000 | 0.833 | — |

Sources: `docs/backtest/sim_alert_scoreboard.json`,
`docs/backtest/lead_time_audit.json`,
`docs/backtest/real-pair-counterfactual.md`.
Lead time is minutes from first alert to the latest boardable instant;
larger means earlier. Full grids: `docs/backtest/sim_alert_scoreboard.md`.

Supporting measurements: synthetic same-date delay association r = 0.38
(n = 419) and fitted Train 2 spread 7.16 min (`docs/sensitivity-sim.md`);
real-corridor counterfactual miss counts 9 / 4 / 0 / 0 / 0 at buffers
25 / 30 / 35 / 40 / 52 (`docs/backtest/real-pair-counterfactual.md`).

## Scope

Replay-based: every number above comes from offline replay — synthetic
stress runs or historical real-corridor delays re-run through the current
policy. No live provider feed was used; polling, persistence, and
exception-feed gates stay off by default.

Not yet measured: genuine passenger outcomes (nothing to calibrate against;
probability outputs stay uncalibrated), live feed freshness and accuracy,
and production notification delivery. The stack template under
`infra/aws/application/` defines the deployment architecture; no deployment
has been verified in this checkout.
