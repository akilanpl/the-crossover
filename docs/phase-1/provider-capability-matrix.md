# Phase 1 — RailRadar capability matrix

Status: substantially live-confirmed on 2026-12-17 (15/30 attempts spent,
ceiling reached). Station lookup, segment search, both schedules, both live
feeds, journey planning and quota headers are LIVE-verified below; each carries
its probe reference. Exception coverage, station board, delay history, the
reset date and three documented edge semantics remain UNVERIFIED.
Legend: LIVE = observed live value · ESTIMATED = derived/carried value ·
UNAVAILABLE = no documented source (spec fallback applies).

## Train 1 — transfer-arrival evidence

| Required field | Endpoint | Observed type/semantics | Missing/nullable behavior | Provenance/timestamps | Mapping |
|---|---|---|---|---|---|
| Train number + service date | `/live`, schedule | Path param; `startDate` echoed (`2026-12-17` for both demo runs, Probes 014–015) | 404/422 paths not exercised live | `lastUpdatedAt` source time, ~1 min fresh at fetch | LIVE |
| Current status + station | `/live` | Top-level `status: running`; `currentLocation.{stationCode,stationName,sequence,status,isHalt,speedKmh,delayMinutes}` observed live (Probes 014–015) | Full status enum still unverified beyond `running`/`departed`/`at-station` | `lastUpdatedAt` 10:52–10:53 IST vs fetch 10:53–10:54 IST | LIVE |
| Station sequence | `/live` route[] / schedule | Per-stop `sequence`; KPD is 42 on both demo routes; pass-through stops carry `isHalt: false` (Probes 012–015) | — | Timetable + observed | LIVE |
| Current delay | `/live` | Top-level + `currentLocation.delayMinutes` confirmed as current-location delay: 4 (12243) and 19 (12639) while both were past KPD (Probes 014–015) | Semantics when `isLive=false` unverified | `lastUpdatedAt` | LIVE |
| Transfer arrival (sched/actual) | `/live` route[] entry for transfer stop | Flat per-stop entries: `scheduledArrival`/`actualArrival` + `arrivalDay`, full ISO +05:30; 12243 KPD actual `08:56:42` vs sched `08:43:00` (Probe 014) | `actualArrival` present after passage with `provenance: observed` | Per-stop `provenance: observed` | LIVE |
| Per-stop delay at transfer | `/live` route[] | **Field names confirmed: `delayArrival` / `delayDeparture` (minutes)** — 12243 KPD 14/16, 12639 KPD 11/17 (Probes 014–015) | — | Per-stop `provenance: observed` | LIVE |
| Cancellation/diversion/short-term/skip | `/live` `exceptions[]` + `/trains/exceptions` | **No `exceptions` key appeared in either live payload** (Probes 014–015), although docs show an empty array when none | Cannot distinguish "no exceptions" from "field omitted" — treat as UNVERIFIED; hard-fact coverage needs the global endpoint | — | UNAVAILABLE (endpoint unprobed; budget ceiling) |
| Delay semantics | `/live` | Current-location delay confirmed distinct from transfer delay (19 vs KPD 11/17 on 12639) | — | — | Design rule upheld (spec §5) |

## Train 2 — transfer-departure evidence

| Required field | Endpoint | Observed type/semantics | Missing/nullable behavior | Provenance/timestamps | Mapping |
|---|---|---|---|---|---|
| Train number + service date | Same as Train 1 | Same (`startDate: 2026-12-17`, Probe 015) | Same | Same | LIVE |
| Scheduled departure at transfer | Schedule / route[] | 12639 KPD sched dep `09:35` day 1, halt true, platform 1 (Probe 013); segment result agrees (Probe 011) | Static; present for halts | Timetable | LIVE |
| Actual departure / departure delay at transfer | `/live` route[] transfer entry | 12639 KPD actual dep `09:52:08` (`delayDeparture` 17), `provenance: observed` (Probe 015); station board NOT probed | Observed after departure; pre-departure nullability untested live | Per-stop `provenance: observed` | LIVE |
| Live status + station sequence | Same as Train 1 | `running`; KPD seq 42; both demo trains observed past KPD by fetch time | Same | Same | LIVE |
| Platform + platform change | `/live` route[] `platform` | Platform strings observed per stop (MAS `6`, KPD `1` on 12639; MAS `2A`, KPD `1` on 12243); **no change-flag field seen anywhere** — change detection stays poll-diff | Flag still unverified | Per poll | LIVE (change = ESTIMATED diff) |
| Cancellation/diversion/short-term/skip | Same as Train 1 | Same gap as Train 1 | Same | — | UNAVAILABLE |

