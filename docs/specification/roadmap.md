# Fog Mode — Phase Roadmap and Gates

The attached development roadmap calls this a 12-phase plan / phases 0–11 but explicitly lists Phase 0 through Phase 12. We preserve the supplied IDs; the plan therefore contains **13 numbered phases**. The final blueprint also suggests a compressed build order. Both are reconciled below without changing the scope.

| Phase | Focus | Main deliverables | Gate |
|---:|---|---|---|
| 0 | Foundation & engineering specification | Requirements, architecture, data contracts, ADRs, 16-case mapping | Design reviewed and unambiguous; repository initialized |
| 1 | Data-source feasibility & corridor setup | RailRadar endpoint tests, quota/terms verification, corridor and train pair | Both trains and required fields verified; limits/rights documented |
| 2 | Historical data logger & storage | Shared per-train polling, quota manager, DynamoDB current state, S3 archive if permitted, replay tool | At least one permitted replayable train-run history; quota safe |
| 3 | Deterministic railway engine | Route validation, schedule buffer, boarding cutoff, train/journey state machines, hard stops | Correct timetable feasibility and hard-fact handling |
| 4 | Historical intelligence & baselines | Station/train profiles, L0/L1 baselines, backtester, no future leakage | Backtest works on held-out train runs; sparse data reported |
| 5 | Real-time state estimation | Freshness-aware update, uncertainty growth, anomaly checks | Synthetic and recorded sequences behave plausibly |
| 6 | Passenger transfer-time engine | Station/platform graph or labelled station-size assumptions, transfer distribution | Same/near platforms produce lower times than distant/unknown paths; assumptions documented |
| 7 | Train forecasting models | Train 1 q10/q50/q90 model; Train 2 live-signal baseline; optional Train 2 model | Train 1 model beats baseline on held-out runs; otherwise remain L2 |
| 8 | Joint Monte Carlo engine | Distribution reconstruction, sampling, p(miss), diagnostics | Deterministic edge cases correct; convergence and sensible monotonic behaviour |
| 9 | Calibration & alert state machine | Calibrator, Fine/Watch/Act/Cleared/Not Sure policy, hysteresis/cooldown/dedup | Held-out calibration evidence and transition suite pass; limitation documented if data sparse |
| 10 | Alternatives & API/front end | Next-service search, notification templates, journey API / simple UX | Feasible alternative and valid API output in test fixtures |
| 11 | AWS deployment & reliability | EventBridge, Lambda, DynamoDB, S3, SNS, SQS/DLQ, CloudWatch, API Gateway, Secrets Manager, least privilege | End-to-end deployment; retry, DLQ, idempotency and observability checks pass |
| 12 | End-to-end testing & demo | All 16 scenarios, historical replay, metrics, demo script/video, limitations | Demo matches deployed behaviour; evidence pack complete |

## Dependencies

- Phase 2 depends on verified provider access/terms from Phase 1.
- Phase 4 requires stored or otherwise lawfully available historical runs.
- Phase 5 uses Phase 2 observations and Phase 4 variance priors.
- Phase 6 needs the chosen station and station layout/assumption set.
- Phase 7 needs Phase 4 labelled snapshots and Phase 5 state features.
- Phase 8 integrates Phases 3, 5, 6 and 7.
- Phase 9 depends on Phase 8 and actual outcome labels.
- Phase 10 depends on timetable/route data and alert decisions.
- Phase 11 deploys the tested application components; it must not be used to hide untested domain code.
- Phase 12 verifies the whole user-visible system.

## Compressed MVP path from the final blueprint

The blueprint's shorter order is: decision/corridor and data clock; skeleton journey API + schedules + DynamoDB + SNS/DLQ; deterministic L1 core; live L2 update and policy; backtest; optional L3 XGBoost; proof scene and write-up. This is a delivery prioritization, not a replacement for the 13 numbered phase gates above.

## Closeout discipline

At every phase: implementation review; automated tests; security and data-quality review; regression checks; Git diff review; docs/evidence update; small coherent commit(s); push to GitHub. Do not declare completion until the gate is met or a project-owner-approved limitation is recorded.
