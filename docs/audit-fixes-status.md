# Audit fixes status (120-min execution)

Baseline: 506 OK via /usr/bin/python3 (homebrew python lacks yaml).
Plan: (1) evaluator Lambda + schedule + enriched delivery; (2) alert
backtest CLI on train-coverage.csv; (3) L2b + paired-default + Train2
spread as new versions; (4) hard-fact/correction routes + sweep
reliability; (5) config module + CI + LICENSE + README line.
- item 1: DONE (crossover/evaluator.py, evaluate_handler.py, template EvaluatorFunction/SweepSchedule/ObservationsTable, region ap-south-1; 514 tests green, sam validate PASS)
- item 2: DONE (enriched render_group_message, AlertEmail subscription, never-calibrated test)
- item 4: DONE (crossover/alert_backtest.py + CLI, docs/backtest/ JSON+table, 59 days; verified zero historical misses under stated assumption from raw CSV)
- item B: DONE (sim_loader, PAIRS registry, --pair CLI, demo --pair, SIMULATED guards + calibration refusal)
- item C: DONE (sim_ladder fit on train, val/test scoring, gate PASS on synthetic data, docs/backtest/sim_model_ladder.*)
- item 5: DONE (train1_l2b + precision blend + bucket fitter, L0/L1/L2 untouched, amendment note)
- item 8: DONE (TRAIN2 spread 8.26 fitted from 69 runs, CORRIDOR_RISK_CONFIG_V2 paired default, sensitivity report from run code)
- item 7: DONE (hard-fact/correction routes + admin gate, live departure detection, pending-fact flow through evaluator)
- item 6: DONE (sweep reliability table via calibration.py measurement only, docs/backtest/reliability.md)
- item 12: DONE (crossover/config.py + defaults-pinned test, CI workflow, MIT LICENSE, README one-screen summary)
- final: 535/535 green, pushed to origin/main at a5c6ef9
- 75-min sim pass (SIMULATED data/simulated/corridor_sim_v1/, provenance SIMULATED throughout, test split evaluated once at the end):
- item A: DONE (real-pair zero misses verified correct: max delay gap 10.0 min < 29 min needed; docs/backtest/real-pair-zero-misses.md)
- item B: DONE (crossover/sim_loader.py, PAIRS real+sim entries, alert_backtest --pair, demo --pair, SIMULATED guards)
- item C: DONE (crossover/sim_ladder.py, L2b buckets fitted on train split with zero fallbacks, val/test ladder, L3-style gate PASS on synthetic data)
- item D: DONE (crossover/sim_scoreboard.py per-stop policy replay + hard-fact rows, alert_backtest --scoreboard, L2 leads naive on lead time at all firing buffers, L2b 0 recall — stays out of alerting default, docs/backtest/sim_alert_scoreboard.*, README synthetic table)
- item E: DONE (sim reliability via calibration.py measurement only, docs/backtest/sim_reliability.md; sim sensitivity with measured corr 0.382/7.16 spread, docs/sensitivity-sim.md; refusal to fit/promote intact)
- item F: DONE (export_replay_day: earliest test miss SIM-2025-11-24 by rule, blank stays blank, docs/backtest/replay_day_2025-11-24.json)
- final: 557/557 green
- 20-min audit pass (no threshold/default changes):
- task 1: DONE (lead-time direction corrected: naive fires earlier, L2 later with fewer false alarms; medians + naive P/R/FA + first-stop counts in sim_alert_scoreboard.md; README caveat fixed)
- task 2: DONE (L2b zero recall was a harness lineage bug — empty observation_id froze policy dedup; harness-only per-stop stamp, L2b math untouched; test recall 0.94/0.88/0.82 at buffers 20/25/30; full grid refreshed)
- task 3: DONE (real-pair counterfactual 15/20/25/30/40/52: 0 misses everywhere by construction of actual-based labels; docs/backtest/real-pair-counterfactual.md)
