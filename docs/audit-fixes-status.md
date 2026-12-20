# Audit fixes status (120-min execution)

Baseline: 506 OK via /usr/bin/python3 (homebrew python lacks yaml).
Plan: (1) evaluator Lambda + schedule + enriched delivery; (2) alert
backtest CLI on train-coverage.csv; (3) L2b + paired-default + Train2
spread as new versions; (4) hard-fact/correction routes + sweep
reliability; (5) config module + CI + LICENSE + README line.
- item 1: DONE (crossover/evaluator.py, evaluate_handler.py, template EvaluatorFunction/SweepSchedule/ObservationsTable, region ap-south-1; 514 tests green, sam validate PASS)
- item 2: DONE (enriched render_group_message, AlertEmail subscription, never-calibrated test)
- item 4: DONE (crossover/alert_backtest.py + CLI, docs/backtest/ JSON+table, 59 days; verified zero historical misses under stated assumption from raw CSV)
- item 5: DONE (train1_l2b + precision blend + bucket fitter, L0/L1/L2 untouched, amendment note)
- item 8: DONE (TRAIN2 spread 8.26 fitted from 69 runs, CORRIDOR_RISK_CONFIG_V2 paired default, sensitivity report from run code)
- item 7: DONE (hard-fact/correction routes + admin gate, live departure detection, pending-fact flow through evaluator)
- item 6: DONE (sweep reliability table via calibration.py measurement only, docs/backtest/reliability.md)
- item 12: DONE (crossover/config.py + defaults-pinned test, CI workflow, MIT LICENSE, README one-screen summary)
- final: 535/535 green, pushed to origin/main at a5c6ef9
