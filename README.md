# The CrossOver

The CrossOver is an AWS-powered railway connection-risk prediction system. It monitors a passenger's two-train connection — an incoming train (Train 1) and an onward train (Train 2) sharing one transfer station — estimates the probability of missing the connection, and issues deterministic, explainable alerts (`FINE`, `WATCH`, `ACT NOW`, `CLEARED`, `NOT SURE`) with next-service alternatives when action is required.

## Project status

The project follows the consolidated Phase 0–6 roadmap (see `docs/specification/roadmap.md`).

- **Phase 0 (specification):** frozen at baseline **v0.8**. The frozen specifications live under `docs/specification/` and `docs/adr/`.
- **Phase 1 (data feasibility and corridor validation):** independently accepted at `d22c65e`. Evidence lands under `docs/phase-1/`.
- **Phase 2 (data platform and deterministic railway core):** technically accepted at `8b61059` (final fix-and-retest: atomic quota, retryable fan-out, persistent default-deny; external gates A–C remain open). Application code lives under `crossover/`.
- **Phase 3 (train intelligence and forecasting):** in progress. Forecast modules (`quota_headers`, `history`, `profiles`, `forecast`, `backtest`) extend the Phase 2 core; see `docs/phase-3/`.
- Development is fixture-first and quota-aware: every behavior is reproducible from checked-in fixtures without live provider calls.

## Repository layout

- `README.md` — this file.
- `crossover/` — Phase 2 application: domain core, observation ingestion, timetable engine, lifecycle machines, shared monitoring registry, atomic quota manager, provider boundary and retention-guarded storage. No AWS, HTTP, credential or database dependencies in the domain core.
- `docs/specification/` — frozen Phase 0 baseline: foundation and requirements, architecture, data contracts, alert policy, and the 16-case acceptance catalogue. `roadmap.md` carries the consolidated Phase 0–6 plan.
- `docs/adr/` — architecture decision records (shared train-run monitoring, probability ladder, provenance and provider terms, quota-aware polling).
- `docs/reviews/` — sanitized Phase 0 review history and residual engineering tickets.
- `docs/phase-1/` — provider research, capability matrix, corridor decision, quota ledger, sanitized probe evidence, acceptance and independent-verification reports. Historical evidence; do not rewrite.
- `docs/phase-2/` — Phase 2 implementation overview, architecture, quota lifecycle, monitoring, retention matrix, test commands, limitations and acceptance report.
- `fixtures/synthetic/` — synthetic fixtures for offline development and tests. Fabricated values; never provider data.
- `tools/` — Phase 1 manual probe runner (pinned host, quota ledger, mocked tests in `tests/`).
- `.env.example` — local development configuration template. Never commit a real `.env` file or credentials.

## Key design points

- Both trains are tracked as independent live signals; polling is shared per unique train run while every passenger keeps a passenger-specific risk evaluation.
- Miss probability is computed by Monte Carlo simulation over the Train 1 arrival-delay distribution, the Train 2 departure-delay distribution at the transfer station, and a non-negative transfer-time distribution — never by a black-box classifier.
- Alert decisions are deterministic code (confirmation counters, hysteresis, cooldown, idempotent outbox); uncertain or stale data produces an honest `NOT SURE` overlay that never downgrades a confirmed hard alert.
- Every retained value records source, observation time, fetch time, provenance (`LIVE`, `ESTIMATED`, `REPLAY`, `SIMULATED`), and quality.
- All RailRadar usage passes through an atomic quota manager with a verified hard cap; tests use replay fixtures and fakes, never live quota.

## Local setup

1. Copy `.env.example` to `.env` and fill in local-only values. The file is git-ignored; real credentials must never be committed.
2. Provider research and probing follow `docs/phase-1/quota-ledger.csv` and the Phase 1 probe budget. No continuous polling, background loggers, or automated retries during feasibility work.

## Licence

No open-source licence has been selected yet. All rights are reserved by default until the project owner chooses and publishes a licence.
