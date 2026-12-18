# The CrossOver — Phase Roadmap and Gates (consolidated Phase 0–6)

The original plan listed Phase 0 through Phase 12 (13 numbered phases). It is
now consolidated into **7 numbered phases (0–6)**. The mapping table below is
normative for phase references in all future documentation, commits and status
reports. No scope, deliverable, dependency or gate was deleted or weakened in
this reorganization; the frozen Phase 0 specification (v0.8) remains
authoritative for product and domain behavior.

| New phase | Focus | Previous mapping |
|---:|---|---|
| 0 | Foundation & engineering specification | Original 0 |
| 1 | Data-source feasibility & corridor validation | Original 1 |
| 2 | Data platform & deterministic railway core | Original 2 + 3 |
| 3 | Train intelligence & forecasting | Original 4 + 5 + 7 |
| 4 | Passenger transfer modelling & probabilistic risk | Original 6 + 8 + probability calibration from 9 |
| 5 | Decision engine & passenger experience | Remaining 9 + 10 |
| 6 | AWS deployment & end-to-end demonstration | Original 11 + 12 |

## Phase status

- **Phase 0:** COMPLETE (specification frozen at v0.8; owner sign-off and
  independent re-review tracked in the Phase 0 gate).
- **Phase 1:** INDEPENDENTLY ACCEPTED at `d22c65e` (corridor MAS → KPD → SBC,
  pair 12243 → 12639 verified live; 15/30 probe attempts spent).
- **Phase 2:** TECHNICALLY ACCEPTED at `8b61059` (final fix-and-retest;
  external gates A–C remain open and Phase 2 is not fully closed).
- **Phase 3:** ACCEPTED at `5d27c33` (L0/L1/L2, corridor profiles, chronological backtest; L3 gated on 500+ runs plus held-out advantage).
- **Phase 4:** ACCEPTED at `820b81f` (transfer distribution, joint Monte Carlo `P(miss)`; probability NOT_CALIBRATED, transfer values are assumptions).
- **Phase 5:** ACCEPTED at `32bdd48` (deterministic policy, hard facts with permanent M-3 lock, idempotent notification groups, timetable-only alternatives).
- **Phase 6:** CLOSED at `1fe5ad9` (backend integration across all 16 cases, corridor demo, frontend handoff). This closes the bounded replay-first backend deliverable, not the original live-deployment objective; full AWS deployment and live operation remain future work gated on provider permissions and credentials. Live provider polling is disabled, probability is NOT_CALIBRATED, notification transport is not enabled, and AWS deployment state is NOT VERIFIABLE.

## Phase details

### Phase 0 — Foundation & engineering specification (original 0)

Requirements, architecture, data contracts, ADRs, 16-case mapping.
Gate: design reviewed and unambiguous; repository initialized.

### Phase 1 — Data-source feasibility & corridor validation (original 1)

RailRadar endpoint tests, quota/terms verification, corridor and train pair.
Gate: both trains and required fields verified; limits/rights documented.
Status: accepted; 15-request contingency preserved; reset date, exception
coverage, board/history coverage and retention/ML grants remain open and are
carried as Phase 2 entry gates where noted.

### Phase 2 — Data platform & deterministic railway core (original 2 + 3)

Shared per-train polling model, atomic quota manager, operational-state
repositories with default-deny retention, versioned timetable/route
validation, schedule buffer and boarding cutoff, train/journey lifecycle
state machines, hard-stop handling. No probabilistic forecasting, no Monte
Carlo, no transfer distributions in this phase. No live provider access and
no AWS provisioning during the build.
Gate: quota reservations atomic and concurrency-tested; deterministic engine
correct on fixtures including the Phase 1 corridor pair; retention
default-deny enforced and tested; full suite green without network calls.

### Phase 3 — Train intelligence & forecasting (original 4 + 5 + 7)

Station/train delay profiles, L0/L1 baselines, backtester without future
leakage, freshness-aware state estimation, Train 1 q10/q50/q90 model,
Train 2 live-signal baseline (plus optional Train 2 model).
Gate: backtest works on held-out train runs with sparse data reported;
Train 1 model beats the baseline on held-out runs or the project remains L2;
requires a permitted historical source (retention grant or approved
alternative) before provider-derived training history is stored.
Owner-approved continuation boundaries for this build: response-aware quota
reconciliation stays offline with live access disabled; local experimental
delay-profile construction and backtesting may use the already-audited
`pjay-in/indian-railways-delays` `2026-10-10_` pinned configuration only;
raw files stay in git-ignored local storage and only aggregate profiles may
leave it. Commercial/provider rights and upstream NTES licensing remain
unresolved — this approval is a bounded internal experiment, not clearance
for production retention, redistribution, commercial use or model release.

### Phase 4 — Passenger transfer modelling & probabilistic risk (original 6 + 8 + calibration from 9)

Station/platform transfer distributions, joint Monte Carlo `P(miss)` engine
with diagnostics and convergence checks, probability calibration.
Gate: deterministic edge cases correct; convergence and sensible monotonic
behaviour demonstrated; calibration evidence on held-out outcomes or the
limitation documented when data is sparse.

### Phase 5 — Decision engine & passenger experience (original 9 + 10)

Calibrated Fine/Watch/Act/Cleared/Not-Sure policy with hysteresis, cooldown
and deduplication; next-service search; notification templates; journey API
and simple UX.
Gate: held-out calibration evidence and transition suite pass; feasible
alternative and valid API output demonstrated in fixtures.

### Phase 6 — AWS deployment & end-to-end demonstration (original 11 + 12)

EventBridge, Lambda, DynamoDB, S3, SNS, SQS/DLQ, CloudWatch, API Gateway,
Secrets Manager with least privilege; all 16 scenarios verified against the
deployed system; historical replay, metrics, demo script/video, limitations.
Gate: end-to-end deployment checks pass (retry, DLQ, idempotency,
observability); demo matches deployed behaviour; evidence pack complete.

## Dependencies

- Phase 2 depends on verified provider access/terms from Phase 1.
- Phase 3 requires stored or otherwise lawfully available historical runs.
- Phase 3 forecasting builds on Phase 2 observations and variance priors.
- Phase 4 integrates the deterministic core with Phase 3 intelligence.
- Phase 5 depends on Phase 4 probabilities and timetable/route data.
- Phase 6 deploys the tested application components; it must not be used to
  hide untested domain code.

## Compressed MVP path from the final blueprint

The blueprint's shorter order is: decision/corridor and data clock; skeleton
journey API + schedules + DynamoDB + SNS/DLQ; deterministic L1 core; live L2
update and policy; backtest; optional L3 XGBoost; proof scene and write-up.
This is a delivery prioritization, not a replacement for the 7 numbered phase
gates above.

## Closeout discipline

At every phase: implementation review; automated tests; security and
data-quality review; regression checks; Git diff review; docs/evidence
update; small coherent commit(s); push to GitHub. Do not declare completion
until the gate is met or a project-owner-approved limitation is recorded.
A phase that needs permitted replay/history data stays open until that gate
is met; synthetic fixtures cover software tests but never historical-performance
evidence.
