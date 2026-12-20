# The CrossOver

The CrossOver monitors a passenger's two-train connection — an incoming train (Train 1) and an onward train (Train 2) sharing one transfer station — estimates the probability of missing the connection, and issues deterministic, explainable alerts (`FINE`, `WATCH`, `ACT NOW`, `CLEARED`, `NOT SURE`) with next-service alternatives when action is required.

> Research prototype, replay mode, `NOT_CALIBRATED`. The domain engine, scheduled evaluator, and application API are implemented and tested; AWS deployment is defined as code but not yet deployed, live provider polling is disabled, and no notification has ever been sent. Results: alert backtest over 59 corridor days ([table](docs/backtest/alert-backtest.md)) — zero historical misses under the stated assumed transfer, buffers ≥25 min alert-free; Train 2 spread fitted at 8.26 min; P(miss) calibration blocked on genuine outcome labels (see [calibration report](docs/calibration/report.md)).

## Project status

The project follows the consolidated Phase 0–6 roadmap (see `docs/specification/roadmap.md`).

- **Phase 0 (specification):** frozen at baseline **v0.8**. The frozen specifications live under `docs/specification/` and `docs/adr/`.
- **Phase 1 (data feasibility and corridor validation):** independently accepted at `d22c65e`. Evidence lands under `docs/phase-1/`.
- **Phase 2 (data platform and deterministic railway core):** technically accepted at `8b61059` (final fix-and-retest: atomic quota, retryable fan-out, persistent default-deny; external gates A–C remain open). Application code lives under `crossover/`.
- **Phase 3 (train intelligence and forecasting):** accepted at `5d27c33` (L0/L1/L2 estimators, empirical corridor profiles, leakage-safe backtesting; L3 remains gated). See `docs/phase-3/`.
- **Phase 4 (passenger transfer and joint connection risk):** accepted at `820b81f` (versioned LogNormal transfer distribution, Monte Carlo `P(miss)`; probability is explicitly uncalibrated). See `docs/phase-4/`.
- **Phase 5 (decision engine and passenger experience):** accepted at `32bdd48` (deterministic alert policy, hard-fact overrides, idempotent notification groups, timetable-only alternatives). See `docs/phase-5/`.
- **Phase 6 (final integration and frontend handoff):** CLOSED at `1fe5ad9` (all 16 frozen cases integrated end-to-end, supplied-outcome recording, AWS-ledger source committed, deterministic corridor demo, frontend handoff under `docs/frontend-handoff/`). This is a replay-first prototype: live provider polling is disabled, probability is NOT_CALIBRATED, notification transport is not enabled, and AWS deployment state is NOT VERIFIABLE.
- Development is fixture-first and quota-aware: every behavior is reproducible from checked-in fixtures without live provider calls.

## Repository layout

- `README.md` — this file.
- `crossover/` — Phase 2 application: domain core, observation ingestion, timetable engine, lifecycle machines, shared monitoring registry, atomic quota manager, provider boundary and retention-guarded storage. No AWS, HTTP, credential or database dependencies in the domain core.
- `docs/specification/` — frozen Phase 0 baseline: foundation and requirements, architecture, data contracts, alert policy, and the 16-case acceptance catalogue. `roadmap.md` carries the consolidated Phase 0–6 plan.
- `docs/adr/` — architecture decision records (shared train-run monitoring, probability ladder, provenance and provider terms, quota-aware polling).
- `docs/reviews/` — sanitized Phase 0 review history and residual engineering tickets.
- `docs/phase-1/` — provider research, capability matrix, corridor decision, quota ledger, sanitized probe evidence, acceptance and independent-verification reports. Historical evidence; do not rewrite.
- `docs/phase-2/` — Phase 2 implementation overview, architecture, quota lifecycle, monitoring, retention matrix, test commands, limitations and acceptance report.
- `docs/phase-3/` through `docs/phase-5/` — forecasting, transfer/risk, and decision-engine implementation, methodology and acceptance evidence.
- `docs/phase-6/` — final integration evidence and closeout report.
- `docs/frontend-handoff/` — backend contract package for the frontend teammate: product brief, screens, state matrix, contracts, provenance rules, edge states, notification/alternative cards, implementation guidance, checklist and local demo.
- `demo/corridor_demo.py` — deterministic end-to-end corridor demonstration (register → evaluate → alert → recover → hard fact). Run with `/usr/bin/python3 -B demo/corridor_demo.py`; no secrets, network or AWS required.
- `fixtures/synthetic/` — synthetic fixtures for offline development and tests. Fabricated values; never provider data.
- `tools/` — Phase 1 manual probe runner (pinned host, quota ledger, mocked tests in `tests/`).
- `.env.example` — local development configuration template. Never commit a real `.env` file or credentials.

## Key design points

- Both trains are tracked as independent live signals; polling is shared per unique train run while every passenger keeps a passenger-specific risk evaluation.
- Miss probability is computed by Monte Carlo simulation over the Train 1 arrival-delay distribution, the Train 2 departure-delay distribution at the transfer station, and a non-negative transfer-time distribution — never by a black-box classifier.
- Alert decisions are deterministic code (confirmation counters, hysteresis, cooldown, idempotent outbox); uncertain or stale data produces an honest `NOT SURE` overlay that never downgrades a confirmed hard alert.
- Every retained value records source, observation time, fetch time, provenance (`LIVE`, `ESTIMATED`, `REPLAY`, `SIMULATED`), and quality.
- All RailRadar usage passes through an atomic quota manager with a verified hard cap; tests use replay fixtures and fakes, never live quota.

## Synthetic stress test (SIMULATED, not validation)

On the synthetic SIM-T1 → SIM-T2 corridor (fog-driven misses; test split:
116 delay runs with 17 misses, plus 9 hard-fact runs), with the policy
thresholds as-is and a fixed assumed 8-minute transfer:

| Buffer | Method | Precision | Recall | Model lead (min) | Naive lead (min) |
|---|:---:|:---:|:---:|:---:|:---:|
| 15 | L2 | 0.26 | 0.94 | 300 | 353 |
| 30 | L2 | 0.59 | 0.76 | 245 | 303 |
| 60 | L2 | 1.00 | 0.24 | 229 | 280 |
| 30 | L2b | 0.38 | 0.82 | 320 | 303 |

Caveat: every input is fabricated by a local generator, so this table measures
only self-consistency under stress — it is not validation. L2b recalls well
after a lineage fix but trails L2 on precision, so it stays out of any
alerting default. Lead time is minutes from first alert to the latest boardable
instant (larger = earlier); the naive rule fires earlier with more false
alarms, L2 later with fewer. Full grid:
[sim_alert_scoreboard.md](docs/backtest/sim_alert_scoreboard.md).

## Local setup

1. Copy `.env.example` to `.env` and fill in local-only values. The file is git-ignored; real credentials must never be committed.
2. Provider research and probing follow `docs/phase-1/quota-ledger.csv` and the Phase 1 probe budget. No continuous polling, background loggers, or automated retries during feasibility work.

## Licence

No open-source licence has been selected yet. All rights are reserved by default until the project owner chooses and publishes a licence.
