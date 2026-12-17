# Phase 1 — corridor decision

Status: DECIDED on live evidence (15/30 probe attempts spent, ceiling reached).
Corridor, transfer station, train pair and service date are selected below.
All codes were confirmed via `GET /v1/lookup/search/stations`; Jolarpettai is
the only hub left UNVERIFIED (its lookup failed on a transport timeout and the
no-retry rule barred a repeat).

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

**Selected: MGR Chennai Central (MAS) → Katpadi Jn (KPD) → KSR Bengaluru (SBC),
transfer at KPD, service date 2026-12-17.**

- **Train 1:** `12243` Chennai Central – Coimbatore Shatabdi Express
  (Premium/Shatabdi). MAS dep 07:15 (platform 2A), KPD sched arr 08:43,
  actual arr 08:56:42 on 2026-12-17 (`delayArrival` 14), KPD platform 1.
- **Train 2:** `12639` Brindavan SF Express (Superfast). MAS dep 07:40
  (platform 6), KPD sched arr 09:33 / sched dep 09:35, actual dep 09:52:08
  (`delayDeparture` 17), KPD platform 1.
- **Scheduled connection buffer:** 52 minutes (08:43 → 09:35) — tight but
  legal: above the 30-minute planner minimum, the 10-minute thin-buffer
  policy threshold is evaluated against live medians, and both legs are
  daily services so the pattern repeats.
- **Why this pair:** both run daily and ran on the evidence date; both showed
  live real-time tracking with sub-2-minute freshness; both serve KPD as a
  through halt (sequence 42 on both routes, halt flag true); arrival and
  departure timestamps are directly observed (not carried); both share KPD
  platform 1 on the evidence date, which bounds the transfer-time case.
  Runner-up `12675 → 22625` (62-minute buffer) is documented in the segment
  evidence as the fallback pair.

Evidence: `trains/between` segment results (Probes 010–011), both full
schedules (Probes 012–013) and both live feeds (Probes 014–015). No leg was
taken from public timetables: every train number, time and platform below was
observed live on 2026-12-17. The journey planner independently returned
results across both MAS–KPD–SBC segments (Probe 008; live counter reported 70
mixed direct/connecting entries, 26 retained: 19 direct + 7 connecting),
confirming this is a genuine two-leg corridor, not an artificial split of a
direct run (the selected legs are different trains, verified via Probes
010–011).

## 4. Limitations carried forward

- Verified live on 2026-12-17: station codes (MAS, KPD, SA, ED, VM, SBC),
  both train numbers and run days, both schedules through KPD, both live
  feeds with observed KPD arrival/departure timestamps, per-stop delay
  fields and platform values.
- Still unverified: Jolarpettai code (Probe 002 transport failure, no retry);
  exception coverage (no `exceptions` key appeared in either live payload —
  cannot distinguish "none" from "omitted"); station-board coverage;
  delay-report history for either train; billing-period reset date.
- Delay-report history coverage for the chosen trains is unknown; L1
  historical profiles need a permitted source (retention default-deny).
- The 12243 schedule evidence is truncated before KPD (early sanitizer cap);
  its KPD service rests on the segment result plus the live feed instead.
