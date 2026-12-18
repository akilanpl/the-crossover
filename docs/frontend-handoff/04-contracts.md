# D. Actual Data Contracts

Derived from `crossover/usecase.py`, `policy.py`, `notify.py`,
`alternatives.py`, `hardfacts.py`, `registration.py`, and the
domain enums. All payloads below were produced by the real code
(demo seed `20261217`, corridor fixtures); only IDs are shortened.

## Journey identity and registration

Request: `journey_id`, `train1_run_key`, `train2_run_key`,
`transfer_station_code`, `train1_number`, `train2_number`,
`service_date` (date, origin-local), `train1_scheduled_arrival`,
`train2_scheduled_departure` (timezone-aware UTC), `familiarity`
(`REGULAR`/`OCCASIONAL`), `extra_time_required` (bool),
`caution_level` (`RELAXED`/`BALANCED`/`CAUTIOUS`),
`boarding_cutoff_seconds` (default 180).

Registration validates both routes (transfer must be a halt) and
the scheduled connection (arrival before departure beyond cutoff).
Result: `{"registered": bool, "lifecycle": "ACTIVE" | "INVALID",
"reason": str}` where reason is `ok`,
`train1_transfer_station_not_a_halt`, or
`schedule_arrival_not_before_departure`, etc. INVALID journeys
never start monitoring.

## Evaluation response (per check)

Top level: `journey` (lifecycle, risk_tier, presented_tier,
confidence, state_version), `decision` (usable, prediction_status,
p_miss, calibration_status, transition, transition_reason,
confidence + reasons, slack_seconds, slack_basis, unusable_reasons,
hard_facts_applied, hard_fact_evidence_events, message_context),
`events[]`, `group` (nullable: group_id + member_event_ids),
`messages[]`, `alternatives` (nullable result object),
`evaluated_input_hash`.

Enums: risk `FINE|WATCH|ACT_NOW|CLEARED`; presented adds
`NOT_SURE`; lifecycle `PENDING_VALIDATION|ACTIVE|MISSED|
COMPLETED|CANCELLED|INVALID`; confidence
`HIGH|DEGRADED|STALE|UNAVAILABLE`; provenance
`LIVE|ESTIMATED|REPLAY|SIMULATED`. Numerics are nullable — `None`
means unknown, never zero. All timestamps are timezone-aware UTC
ISO-8601. `message_context` carries evaluation_id, policy version
+ config hash, evidence summaries with ages, slack, predicate
outcomes, and reasons.

Reason codes (selection): `two_consecutive_watch_confirm`,
`two_consecutive_act_confirm`, `below_clear_twice`,
`cooldown_suppressed_same_tier`, `hard_fact_*`,
`train_evidence_unusable`, `TRAIN1_ARRIVAL_DELAY_UNAVAILABLE`,
`TRAIN2_DEPARTURE_DELAY_UNAVAILABLE`,
`confidence_degraded_aging_live`, `d1_implausible_quarantined`.

## Example payloads (real code output)

FINE (p 0.0, zero-miss bound shown separately, never as certainty):
`{"lifecycle": "ACTIVE", "risk_tier": "FINE",
"presented_tier": "FINE", "confidence": "HIGH", "p_miss": 0.0,
"calibration": "NOT_CALIBRATED", "transition": "", "usable": true,
"events": [], "messages": []}`.

WATCH message fields (real): `{"template": "WATCH",
"journey_id": "DEMO-J1", "transfer_station_code": "KPD",
"presented_tier": "WATCH", "risk_tier": "WATCH",
"calibration_status": "NOT_CALIBRATED", "confidence": "HIGH",
"p_miss_raw": 0.49, "p_miss_note": "estimated connection-miss
probability (uncalibrated model output, not a measured rate)",
"train1_arrival_delay_minutes": 55.0,
"train1_evidence_provenance": "LIVE",
"train2_departure_delay_minutes": 12.0,
"train2_evidence_provenance": "LIVE", "boarding_cutoff_seconds": 180}`.
Headline: `["Your connection is at risk. Watch for updates."]`.

ACT_NOW (probability): same shape, template `ACT_NOW`, headline
`["Act now: your connection will likely miss."]`, plus
`alternatives` when candidates exist.

ACT_NOW (hard fact): risk `ACT_NOW`, `hard_facts_applied:
[[hard_fact_id, "hard_fact_to_ACT_NOW"]]`, one `RISK_TRANSITION`
event with reason `hard_fact_train1_cannot_reach_transfer`,
template `HARD_FACT`, `hard_fact_source` (e.g. `MANUAL_NTES`) in
fields; lock is permanent — no recovery fields are ever present.

CLEARED: transition `WATCH_to_CLEARED`, template `CLEARED`,
headline `["Good news: your connection is back on track.",
"Two consecutive checks came back below the clear threshold."]`.

NOT_SURE: `usable: false`, `presented_tier: "NOT_SURE"`,
`confidence: "STALE"`, prior tier preserved, confidence warning
event only, no risk event, `p_miss: null`.

MISSED (real): `{"lifecycle": "MISSED", "risk": "ACT_NOW",
"transition": "", "applied": [[hard_fact_id,
"hard_fact_to_ACT_NOW"]], "events": [["RISK_TRANSITION",
"hard_fact_train2_already_departed"], ["LIFECYCLE_TRANSITION",
"train2_already_departed_missed"]], "messages": [["Your connection
was missed."]]}` with fields `template: "MISSED"`,
train delays + provenance, cutoff, and `hard_fact_source:
"MANUAL_STATION_ANNOUNCEMENT"`.

Unavailable: `usable: false`, `p_miss: null`,
`prediction_status: "UNAVAILABLE"`, reason codes above,
`slack_basis` still present for the thin/loose-buffer rule.

Alternatives: `{"usable": bool, "primary": {"train_number",
"scheduled_departure_utc", "buffer_seconds",
"feasibility_basis": "TIMETABLE_ONLY"} | null, "safer": ... |
null, "ready_at_utc": str, "reasons": [...]}`. Unavailable:
`usable: false`, both services null, reason e.g.
`train1_delay_unknown_for_ready_time`.

## Outcome record (Case 16, `crossover/outcomes.py`)

`record_outcome` logs a caller-supplied result and joins it to
prior predictions via `prediction_hashes` (the
`evaluated_input_hash` values). Outcome is one of
`CONNECTION_MADE | CONNECTION_MISSED | TRAIN1_FAILED |
TRAIN2_UNAVAILABLE | UNKNOWN`; MADE/MISSED require both actual
instants (timezone-aware UTC). `evidence_source` is mandatory
(e.g. `MANUAL_STATION_ANNOUNCEMENT`); provenance is
`LIVE | ESTIMATED | REPLAY | SIMULATED`. Identity
`outcome_id` is deterministic over the same inputs. Outcomes are
never inferred from delays or predictions. No persistence or
transport is attached — storage stays with the caller under the
retention policy.
