# B. Screen Inventory and Navigation

Eight screens. No finished visual design is prescribed; structure
and content contracts are binding, styling is the frontend owner.

## 1. Journey registration

Collects: origin, transfer station, destination, two train numbers,
service date, familiarity with the transfer station, extra-time
toggle. Shows validation inline: unknown station, transfer not a
halt on either route, impossible schedule (arrival after departure
or buffer within boarding cutoff) → INVALID with the backend reason
(`transfer_station_not_a_halt`, `schedule_arrival_not_before_
departure`, ...). Success moves the journey PENDING_VALIDATION →
ACTIVE and enters monitoring.

## 2. Journey monitoring / dashboard

One card per active journey: route summary, current presented tier
chip, confidence/freshness line, last check time. Quiet states show
no banner; WATCH and above surface their notification card.

## 3. Connection status and risk detail

The deterministic read: presented tier, raw P(miss) labelled
"model estimate, not calibrated", per-train delay estimates with
provenance and age, transfer assumption, scheduled slack, and the
data-confidence explanation. Never renders a probability without
its NOT_CALIBRATED label.

## 4. Alert detail and evidence explanation

Opened from a WATCH / ACT_NOW card. Shows the triggering reason
code in plain language, the two confirming evaluations, evidence
ages, the hard-fact source and time when applicable, and what
happens next (keep monitoring / prepare to move / rebook path).

## 5. Recovery / cleared state

CLEARED banner with the two sub-clear checks; returns the journey
to quiet monitoring. Only reachable by evidence, never by dismissal.

## 6. Missed-connection state

Terminal MISSED banner (lifecycle, not a risk tier): what departed,
the verified predicate (departure vs boarding cutoff vs ready
time), and the alternative-service card. No "retry" of the same
connection; onward options only.

## 7. Alternative-service results

Primary (earliest feasible) and optional safer service: train
number, departure instant with timezone, buffer minutes, and the
`timetable-only` feasibility label. An unavailable result renders
as "no verified alternative right now" with the reason — never a
guessed train.

## 8. Unavailable / stale / error states

NOT_SURE explainer (what is stale, why no call is made, preserved
prior state); missing-data notices; backend-error retry with the
duplicate-safe guarantee (retries never double-notify).

## Flow

Register → dashboard (FINE) → risk detail on change → alert detail
on WATCH/ACT_NOW → cleared (back to dashboard) or missed
(alternatives) → recovery/rebook outside the system. Stale or
unavailable data overlays any screen without erasing a confirmed
ACT_NOW or MISSED.
