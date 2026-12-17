# Phase 1 — RailRadar provider research

Status: documentation review complete (no API key available; zero live requests made).
Date: 2026-12-17. All URLs below were fetched and read on this date.

## 1. Official sources

- API overview: https://railradar.in/docs
- Quickstart: https://railradar.in/docs/quickstart
- Authentication: https://railradar.in/docs/authentication
- Errors: https://railradar.in/docs/errors
- Rate limits: https://railradar.in/docs/rate-limits
- Pricing: https://railradar.in/pricing
- Live train tracking: https://railradar.in/docs/live-train-status
- Schedule: https://railradar.in/docs/get-train-details
- Trains between stations: https://railradar.in/docs/trains-between-stations
- Delay report: https://railradar.in/docs/train-delay-report
- Route planner: https://railradar.in/docs/journey-plan
- Cancellations and diversions: https://railradar.in/docs/train-exceptions
- Station live board: https://railradar.in/docs/station-live-board
- Station timetable: https://railradar.in/docs/station-board
- Station search: https://railradar.in/docs/search-stations
- Terms of Service (last updated 16 Nov 2026): https://railradar.in/terms

Base URL: `https://api.railradar.in`. Every path starts with `/v1`.
Provider identity: RailRadar, a unit of Orthar Technologies — an independent,
crowd-sourced platform, explicitly not affiliated with Indian Railways, CRIS, or IRCTC.
Live positions come from anonymized on-board GPS validated against mapped routes and
merged per train.

## 2. Authentication

- `Authorization: Bearer <key>` header (required approach for this project).
- `X-Api-Key` header and `apiKey` query parameter also accepted; the query form
  must never be used here (key would leak into logs).
- Keys start with `rg_`, are server-side only, and are regenerated from the dashboard on leak.
- `401 UNAUTHORIZED`: missing/unknown key. `403 FORBIDDEN`: revoked key or inactive subscription.
- 401/403 responses do NOT count against quota and carry no rate-limit headers.

## 3. Quota rules (documented; live values unverified)

- Monthly quota counts from the billing-period start, not the calendar month.
- Per-minute limit counts per clock minute.
- Every request with a valid active key counts, whatever its status code — including
  `429` responses (which additionally do not appear in dashboard logs).
- Response headers on valid-key responses (including 429s): `X-RateLimit-Limit-Month`,
  `X-RateLimit-Remaining-Month`, `X-RateLimit-Limit-Min`, `X-RateLimit-Remaining-Min`.
- `429 TOO_MANY_REQUESTS`: per-minute overage clears next minute; monthly exhaustion
  fails until reset or upgrade. No overage charges.

### Quota discrepancy (OPEN — resolvable only with a key)

- Quickstart page: 100 requests/month, 10/minute.
- Rate-limits page: Free (Sandbox) 500/month, 30/minute.
- Pricing page: Free 500/month, 30/minute, non-commercial use.
- Owner reports the dashboard shows 500/month.

Decision: plan against the conservative floor (100/month) and treat the first
response's `X-RateLimit-Limit-Month` header as the source of truth. The quota
manager must read limits from observed headers, never from documentation.
Record the billing-period reset date from the dashboard once keyed.

## 4. Endpoints (from documentation; schemas from documented examples)

### 4.1 `GET /v1/trains/{number}/live` — live tracking (priority 1)

Params: `date` (service date YYYY-MM-DD; omit to auto-detect current run),
`authoritative` (bypass cache), `haltsOnly`, `geometry`, `includeCoordinates`, `lang`.
Train numbers are usually 5 digits, up to 20 chars; unknown → `404 TRAIN_NOT_FOUND`;
non-run date → `422 TRAIN_NOT_RUNNING`; older than 30 days IST → `403 HISTORICAL_NOT_INCLUDED`.

Observed response shape: `data.trainNumber/trainName/startDate/lastUpdatedAt`,
`status` (e.g. `running`), `isLive`, `trackingMode` (e.g. `real-time`),
`previousHalt`/`nextHalt` (stationCode, sequence, distance),
top-level `delayMinutes` (current delay at current location — NOT transfer delay),
`currentLocation` (stationCode, sequence, `at-station`-style status, `isHalt`,
distances, `speedKmh`, `delayMinutes`; may include `segmentProgress`, `bearingDegrees`),
per-stop `route[]` (sequence, stationCode, `isHalt`, status such as `departed`,
scheduled/actual arrival/departure with day offsets, `provenance` such as `observed`,
per-stop delay fields such as `delayDeparture`, `platform`, distance),
`exceptions[]` (cancellations, partial cancellations, diversions, reschedules; empty when none).
`meta`: `traceId`, `timestamp`, `executionTime`, `source` (e.g. `hybrid`).
Timestamps are ISO 8601 with `+05:30`.

Unverified without a key: full status-enum vocabulary, full provenance vocabulary,
per-stop arrival-delay field name, platform-change signalling, delay semantics when
`isLive=false`, `authoritative=true` cost semantics (counts as one request unless proven otherwise).

### 4.2 `GET /v1/trains/{number}` — schedule (priority 2)

Full timetable: halting sequence with arrival/departure times, distance, speed,
platform info, `runDays`, origin/destination, `returnTrain`, classes, coach position.
`haltsOnly=true` skips pass-through stops. Source for route validation, stop
sequence, scheduled transfer times, and timetable snapshots.

### 4.3 `GET /v1/trains/between/{from}/{to}` — corridor discovery (priority 3)

Trains between two stations; `date` filters by date at `from`; `type`/`category`
filters; `live=true` enriches each train with live status at `from` for its
current run (default `false` is a static <5ms lookup). Unknown code →
`404 STATION_NOT_FOUND`; no direct train → `200` with `count: 0`.

