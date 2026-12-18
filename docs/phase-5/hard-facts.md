# Phase 5 — Accepted Hard Facts

Frozen vocabulary only; nothing is inferred from delay values, stale
feeds, missing exception fields, or missing observations. The
provider exceptions feed stays disabled pending verification.

## Scope enforcement (fail-closed)

Acceptance additionally requires, in order: the identity station
equals the journey transfer station; the evidence train run equals
the journey leg's expected run (missing or mismatched scope
rejects); when the journey states a service date, evidence observed
after that date is rejected while advance notice for the same run is
accepted. For `DEPARTED_TRANSFER_STATION`, an explicit event station
must be the transfer station. Train runs are never assumed from a
station match.

## Accepted pairs

| Role | Event | Normalized reason |
|---|---|---|
| TRAIN1 | CANCELLED / DIVERTED / SHORT_TERMINATED_BEFORE_TRANSFER / TRANSFER_STOP_SKIPPED | TRAIN1_CANNOT_REACH_TRANSFER |
| TRAIN2 | CANCELLED / DIVERTED / SHORT_TERMINATED_BEFORE_TRANSFER / TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE / TRANSFER_STOP_SKIPPED | TRAIN2_UNAVAILABLE_AT_TRANSFER |
| TRAIN2 | DEPARTED_TRANSFER_STATION | TRAIN2_ALREADY_DEPARTED |

`TRANSFER_PLATFORM_CHANGED` is rejected: platform changes recompute
transfer/risk through the probability path.

## Acceptance gates (in order)

1. Known vocabulary pair.
2. Approved source namespace (`MANUAL_NTES`,
   `MANUAL_STATION_ANNOUNCEMENT`, `LIVE_OBSERVATION`).
3. Corroborated evidence with a stable source fact key.
4. Identity station equals the journey transfer station.
5. Per-type route/schedule proof: diversions and skipped stops must
   prove the transfer is no longer served; short termination must be
   strictly upstream; terminal-at-transfer needs last-stop equality
   plus proof the booked leg requires a downstream stop; an
   already-departed fact needs the actual departure instant.

## Effects

- Accepted facts bypass the two-update confirmation and the
  notification cooldown, and set a permanent hard-fact lock that
  probability streaks cannot clear (no frozen revocation path;
  rebooking is a new journey).
- `TRAIN2_ALREADY_DEPARTED` moves lifecycle to MISSED only when the
  frozen ready-time predicate holds (`departure - cutoff <
  passenger_ready_at`, with ready time from the Train 1 median plus
  transfer P90). A proven departure that fails the predicate — or
  whose ready time cannot be constructed — still removes the onward
  service, so ACT_NOW applies without MISSED. The predicate outcomes
  are recorded on the decision context for audit.
- A distinct accepted fact that changes no tier is recorded as the
  audit-only `HARD_FACT_EVIDENCE` event, never as a duplicate
  passenger alert. Replays of a seen fact are idempotent no-ops.
- Identity: `SHA256(ENCODE("HARD_FACT", schema, journey, run, role,
  key, reason, identity_station, event, observed_at))` — the frozen
  formula verbatim. The physical event station stays separate audit
  evidence and never enters the identity.
