# Phase 1 — corridor decision

Status: PROVISIONAL — no API key available, so no schedule or live-feed
evidence could be collected. No corridor, station, train, or service date is
selected below. All codes are public-knowledge placeholders marked UNVERIFIED
until confirmed via `GET /v1/lookup/search/stations`.

## 1. Candidate comparison (structural, pre-evidence)

| Candidate | Origin → Destination | Typical service pattern (public knowledge, unverified) | Connection-demo fit |
|---|---|---|---|
| 1. Chennai → Coimbatore | MAS → CBE (UNVERIFIED) | Predominantly direct day trains; natural transfer would need a hub break (e.g. Salem/Vriddhachalam) | WEAK as stated — needs reframing around a transfer hub |
| 2. Chennai → Madurai | MDU (UNVERIFIED) | Predominantly direct expresses via Villupuram/Trichy; transfer break unnatural | WEAK as stated — same issue |
| 3. Chennai → Bengaluru | SBC (UNVERIFIED) | Predominantly direct day trains; transfer break unnatural | WEAK as stated — same issue |

Honest finding: the three named candidates are normally direct-service corridors.
A connection-risk demonstration needs a genuine two-leg itinerary
`Origin → Transfer → Destination` where the transfer is operationally real
(timed connection with misconnect risk), not an artificial split of a direct run.

## 2. Recommended reframing (to verify once keyed)

Instead of forcing a transfer onto a direct corridor, run corridor discovery
around Southern Railway transfer hubs (candidates: Katpadi Jn, Jolarpettai,
Salem Jn, Erode Jn, Villupuram Jn — codes UNVERIFIED) using:

1. `GET /v1/lookup/search/stations` — confirm every code (≤6 attempts).
2. `POST /v1/journeys/plan` with 3 stops (origin, hub, destination) — genuine
   connecting itineraries with `minTransferMinutes` (≤4 attempts across hubs).
3. `GET /v1/trains/{n1}` + `GET /v1/trains/{n2}` — verify both schedules serve
   the transfer in order with a valid buffer (2 attempts per candidate pair).
4. `GET /v1/trains/{n}/live` for both — verify live coverage (2 attempts).
5. `GET /v1/stations/{transfer}/live` — verify board coverage of both (1 attempt).

Selection criteria (all must hold): both schedules verified; live coverage for
both runs; transfer stop sequence confirmed; arrival + departure timestamps
available; Train 2 departure-delay observable at transfer; exception coverage
present; connection operationally interesting (tight but legal buffer).

## 3. Decision

**No corridor selected. Decision PENDING KEY.** Selecting a train pair from
documentation examples or public timetables alone would violate the
evidence-backed selection rule, so this document deliberately names no trains
and no service date. The probe plan above (≤15 attempts) fits inside the
30-request budget with contingency intact.

## 4. Limitations carried forward

- Station codes, train numbers, run days, live coverage, platform data, and
  exception coverage are all unverified until probed.
- Delay-report history coverage for any chosen train is unknown.
- If no hub yields a real two-leg itinerary with live coverage on both legs,
  Phase 1 must report that gap rather than weaken the criteria.
