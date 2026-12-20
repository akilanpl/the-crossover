# Claims register

Every performance claim about The CrossOver must appear here with its exact
number and source file. Anything not listed here is not a claim.

Lead times are medians (minutes from first alert to the latest boardable
instant; larger = earlier), never means, unless a row says otherwise.

## Allowed claims (with evidence)

| Claim | Number | Source |
|---|---:|---|
| Sim test, buffer 30: L2 precision / recall / FA per journey | 0.591 / 0.765 / 0.078 | `docs/backtest/sim_alert_scoreboard.json` (`test`, `30/L2`) |
| Sim test, buffer 30: naive precision / recall / FA per journey | 0.447 / 1.000 / 0.181 | `docs/backtest/lead_time_audit.json` (`30`, `NAIVE`) |
| Sim test, buffer 30: L2 lead-time median | 255.5 min | `docs/backtest/lead_time_audit.json` (`30`, `L2`) |
| Sim test, buffer 30: naive lead-time median | 313.0 min | `docs/backtest/lead_time_audit.json` (`30`, `NAIVE`) |
| Sim test, buffer 30: L2b precision / recall | 0.378 / 0.824 | `docs/backtest/sim_alert_scoreboard.json` (`test`, `30/L2b`) |
| Sim test, buffers 20/25/30: L2b recall | 0.94 / 0.88 / 0.82 | `docs/backtest/sim_alert_scoreboard.json` |
| Real pair, counterfactual buffer 25 (59 days): misses | 9 | `crossover/alert_backtest.py` sweep (`docs/backtest/real-pair-counterfactual.md`) |
| Real pair, counterfactual buffer 30 (59 days): misses | 4 | same as above |
| Real pair, counterfactual buffers 35/40/52: misses | 0 | same as above |
| Real second half, buffer 30: L1/L2 recall | 0.000 (never reach 0.30) | `docs/backtest/real-pair-counterfactual.md` |
| Real second half, buffer 30: naive recall / precision | 1.000 / 0.074 | same as above |
| Why zero recall: labels assume 20 min + 180 s (23 min); engine transfer median 5.0 min (q10 2.3, q90 10.9); miss-day p 0.095–0.261 | assumption gap, not a threshold defect | same as above |
| Sim train-split same-date delay association | r = 0.38 (n = 419) | `data/simulated/corridor_sim_v1/manifest.json` (`t1_t2_hub_delay_correlation_all` 0.379) |
| Sim T2 departure spread fitted on train split | 7.16 min | computed from `journey_labels.csv` (`docs/sensitivity-sim.md`) |
| Hard-fact replay rows (13 sim runs): tier / group | ACT_NOW + group, 13/13 | `docs/backtest/sim_alert_scoreboard.json` (`hard_fact_runs`) |
| Full test suite | 563 green (this revision) | `python3 -B -m unittest discover -s tests` |

## Forbidden claims (never state these)

- Any calibrated real-world probability ("30% chance you miss your train").
- "Validated", "proves", or "real-time monitoring" for the backend prototype.
- "Beats X" without naming the metric, split, and buffer.
- Lead-time means presented as the headline number.
- L2b as an alerting default (precision/Brier trail L2 at buffers 20–30).
- Zero observed Monte Carlo misses presented as zero passenger risk
  (report the 95% upper bound instead).
- The AWS operational ledger as deployed/current (state: NOT VERIFIABLE).
- Live RailRadar monitoring (disabled); provider-derived retention (default-deny).