### 4.4 `POST /v1/journeys/plan` — connecting itineraries (priority 4)

2–6 stops, transfers, `minTransferMinutes` (15–480, default 60),
`maxItineraries`, fail-soft per segment. Primary tool for finding genuine
two-leg itineraries once keyed. Unknown station → `404 STATION_NOT_FOUND`.

### 4.5 `GET /v1/trains/{number}/delay` — historical delay profile (priority 5)

Station-by-station historical average arrival/departure delay across halting
stops plus punctuality summary. Empty `route[]` with explanatory message when
no history exists. Cached up to 12 hours. Candidate source for L1 historical
profiles (subject to retention permission).

### 4.6 `GET /v1/trains/exceptions` (+ `/summary`) — global exceptions

Network-wide cancellations, reschedules, diversions, partial source/destination
cancellations with `type` filter and summary counts. One call covers many
trains: the quota-efficient hard-fact corroboration source. Per-run detail also
appears in the live endpoint's `exceptions[]`.

### 4.7 `GET /v1/stations/{code}/live` — station live board

Window `[now−2h, now+hours]` IST (`hours` ∈ {2,4,6,8}, default 4). Per-train
`live.type`: `at-station`, `upcoming`, `not-started`, `departed`, `cancelled`,
`scheduled` (timetable-only, no live data). `departedAt` recorded when known,
else scheduled+delay. A single call can cover both connection trains at the
transfer station — the cheapest transfer-window poll.

### 4.8 `GET /v1/stations/{code}/trains` — station timetable

All scheduled trains stopping at a station with scheduled arrival/departure.
Transfer-stop verification source.

### 4.9 `GET /v1/lookup/search/stations` — code resolution

Prefix/substring search over codes and English names (`q`, `limit` 1–50).
Authoritative code resolution path; no codes are assumed until confirmed here.

## 5. Error model

Non-2xx responses carry `{success:false, error:{code,message}, meta:{timestamp,traceId}}`.
Branch on `error.code` (namespaced codes possible; handle unknowns by status).
Known: `400` validation family, `401 UNAUTHORIZED`, `403 FORBIDDEN` (+
`HISTORICAL_NOT_INCLUDED`), `404 TRAIN_NOT_FOUND` / `STATION_NOT_FOUND`,
`422 TRAIN_NOT_RUNNING`, `429 TOO_MANY_REQUESTS`. Include `meta.traceId` in
support contact.

## 6. Terms and permission matrix

Source: Terms of Service, last updated 16 Nov 2026 (Orthar Technologies).

| Permission | Status | Basis |
|---|---|---|
| Display API data in our own app/website | PERMITTED | §7 explicit |
| Server-side use with secret key | REQUIRED | §7 |
| Operational short-term caching (minutes/hours) | UNRESOLVED | Not addressed; keep minimal/ephemeral until confirmed |
| Long-term retention of raw payloads | NOT PERMITTED (default-deny) | §10 compiled-data ownership; no grant |
| ML training on retained API data | NOT PERMITTED (default-deny) | No grant; requires written confirmation |
| Resale / bulk redistribution / competing data service | NOT PERMITTED without written agreement | §7 explicit |
| Scraping or bulk-downloading site/app | NOT PERMITTED | §9 explicit (use the API) |
| Circumventing limits / account rotation | NOT PERMITTED | §9 explicit |
| Key sharing or resale of access | NOT PERMITTED | §7 explicit |

Consequences for this project: no history logger, no raw-payload archive, no
provider responses in the public repository, no training data collection.
Record only request metadata and field/quality observations (see
`quota-ledger.csv` and the capability matrix). Questions for
contact@railradar.in: (1) operational cache retention window, (2) aggregated
derived-delay retention for model features, (3) ML-training permission.

## 7. Key design implications (to carry into Phase 2)

- Top-level `delayMinutes` is current-location delay; transfer-station delay must
  come from per-stop route entries or the station live board. Never equate them.
- Overnight runs need `arrivalDay`/`departureDay` offsets plus `+05:30` → UTC conversion.
- Freshness basis: `lastUpdatedAt` (source time) over `meta.timestamp` (response time).
- `date` param semantics match the spec's service-date concept (departure day at source).
- 30-day history cap and `HISTORICAL_NOT_INCLUDED` bound backfill; L3 training
  data cannot come from this API's history.
- `429` counting toward quota (while invisible in logs) makes client-side
  attempt counting mandatory — the spec's quota manager design is confirmed.

## 8. Live verification notes (2026-12-17; 15/30 attempts, ceiling reached)

- Station search returns `{code, name, ...}` arrays (Probes 001–007).
- `trains/between/{from}/{to}` returns `trains[].{train.{number,name,type,runDays}, from.{departure,sequence}, to.{arrival,sequence}}` (Probes 010–011).
- Journey planning is timetable-based (`meta.source: database`); legs carry `train.{number,name}`, `from.{departure,date}`, `to.{arrival,date}`, `durationMinutes`, and `transfers[].{station,waitMinutes,risk}` (Probe 008 + docs example).
- Live route entries are flat per-stop objects with `stationCode`, ISO `scheduled/actualArrival/Departure` + day offsets, `delayArrival`/`delayDeparture`, `platform`, `provenance: observed` and per-stop `status` (Probes 014–015).
- Top-level `delayMinutes` confirmed as current-location delay, distinct from transfer-station values.
- No `exceptions` key appeared in either live payload; treat exception coverage as unverified.
- Provider month counter decremented only on completed requests (499→487 over 13 successes); two transport failures cost no provider quota but count locally per spec.
- Two requests timed out at the 15 s client timeout (Probes 002, 009) and were counted as failed attempts with no retry.
