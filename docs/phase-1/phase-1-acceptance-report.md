# Phase 1 — acceptance report (ACCEPTED, 15/30 spent; see independent verification)

Date: 2026-12-17. RailRadar requests consumed: **15 of 30** (13 succeeded,
2 transport timeouts counted per spec). `RAILRADAR_API_KEY` was available to
Muse in the probe environment (value never printed, logged, or committed).
The planned 15-attempt discovery ceiling is reached; the 15-request
contingency is untouched. Phase 1 fieldwork is COMPLETE and INDEPENDENTLY
ACCEPTED — see `independent-verification-report.md` (initial FAIL on two
scoped defects, both fixed and regressed without further quota).

## 1. Criterion results

| Acceptance criterion | Result | Evidence |
|---|---|---|
| Public repo exists, baseline commit verified | MET | Repo `akilanpl/the-crossover` PUBLIC; `5e8fd5b`, `01793f8`, `34b168b`, `f361c49` on `origin/main`; this checkpoint to be committed and pushed |
| Corridor + transfer selected with evidence | MET | MAS → KPD → SBC, transfer KPD — see `corridor-decision.md` §3 |
| One real two-train connection identified | MET | 12243 → 12639 at KPD, 52-min scheduled buffer; planner returned results on both segments (live counter: 70 mixed direct/connecting entries; 26 retained: 19 direct + 7 connecting) (Probe 008) |
| Both train schedules verified | MET | Probes 012–013: both routes serve KPD (seq 42, halt true) with platforms and day offsets |
| Both live feeds tested where supported | MET | Probes 014–015: both `running`, real-time, ~1-min freshness, observed KPD actuals |
| Train 1 transfer-arrival semantics understood | MET | 12243 KPD: sched arr 08:43, actual 08:56:42, `delayArrival` 14, `provenance: observed` |
| Train 2 transfer-departure semantics understood | MET | 12639 KPD: sched dep 09:35, actual 09:52:08, `delayDeparture` 17, `provenance: observed`; station-board `departedAt` NOT probed |
| Platform + exception fields assessed | PARTIAL | Per-stop `platform` confirmed on both trains (KPD platform 1 both); change signalling resolved as poll-diff; `exceptions` key absent from both live payloads — coverage UNVERIFIED |
| Actual quota + reset recorded | PARTIAL | 500/month + 30/min observed on all 13 successes (499→487); reset date still missing (no dashboard access; never invented) |
| Permissions + retention limits documented | MET | Default-deny maintained; no payloads archived, no training; questions in `provider-research.md` §6 stand |
| Provider field mapping complete | MET (3 open edges) | Matrix rows LIVE-verified; OPEN: full status enum, `isLive=false` semantics, `authoritative` cost, exception schema, delay history, board, reset date |
| Missing fields have fallback/UNAVAILABLE behavior | MET | `exceptions`, board, history marked UNAVAILABLE/UNVERIFIED with v0.8 fallbacks; no assumption promoted |
| Phase 1 work committed and pushed | MET | All fieldwork, runner, tests, evidence and reports committed and pushed to `main`, including the fix-and-retest checkpoint |
| Automated checks pass | MET | `tools/railradar_probe.py` syntax-clean; 41/41 mocked unit tests pass (redirect + planner-split coverage; no live quota in tests); secret scans clean; raw bodies never stored |

## 2. Probe log (sanitized)

| # | Endpoint / purpose | Result |
|---|---|---|
| 1 | Station search Katpadi | 200, KPD |
| 2 | Station search Jolarpettai | TRANSPORT TIMEOUT (no retry) — code UNVERIFIED |
| 3–5 | Station search Salem / Erode / Villupuram | 200, SA / ED / VM |
| 6–7 | Station search Chennai Central / Bengaluru | 200, MAS / SBC |
| 8 | Journey plan MAS–KPD–SBC | 200, mixed direct+connecting entries (live counter 70; 26 retained: 19 direct + 7 connecting) |
| 9 | Journey plan re-request (leg detail) | TRANSPORT TIMEOUT (no retry) |
| 10–11 | Trains between MAS–KPD / KPD–SBC | 200, dated options with times (pair selected here) |
| 12–13 | Schedules 12243 / 12639 | 200, KPD seq 42 both; 12639 full route kept |
| 14–15 | Live 12243 / 12639 | 200, running, delays 4 / 19, observed KPD actuals |

## 3. Selected demo connection

Train 1 `12243` (Shatabdi, MAS→CBE) arrives KPD 08:43 sched / 08:56:42 actual;
Train 2 `12639` (Brindavan, MAS→SBC) departs KPD 09:35 sched / 09:52:08 actual;
service date 2026-12-17; scheduled buffer 52 min; same platform (1).
Full rationale in `corridor-decision.md` §3; runner-up `12675 → 22625` on record.

## 4. Open risks and Phase 2 needs

1. **Exception coverage unverified** — Phase 2 hard-fact handling needs the global exceptions endpoint or another corroboration source before relying on provider hard facts.
2. **No permitted history** — delay-report endpoint untested and retention default-deny stands; Phase 2 needs a permitted historical source (provider grant or an approved alternative) for L1 profiles and any training.
3. **Reset date unknown** — owner must read it from the account dashboard.
4. **Jolarpettai, board, `authoritative`, `isLive=false`** — unverified edges documented in the matrix; none blocks the demo corridor.
5. **Runner sanitizer evolved mid-run** — Probe 012 route evidence truncates before KPD; its KPD service rests on Probes 010 + 014. Caps are now raised for future use (no quota remains planned).

## 5. Blockers requiring owner input

1. Record the billing-period reset date from the RailRadar dashboard.
2. Optional: email contact@railradar.in on cache-retention window, aggregated derived-delay retention and ML-training permission (default-deny stands until answered).
3. Independent Phase 1 verification run — DONE (initial FAIL, both defects fixed, final PASS).
