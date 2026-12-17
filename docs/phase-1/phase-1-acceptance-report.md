# Phase 1 — acceptance report (partial: first live probe, 1/30 spent)

Date: 2026-12-17. RailRadar requests consumed: **1 of 30**. `RAILRADAR_API_KEY`
is available to Muse in the probe environment (value never printed, logged, or
committed). Probe 001 (`GET /v1/lookup/search/stations?q=Katpadi&limit=5`)
returned HTTP 200; Phase 1 remains OPEN.

## 1. Criterion results

| Acceptance criterion | Result | Evidence |
|---|---|---|
| Public repo exists, baseline commit verified | MET | Repo `akilanpl/the-crossover` is PUBLIC; baseline commit `5e8fd5b` and Phase 1 commit `01793f8` exist locally and on `origin/main` (verified in sync, 0 ahead/behind); push path works from this checkout |
| Corridor + transfer selected with evidence | NOT MET (blocked) | Candidates assessed structurally; selection requires live schedule data — see `corridor-decision.md` |
| One real two-train connection identified | NOT MET (blocked) | Pending journey-plan/schedule probes |
| Both train schedules verified | NOT MET (blocked) | Endpoint + schema documented; verification needs key |
| Both live feeds tested where supported | NOT MET (blocked) | Live schema mapped from docs; field semantics need probes |
| Train 1 transfer-arrival semantics understood | PARTIAL | Per-stop route entries identified as source; arrival-delay field name unverified |
| Train 2 transfer-departure semantics understood | PARTIAL | Route entries + station board identified; `departedAt` fallback semantics documented, unverified live |
| Platform + exception fields assessed | PARTIAL | Per-stop `platform`, `exceptions[]`, global exceptions endpoint documented; change signalling unverified |
| Actual quota + reset recorded | PARTIAL | Probe 001 observed `X-RateLimit-Limit-Month: 500`, `Remaining-Month: 499`, `Limit-Min: 30`, `Remaining-Min: 29` (supports 500/30 over 100/10); billing-period reset date still to record from dashboard |
| Permissions + retention limits documented | MET | Permission matrix in `provider-research.md` §6 from current ToS (16 Nov 2026) |
| Provider field mapping complete | PARTIAL | Documentation-complete; station-search code resolution confirmed live (Katpadi → KPD); 9 of 10 capability-matrix confirmations still open |
| Missing fields have fallback/UNAVAILABLE behavior | MET (spec) | v0.8 baseline already defines per-field fallbacks; probe results will bind them |
| Phase 1 work committed and pushed | IN PROGRESS | This checkpoint (probe runner, mocked tests, ledger row 1, sanitized Probe 001 evidence, this report correction) to be committed and pushed to `main` |
| Automated checks pass | MET (runner scope) | `tools/railradar_probe.py` syntax-clean; 6/6 mocked unit tests pass (no live quota in tests); secret scans clean; raw bodies never stored |

## 2. Open risks

1. **Key now available; budget guarded** — 1 of 30 spent; 29 remain. Runner enforces the cap, reserves before I/O, and uses no retries/polling.
2. **Quota partially resolved** — headers confirm 500/month and 30/min; billing-period reset date still unverified.
3. **Candidate corridors are direct-service routes** — transfer-hub reframing proposed, unvalidated; KPD code confirmed as a hub candidate anchor.
4. **Retention/ML rights default-deny** — provider contact needed before any history or training design.
5. **Undocumented schema surface** — status/provenance enums, arrival-delay field, platform-change signalling still need journey/live probes.

## 3. Recommendation

**NO-GO for Phase 2 implementation; GO for continued keyed probing. Phase 1 stays
OPEN.** Probe 001 confirms keyed access and the quota-header source of truth.
Continue the ≤15-attempt corridor plan in `corridor-decision.md` within the
remaining 29-request budget, then complete the capability matrix and re-run this
gate. Open-Meteo stays deferred until core railway feeds verify. No journey
planning, train schedule, or live-train calls were made in this checkpoint.

## 4. Probe 001 evidence (sanitized, no raw body retained)

- Endpoint: `GET /v1/lookup/search/stations?q=Katpadi&limit=5`; HTTP 200.
- Trace ID: `5405290a-63ca-4946-8157-423f03f2012c`.
- Quota headers: `X-RateLimit-Limit-Month: 500`, `X-RateLimit-Remaining-Month: 499`,
  `X-RateLimit-Limit-Min: 30`, `X-RateLimit-Remaining-Min: 29`.
- Station matches (sanitized): count 1 — `KPD` / `Katpadi Jn`.
- Ledger: `docs/phase-1/quota-ledger.csv` attempt 1 (header now carries all four
  quota columns plus trace ID). Sanitized record:
  `docs/phase-1/probe-001-stations-katpadi.json`.
- Runner: `tools/railradar_probe.py` (Bearer auth, 15s timeout, reserve-before-I/O,
  no retries, credential redaction). Tests: `tests/test_probe_runner.py` (mocked).

## 5. Blockers requiring owner input

1. Record the billing-period reset date from the RailRadar dashboard.
2. Optional: email contact@railradar.in on cache-retention window and ML-training
   permission (default-deny stands until answered).
