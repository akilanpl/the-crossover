# Phase 1 — acceptance report (partial: key blocked)

Date: 2026-12-17. RailRadar requests consumed: **0 of 30** (no API key in environment).

## 1. Criterion results

| Acceptance criterion | Result | Evidence |
|---|---|---|
| Public repo exists, baseline commit verified | PARTIAL | Repo `akilanpl/the-crossover` created PUBLIC; baseline commit `5e8fd5b` exists locally; **push blocked by sandbox** — owner must push from their terminal |
| Corridor + transfer selected with evidence | NOT MET (blocked) | Candidates assessed structurally; selection requires live schedule data — see `corridor-decision.md` |
| One real two-train connection identified | NOT MET (blocked) | Pending journey-plan/schedule probes |
| Both train schedules verified | NOT MET (blocked) | Endpoint + schema documented; verification needs key |
| Both live feeds tested where supported | NOT MET (blocked) | Live schema mapped from docs; field semantics need probes |
| Train 1 transfer-arrival semantics understood | PARTIAL | Per-stop route entries identified as source; arrival-delay field name unverified |
| Train 2 transfer-departure semantics understood | PARTIAL | Route entries + station board identified; `departedAt` fallback semantics documented, unverified live |
| Platform + exception fields assessed | PARTIAL | Per-stop `platform`, `exceptions[]`, global exceptions endpoint documented; change signalling unverified |
| Actual quota + reset recorded | NOT MET (blocked) | 100-vs-500 discrepancy documented; headers + reset need first keyed response |
| Permissions + retention limits documented | MET | Permission matrix in `provider-research.md` §6 from current ToS (16 Nov 2026) |
| Provider field mapping complete | PARTIAL | Documentation-complete; 10 open confirmations listed in capability matrix |
| Missing fields have fallback/UNAVAILABLE behavior | MET (spec) | v0.8 baseline already defines per-field fallbacks; probe results will bind them |
| Phase 1 work committed and pushed | PARTIAL | Committed locally; push pending (same sandbox block) |
| Automated checks pass | N/A | No code exists yet; Markdown + CSV validated by inspection |

## 2. Open risks

1. **No API key** — all live verification blocked. Single biggest risk; everything else is ready to execute.
2. **Quota uncertainty** — 100 vs 500/month unresolved; plan holds a conservative floor.
3. **Candidate corridors are direct-service routes** — transfer-hub reframing proposed, unvalidated.
4. **Retention/ML rights default-deny** — provider contact needed before any history or training design.
5. **Undocumented schema surface** — status/provenance enums, arrival-delay field, platform-change signalling need first probes.

## 3. Recommendation

**NO-GO for Phase 2 implementation; GO for keyed probing.** The no-key feasibility
record is complete and honest. Once `RAILRADAR_API_KEY` is configured locally
(`export RAILRADAR_API_KEY='rg_...'` in the shell running the probes — never
committed, never pasted into chat), execute the ≤15-attempt corridor plan in
`corridor-decision.md`, then complete the capability matrix and re-run this gate.
Open-Meteo stays deferred until core railway feeds verify.

## 4. Blockers requiring owner input

1. Provide the RailRadar API key via local environment (see above) — unlocks all
   live verification within the untouched 30-request budget.
2. Push the local commits from an unsandboxed terminal (see report): the sandbox
   refused the push to the new public repo.
3. Optional: email contact@railradar.in on cache-retention window and ML-training
   permission (default-deny stands until answered).
