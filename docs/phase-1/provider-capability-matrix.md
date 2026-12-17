# Phase 1 — RailRadar capability matrix

Status: partially live-confirmed. Probe 001 (2026-12-17, attempt 1/30) verified
station code resolution and the four quota headers; every other row still needs
live confirmation.
Legend: LIVE = observed live value · ESTIMATED = derived/carried value ·
UNAVAILABLE = no documented source (spec fallback applies).

## Train 1 — transfer-arrival evidence

| Required field | Endpoint | Observed type/semantics | Missing/nullable behavior | Provenance/timestamps | Mapping |
|---|---|---|---|---|---|
| Train number + service date | `/live`, schedule | Path param + `date` (default auto-detect); `startDate` echoed | Unknown → 404; non-run date → 422 | `lastUpdatedAt` source time; `meta.timestamp` response time | LIVE |
| Current status + station | `/live` | `status`, `currentLocation.{stationCode,sequence,status,isHalt}` | Full status enum unverified | Same as above | LIVE |
| Station sequence | `/live` route[] / schedule | Per-stop `sequence`; schedule halting order | Pass-through stops unless `haltsOnly=false` | Timetable (static) | LIVE |
| Current delay | `/live` | Top-level + `currentLocation.delayMinutes` (minutes, at current location) | Semantics when `isLive=false` unverified | `lastUpdatedAt` | LIVE |
| Transfer arrival (sched/actual) | `/live` route[] entry for transfer stop | `scheduledArrival`/`actualArrival` + day offsets, ISO +05:30 | `actualArrival` null until arrived; arrival-delay field name unverified | Per-stop `provenance` (e.g. `observed`) | LIVE when observed, else ESTIMATED (carry-forward) |
| Per-stop delay at transfer | `/live` route[] | `delayDeparture`-style per-stop fields; arrival-side name TBD | Name unverified — confirm on first probe | Per-stop provenance | LIVE / TBD |
| Cancellation/diversion/short-term/skip | `/live` `exceptions[]` + `/trains/exceptions` | Run-level list + global filtered list; partial source/destination distinguished | Empty array when none; skip-marking field TBD | `summary.updatedAt` (global) | LIVE |
| Delay semantics | `/live` | Current-location delay; must not be read as transfer delay | — | — | Design rule (spec §5) |

## Train 2 — transfer-departure evidence

| Required field | Endpoint | Observed type/semantics | Missing/nullable behavior | Provenance/timestamps | Mapping |
|---|---|---|---|---|---|
| Train number + service date | Same as Train 1 | Same | Same | Same | LIVE |
| Scheduled departure at transfer | Schedule / `station-board` / route[] | Per-stop `scheduledDeparture` + day offset | Static; always present for halts | Timetable | LIVE |
| Actual departure / departure delay at transfer | `/live` route[] transfer entry; `stations/{code}/live` | `actualDeparture` + per-stop delay; board `departedAt` (recorded, else scheduled+delay) | Null/omitted before departure; board omits stale runs per window rules | Per-stop provenance; board window | LIVE when observed, else ESTIMATED (carry-forward + growth) |
| Live status + station sequence | Same as Train 1 | Same | Same | Same | LIVE |
| Platform + platform change | `/live` route[] `platform` | Per-stop platform string | No documented change flag — detect by comparing polls | Per poll | LIVE (change = ESTIMATED diff) |
| Cancellation/diversion/short-term/skip | Same as Train 1 | Same | Same | Same | LIVE |

## Corridor / timetable evidence

| Required field | Endpoint | Notes |
|---|---|---|
| Station code resolution | `/lookup/search/stations` | `q` + `limit`; authoritative — LIVE-confirmed by Probe 001: `q=Katpadi&limit=5` → HTTP 200, count 1, `KPD` / `Katpadi Jn` (trace `5405290a-63ca-4946-8157-423f03f2012c`; sanitized record in `probe-001-stations-katpadi.json`) |
| Trains serving a transfer | `stations/{code}/trains` | Scheduled arrival/departure per train; `stopType` incl. origin/pass-through |
| Direct services | `trains/between/{from}/{to}` | Date/type/category filters; `live=true` enrichment; `count: 0` when none |
| Connecting itineraries | `POST /v1/journeys/plan` | 2–6 stops, transfers, `minTransferMinutes`; fail-soft segments |
| Historical delay profiles (L1) | `trains/{number}/delay` | Per-halt avg arrival/departure delay; empty `route[]` when no history; 12h cache |

## Quota and error behavior (confirmed from docs)

| Behavior | Evidence | Design impact |
|---|---|---|
| Monthly + per-minute limits with headers | Rate-limits page; four `X-RateLimit-*` headers incl. on 429 — LIVE-confirmed by Probe 001: `Limit-Month: 500`, `Remaining-Month: 499`, `Limit-Min: 30`, `Remaining-Min: 29` (supports 500/30 over the 100/10 quickstart figure for this key's billing period) | Quota manager reads headers; 500/month + 30/min observed, billing-period reset date still missing from dashboard |
| Every valid-key request counts regardless of status; 401/403 exempt | Rate-limits "What counts" | Count attempts client-side, including failures |
| 429 counts but is invisible in dashboard logs | Quickstart | Client ledger is the source of truth, not the dashboard |
| Billing-period (not calendar) month | Rate-limits page | Record reset date from dashboard once keyed |
| Branch-on-`error.code`, `traceId` for support | Errors page | Adapter error mapping |

## Open confirmations (require key; in probe order)

1. Full `status` + `currentLocation.status` enum vocabulary.
2. Full `provenance` vocabulary beyond `observed`; `meta.source` values beyond `hybrid`/`database`.
3. Arrival-side per-stop delay field name and nullability in `route[]`.
4. Platform-change signalling (flag vs poll-diff).
5. `isLive=false` + `trackingMode` values and delay semantics.
6. `authoritative=true` quota cost and freshness effect.
7. Exception object schema (per-run `exceptions[]` entries).
8. `delayMinutes` semantics at origin/destination/not-started runs.
9. Rate-limit header values — PARTIALLY CONFIRMED by Probe 001 (500/30 observed); reset date still missing (record from dashboard).
10. Delay-report coverage for chosen trains (empty vs populated `route[]`).