## Corridor / timetable evidence

| Required field | Endpoint | Notes |
|---|---|---|
| Station code resolution | `/lookup/search/stations` | `q` + `limit`; authoritative — LIVE-confirmed: Katpadi → `KPD` (Probe 001), Salem → `SA`, Erode → `ED`, Villupuram → `VM`, Chennai Central → `MAS`, Bengaluru → `SBC` (Probes 003–007); Jolarpettai lookup failed on transport timeout, code UNVERIFIED |
| Trains serving a transfer | `stations/{code}/trains` | Scheduled arrival/departure per train; `stopType` incl. origin/pass-through | NOT PROBED (budget ceiling); use `/trains/{number}` route instead |
| Direct services | `trains/between/{from}/{to}` | LIVE-confirmed (Probes 010–011): `trains[]` with `train.{number,name,type,runDays}`, `from.{departure,sequence}`, `to.{arrival,sequence}`; MAS→KPD and KPD→SBC both returned dated options; `live=true` enrichment NOT tested | `date` filter NOT tested (default run used) |
| Connecting itineraries | `POST /v1/journeys/plan` | LIVE-confirmed (Probe 008): `segments[].plan.{direct[],itineraries[].legs[].train/from/to/durationMinutes,transfers[].station/waitMinutes/risk,count}`; MAS–KPD–SBC returned results on both segments (live counter: 70 mixed direct/connecting entries; 26 retained: 19 direct + 7 connecting); `meta.source: database` (timetable-based); leg schema taken from docs example after the first sanitizer dropped unknown keys | Fail-soft and 404 paths NOT exercised live |
| Historical delay profiles (L1) | `trains/{number}/delay` | Per-halt avg arrival/departure delay; empty `route[]` when no history; 12h cache | NOT PROBED (budget ceiling) — L1 profiles need a permitted source |

## Quota and error behavior (confirmed from docs)

| Behavior | Evidence | Design impact |
|---|---|---|
| Monthly + per-minute limits with headers | Rate-limits page; four `X-RateLimit-*` headers incl. on 429 — LIVE-confirmed by Probe 001: `Limit-Month: 500`, `Remaining-Month: 499`, `Limit-Min: 30`, `Remaining-Min: 29` (supports 500/30 over the 100/10 quickstart figure for this key's billing period) | Quota manager reads headers; 500/month + 30/min observed, billing-period reset date still missing from dashboard |
| Every valid-key request counts regardless of status; 401/403 exempt | Rate-limits "What counts" | Count attempts client-side, including failures |
| 429 counts but is invisible in dashboard logs | Quickstart | Client ledger is the source of truth, not the dashboard |
| Billing-period (not calendar) month | Rate-limits page | Record reset date from dashboard once keyed |
| Branch-on-`error.code`, `traceId` for support | Errors page + `traceId` observed on all 13 successful probes | Adapter error mapping; non-2xx `error.code` paths NOT exercised live |

## Open confirmations (probe order; resolved items cite evidence)

1. Full `status` + `currentLocation.status` enum vocabulary — OPEN (seen: `running`, `departed`, `at-station`; `trackingMode: real-time`, `isLive: true` only).
2. Full `provenance` vocabulary beyond `observed`; `meta.source` values — PARTIAL (`observed` + `database` seen; `hybrid` and others untested).
3. Arrival-side per-stop delay field name and nullability — RESOLVED: `delayArrival` / `delayDeparture` (Probes 014–015); pre-arrival nullability untested.
4. Platform-change signalling — RESOLVED AS POLL-DIFF: per-stop `platform` confirmed, no flag field anywhere in schedules, live feeds or segments.
5. `isLive=false` + `trackingMode` values and delay semantics — OPEN (only live real-time runs observed).
6. `authoritative=true` quota cost and freshness effect — OPEN (never used; default calls only).
7. Exception object schema — OPEN (no `exceptions` key in either live payload; global endpoint unprobed).
8. `delayMinutes` semantics at origin/destination/not-started runs — PARTIAL (confirmed as current-location delay mid-run; other states untested).
9. Rate-limit header values — RESOLVED for limits (500/30 across all 13 successes); reset date still missing (record from dashboard).
10. Delay-report coverage for chosen trains — OPEN (endpoint unprobed; budget ceiling).
