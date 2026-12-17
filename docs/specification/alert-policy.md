# The CrossOver — Alert Policy Specification (v0.8; former working title: Fog Mode)

## 1. Principles

1. Prediction produces evidence; deterministic code makes risk and confidence decisions.
2. Estimated risk transitions require two consecutive distinct usable evaluations.
3. Hard operational facts bypass probability confirmation.
4. Escalation and recovery thresholds differ (hysteresis) to prevent flapping.
5. A repeated scheduler invocation over an identical input snapshot is idempotent and cannot count as a second evaluation.
6. Stale data increases uncertainty. Thin buffer plus stale/unavailable data produces `NOT_SURE` presentation, not fabricated precision.
7. Data-confidence presentation never overwrites the underlying risk tier or erases a confirmed hard-risk state.
8. Every prediction and transition records its evidence, policy version, reason code and data provenance.

## 2. Initial threshold configuration

Thresholds are starting values from the supplied blueprint and require backtest tuning. A qualifying risk evaluation uses `p_miss_used` as defined in `docs/specification/phase-0-foundation.md` §5. `policy_version` names one immutable configuration bundle containing the caution-specific WATCH/ACT_NOW thresholds, common clear threshold, confirmation count, cooldown, freshness bands, thin-buffer threshold, boarding cutoff defaults, sample count/minimum and distribution defaults. Any change to a decision-driving value requires a new policy version; every PredictionSnapshot stores the exact policy-config snapshot.

| Caution level | Enter WATCH | Enter ACT_NOW |
|---|---:|---:|
| CAUTIOUS | `P(miss) >= 0.20` | `P(miss) >= 0.45` |
| BALANCED | `P(miss) >= 0.30` | `P(miss) >= 0.60` |
| RELAXED | `P(miss) >= 0.40` | `P(miss) >= 0.70` |

Initial clear threshold for all caution levels: `P(miss) < 0.15` for two consecutive distinct usable evaluations after WATCH or ACT_NOW. This common value is an explicit initial policy assumption; per-caution clear thresholds may be introduced only in a new policy version after backtesting.

## 3. Usable evaluation definition

An evaluation is **usable for risk-tier confirmation** only when every condition below is true:

1. It is a new evaluation identity. `evaluation_id = SHA256("EVAL" | identity_schema_version | journey_id | train1_observation_id_or_prior_id | train2_observation_id_or_prior_id | schedule_snapshot_id | transfer_profile_version | model_version | policy_version)`. Use a versioned, canonical, length-prefixed UTF-8 field encoding (not ambiguous raw string concatenation); persist `identity_schema_version` with the snapshot. A duplicate invocation with the same identity is a no-op and cannot increment counters.
2. Select evidence independently for each train: use its newest accepted live observation when its source age is at or below `STALE_AFTER_MINUTES=25`; otherwise exclude that stale observation from current prediction inputs and use a validated station/service prior only when the versioned model method for that train explicitly supports the fallback and its validation record covers the train/operator, station, service class and current evaluation window. For Train 1, a fresh selected observation at the transfer station that lacks both a normalized arrival-delay-at-transfer value and the same-station actual/scheduled arrival instants required to derive one supplies no mean; a strictly upstream observation supplies a mean only when its normalized arrival-delay value is present and valid. The MVP has no Train 1 prior fallback, so without an eligible L3 forecast or usable selected live mean the Train 1 distribution is unavailable; do not bypass an incomplete latest observation with an older upstream reading. For Train 2, a fresh selected observation at the transfer station that lacks both a normalized departure-delay value and the same-station actual/scheduled departure instants required to derive one is not a usable live mean; apply the Train 2 prior fallback in foundation §5 step 4, and if no eligible prior exists mark the required distribution unavailable. Do not bypass this incomplete latest observation by falling back to an older upstream reading. For the MVP, the defined prior fallback is Train 2's station/service prior in `docs/specification/phase-0-foundation.md` §5; Train 1 may use a prior only when a later versioned Train 1 model method explicitly defines it. Record selected observation/prior IDs, validation version, `valid_from`/`valid_until` window, method and provenance; a prior contributes `ESTIMATED` evidence and caps confidence at `DEGRADED`.
3. No selected live observation may be `IMPLAUSIBLE`, `REJECTED`, `SCHEMA_INVALID`, `MISSING_FIELDS` or `OUT_OF_ORDER`; such evidence cannot be replaced by a prior unless the prior independently meets item 2.
4. The 25-minute age predicate applies only to a selected live observation. A stale live observation excluded and replaced by an eligible prior does not make the evaluation unusable; if no eligible prior exists for that train, its required distribution is unavailable. If a selected live source timestamp is absent, the fetch timestamp may support a degraded estimate but cannot yield `HIGH` confidence; record `SOURCE_TIMESTAMP_UNAVAILABLE`.
5. At least `MIN_VALID_MONTE_CARLO_SAMPLES=1600` of the configured 2,000 provisional samples are valid. Both the configured sample count and minimum are captured in the snapshot.
6. All required schedule instants, boarding cutoff, delay distribution parameters and transfer distribution parameters are finite and versioned.
7. Production decisions use `LIVE` or `ESTIMATED` evidence. `REPLAY` and `SIMULATED` are allowed only in isolated test/replay mode and must never emit real passenger notifications.

An evaluation is **not usable** when a required train distribution is unavailable after the live-observation/prior selection above, a selected live observation is stale or invalid, required inputs are malformed, or the valid Monte Carlo sample count is below the minimum. **Confidence precedence is deterministic:** if either required train distribution cannot be constructed, set `data_confidence=UNAVAILABLE` and `prediction_status=UNAVAILABLE` regardless of how fresh the underlying observation timestamps are; `UNAVAILABLE` takes precedence over `STALE`, `DEGRADED` and `HIGH`. Preserve each selected observation's actual source age, source timestamp, fetch timestamp, quality and provenance in the snapshot so this precedence does not erase freshness evidence. `HIGH` is allowed only when `prediction_status=AVAILABLE`, `evaluation_usable=true`, both required distributions were constructed from accepted LIVE evidence with source timestamps, and both selected source ages are at most 10 minutes. If a Train 1 distribution cannot be constructed, set `prediction_status=UNAVAILABLE`, add `TRAIN1_ARRIVAL_DELAY_UNAVAILABLE` to `unusable_reasons`, leave probability fields null, and do not advance risk counters. If Train 2 has no usable transfer-station departure-delay mean after its validated-prior fallback, use `TRAIN2_DEPARTURE_DELAY_UNAVAILABLE` with the same unavailable behavior. A stale live feed excluded and replaced by an eligible validated prior is not, by itself, disqualifying; if all required distributions are constructed, that evaluation remains `ESTIMATED`/at most `DEGRADED`. Any unusable evaluation resets all WATCH, ACT_NOW and CLEARED consecutive-confirmation counters for that journey. A valid evaluation below a threshold resets the corresponding entry streak; two qualifying evaluations must have different `evaluation_id` values.

Repeated invocation with an already-processed evaluation identity does not reset or increment counters; it returns the recorded result. Time passing without a new accepted observation does not create a new qualifying evaluation.

## 4. Transition logic

- `FINE -> WATCH`: Watch threshold crossed on two consecutive distinct usable evaluations.
- `FINE/WATCH/CLEARED -> ACT_NOW`: Act threshold crossed on two consecutive distinct usable evaluations, or an applicable accepted hard fact occurs. For each usable evaluation, evaluate the ACT_NOW threshold first: if it is met, increment only the ACT_NOW entry streak and reset the WATCH entry streak; otherwise, if WATCH is met, increment only WATCH and reset ACT_NOW; otherwise reset both entry streaks. Therefore two consecutive ACT_NOW-qualifying evaluations from FINE produce one direct `FINE -> ACT_NOW` transition, never an intermediate WATCH transition.
- `WATCH/ACT_NOW -> CLEARED`: probability is below 0.15 on two consecutive distinct usable evaluations, and recovery remains operationally possible.
- `CLEARED -> WATCH/ACT_NOW`: the corresponding entry threshold is crossed on two new consecutive distinct usable evaluations. This is a new transition, not a duplicate of the earlier alert.
- `NOT_SURE` is **not** an underlying risk tier and is not a recovery signal. It is computed for presentation from confidence and remaining slack (Section 6). It does not change `risk_tier`, `last_confirmed_risk_tier`, or risk confirmation counters.
- When the last confirmed risk is `ACT_NOW`, or lifecycle is `MISSED`, preserve that presentation and show a separate stale-data/confidence warning. Do not replace ACT_NOW with NOT_SURE.
- `MISSED` is a journey lifecycle outcome when Train 2 has departed before the passenger can reach boarding cutoff, or actual outcome evidence confirms a miss. It is not an alert risk tier.
- `COMPLETED` is a journey lifecycle state when the passenger is confirmed to have made the connection or the connection window has conclusively ended without a miss. It is not a risk tier.

`FINE` is generally silent/in-app. `WATCH` is a low-urgency heads-up. `ACT_NOW` includes recommended alternatives. `CLEARED` reports recovery. `NOT_SURE` explains a material data gap without false precision.

## 5. Hard facts

Immediate action without two-evaluation probability confirmation is allowed only for an accepted/corroborated fact that proves one of the following:

- Train 1 cannot deliver the passenger to the transfer station.
- Train 2 cannot serve the booked transfer station, or it departed the transfer station before the passenger-ready cutoff.

### Exact role/event vocabulary and mapping

`hard_fact_type` is the pair `(train_role, operational_event_type)`. `train_role` is exactly `TRAIN1` or `TRAIN2`; `operational_event_type` is exactly one of `CANCELLED`, `DIVERTED`, `SHORT_TERMINATED_BEFORE_TRANSFER`, `TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE`, `TRANSFER_STOP_SKIPPED`, or `DEPARTED_TRANSFER_STATION`. The only valid pairs and normalized reasons are:

| train_role | operational_event_type | normalized_reason_code | Acceptance condition |
|---|---|---|---|
| `TRAIN1` | `CANCELLED` | `TRAIN1_CANNOT_REACH_TRANSFER` | Accepted cancellation applies to this exact TrainRun. |
| `TRAIN1` | `DIVERTED` | `TRAIN1_CANNOT_REACH_TRANSFER` | Accepted effective-route evidence proves the transfer station is no longer a served stop on this run. |
| `TRAIN1` | `SHORT_TERMINATED_BEFORE_TRANSFER` | `TRAIN1_CANNOT_REACH_TRANSFER` | Confirmed termination station is strictly upstream of the transfer stop on the selected route. |
| `TRAIN1` | `TRANSFER_STOP_SKIPPED` | `TRAIN1_CANNOT_REACH_TRANSFER` | Accepted station event explicitly marks this journey's transfer stop skipped. |
| `TRAIN2` | `CANCELLED` | `TRAIN2_UNAVAILABLE_AT_TRANSFER` | Accepted cancellation applies to this exact connecting TrainRun. |
| `TRAIN2` | `DIVERTED` | `TRAIN2_UNAVAILABLE_AT_TRANSFER` | Accepted effective-route evidence proves the transfer station is no longer a served stop on this run. |
| `TRAIN2` | `SHORT_TERMINATED_BEFORE_TRANSFER` | `TRAIN2_UNAVAILABLE_AT_TRANSFER` | Confirmed termination station is strictly upstream of the transfer stop on the selected route. |
| `TRAIN2` | `TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE` | `TRAIN2_UNAVAILABLE_AT_TRANSFER` | Accepted terminal event places the Train 2 run's last served stop exactly at the transfer station, and the immutable registered schedule snapshot proves the booked Train 2 leg requires service beyond that station; no onward service remains in this run. |
| `TRAIN2` | `TRANSFER_STOP_SKIPPED` | `TRAIN2_UNAVAILABLE_AT_TRANSFER` | Accepted station event explicitly marks this journey's transfer stop skipped. |
| `TRAIN2` | `DEPARTED_TRANSFER_STATION` | `TRAIN2_ALREADY_DEPARTED` | Actual departure from the transfer station satisfies the passenger-ready cutoff predicate below. |

Every other role/event pair is invalid and must be rejected before hard-fact event creation; in particular `(TRAIN1, DEPARTED_TRANSFER_STATION)` and `(TRAIN1, TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE)` are invalid. `SHORT_TERMINATED_BEFORE_TRANSFER` is valid only when the confirmed termination station's route sequence is strictly less than the transfer-stop sequence. `TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE` is valid only for Train 2 when the confirmed last-served station sequence equals the transfer-stop sequence and the registered timetable snapshot proves the passenger's booked Train 2 leg requires a downstream stop beyond transfer; a Train 2 observation merely being at the transfer station is not sufficient. If the event's route/schedule evidence cannot establish both conditions, retain it as non-hard operational evidence. `TRANSFER_STOP_SKIPPED` is valid only when the transfer stop itself is explicitly marked skipped for that TrainRun. A raw `DIVERTED` status alone is insufficient: if the accepted effective route still includes the transfer station, it is not a hard fact; if the revised route is unavailable or cannot prove omission, retain it as non-hard operational evidence and do not trigger an override. Platform changes alone are not hard facts.

The `TRAIN2_ALREADY_DEPARTED` predicate is: `actual_train2_departure_at - C_board < passenger_ready_at`, where `passenger_ready_at = actual_train1_arrival_at + T_transfer_p90` when actual Train 1 arrival is known; otherwise use the latest conservative Train 1 arrival estimate plus transfer P90. Set lifecycle to `MISSED` and risk tier to `ACT_NOW` with reason `TRAIN2_ALREADY_DEPARTED`.

### Stable hard-fact identity

A hard fact must be an accepted/corroborated source fact; an isolated implausible or quarantined reading cannot trigger a hard override. `source_fact_key` is the persisted provider event ID only when the provider confirms it is stable and unique within its namespace; otherwise it is the accepted observation ID. **For every hard-fact type, `identity_station_code` is always the Journey's canonical `transfer_station_code`.** The actual physical station associated with the source event, when supplied, is stored separately as `event_station_code` for audit and route validation; it is never used as the identity station. Each accepted fact receives `hard_fact_id = SHA256(ENCODE("HARD_FACT", identity_schema_version, journey_id, train_run_id, train_role, source_fact_key, normalized_reason_code, identity_station_code, operational_event_type, source_observed_at_utc))`. All fields use the canonical length-prefixed UTF-8 encoding. Never include fetch time, retry count, poll slot or other volatile invocation metadata. The identity station is required and must equal the Journey transfer station before ID computation.

Distinct accepted source facts therefore have distinct IDs even when they map to the same normalized reason. Provider-specific raw statuses and event locations are mapped by the Phase 1 adapter; provider raw status strings are not part of this contract.

When an accepted hard fact causes a risk and/or lifecycle transition, the corresponding transition event(s) carry that `hard_fact_id`; do not create an additional evidence-only event for the same fact. If a later distinct accepted hard fact produces no state transition because the journey is already at every applicable target state (for example, risk is already `ACT_NOW` and lifecycle is already `MISSED`), persist one non-notifying `HARD_FACT_EVIDENCE` event so the new accepted fact is auditable without emitting a duplicate passenger alert. Its identity is `hard_fact_evidence_id = SHA256(ENCODE("HARD_FACT_EVIDENCE", identity_schema_version, journey_id, hard_fact_id, normalized_reason_code, policy_version))`. This event has no state-transition fields, is not delivered to SNS, and is idempotent on its `alert_id`.

## 6. Freshness, remaining slack and NOT_SURE presentation

Freshness is based on the age of the selected evidence, not merely the time our Lambda last executed. A failed API call does not make the previous observation fresh. Use `source_observed_at` when supplied; otherwise use `fetched_at` only as a fallback age indicator and cap confidence at `DEGRADED` with reason `SOURCE_TIMESTAMP_UNAVAILABLE`. A stale live observation is retained for audit but is never a current prediction input; when an eligible validated prior substitutes it, evaluate the prior's own validation window and cap confidence at `DEGRADED` rather than marking that substituted signal STALE. Without an eligible prior, the signal is unavailable for risk confirmation.

Initial configurable age bands:

Derive `data_confidence` only after checking whether both required distributions exist, with this precedence:

1. `UNAVAILABLE`: either required distribution cannot be constructed after its permitted model/evidence selection, even if the latest raw observation is timestamp-fresh. This status takes precedence over every age-derived status.
2. `STALE`: the selected usable prediction evidence is outside its configured freshness window and no approved current-evidence method upgrades it.
3. `DEGRADED`: a constructed distribution uses a validated prior, fetch-time timestamp fallback, upstream carry-forward, or a selected LIVE observation older than 10 and at most 25 minutes.
4. `HIGH`: both distributions are constructed, `prediction_status=AVAILABLE`, `evaluation_usable=true`, and both are supported only by accepted LIVE observations with source timestamps at most 10 minutes old.

The raw freshness of each observation remains separately auditable from its source timestamp, fetch timestamp, quality and provenance. Therefore a fresh but undistributable observation is `data_confidence=UNAVAILABLE`, not `HIGH`; a complete prior-backed evaluation is at most `DEGRADED`.

The **remaining median slack** in seconds is:

`remaining_slack_seconds = (D2_sched + median(D2) - C_board) - (A1_sched + median(D1) + median(T_transfer))`

All terms are UTC instants or durations in seconds/minutes with consistent units. The thin-buffer default is `THIN_BUFFER_SECONDS=600` (10 minutes), configurable and versioned. It is a provisional decision threshold, not a railway fact.

Set `presented_tier=NOT_SURE` when:

- `data_confidence` is `STALE` or `UNAVAILABLE`; and
- `remaining_slack_seconds <= THIN_BUFFER_SECONDS`.

This rule includes a timestamp-fresh observation whose required delay distribution cannot be constructed: its composite `data_confidence` is `UNAVAILABLE` by the precedence rule above, so a thin component-wise slack result produces `NOT_SURE`; freshness alone never makes an unusable evaluation `HIGH` or usable. When slack is above the threshold, retain the last-known presentation (subject to the ACT_NOW/MISSED preservation rule below) and show the unavailable-data warning without inventing a probability.

When a required distribution is unavailable, calculate slack component-by-component for the thin-buffer presentation decision: retain medians from constructible distributions backed by eligible selected evidence; substitute zero only for a missing Train 1 or Train 2 delay median, and substitute `TRANSFER_TIME_FALLBACK_P90_SECONDS=1200` (20 minutes) or a more conservative versioned station profile only when the transfer distribution is missing. Rejected, implausible or quarantined evidence is never eligible. An accepted-but-stale median may be used only for this slack-only fallback, must remain labelled `STALE_SLACK_ONLY`, and must pass this safe-direction transform before use: `D1_stale_used = max(D1_stale_median, 0)` (do not credit an early Train 1); `D2_stale_used = min(D2_stale_median, 0)` (do not credit a late Train 2); and `T_stale_used = max(T_stale_median, TRANSFER_TIME_FALLBACK_P90_SECONDS, configured_station_fallback_p90)` (do not assume a shorter transfer from stale evidence). Thus no stale-derived component may increase remaining slack relative to its conservative neutral substitute (`D1=0`, `D2=0`, transfer=`fallback P90`). Record both raw stale median and transformed value/source in the snapshot. Set `slack_basis=DISTRIBUTION_MEDIAN` when no substitution or stale transform is needed, `PARTIAL_FALLBACK` when at least one available median is retained and one component is substituted/transformed, and `TIMETABLE_ONLY` only when no accepted train-delay or transfer median is available. Record which components were observed, prior-derived, stale-transformed or substituted. This fallback is only for deciding whether the buffer is obviously thin; it must not be used as a probability or presented as a current prediction, and its fixed values remain provisional assumptions rather than station measurements.

If the last confirmed risk tier is `ACT_NOW` or lifecycle is `MISSED`, preserve `presented_tier=ACT_NOW` and attach a confidence warning such as `DATA_STALE`; the independent lifecycle field shows `MISSED` where applicable. Do not replace ACT_NOW with NOT_SURE. For other tiers, NOT_SURE may be shown as the primary presentation while `risk_tier` and `last_confirmed_risk_tier` remain unchanged. A stale feed with slack above the threshold may remain `FINE`/last-known tier with a stale badge.

These freshness bands and 600-second threshold are policy assumptions. Phase 1/5 must reconcile them with actual provider cadence and recorded reliability.

## 7. Hysteresis, cooldown, transition identity and deduplication

### Confirmation and counters

- WATCH and ACT_NOW entry require two consecutive qualifying usable evaluations as defined in Section 3.
- CLEARED requires two consecutive qualifying usable evaluations below 0.15 after WATCH/ACT_NOW.
- Any unusable evaluation resets all confirmation counters. A valid evaluation that does not meet a target threshold resets that target's entry streak. Duplicate evaluation IDs are ignored without changing counters.
- Initial same-risk-tier notification cooldown: 15 minutes. It suppresses reminder repeats only; it does not suppress a real tier transition, worsening tier, hard fact or lifecycle change.

### Risk transition identity

For every risk-tier transition, define:

For a probability-driven risk change, set `trigger_kind=PREDICTION` and `trigger_id=triggering_prediction_id`; for a hard-fact-driven risk change, set `trigger_kind=HARD_FACT` and `trigger_id=hard_fact_id`. Then compute `transition_id = SHA256(ENCODE("RISK", identity_schema_version, journey_id, from_risk_tier, to_risk_tier, trigger_kind, trigger_id, policy_version))` using the same versioned, canonical, length-prefixed UTF-8 encoding as `evaluation_id`.

For a risk event, `alert_id=transition_id`; its `idempotency_key=SHA256(ENCODE("EVENT", event_kind, alert_id))`. The trigger ID makes a later legitimate re-escalation distinct while an exact retry of the same decision remains identical. A same-tier cooldown reminder is a separate event class and does not mutate risk state.

The logical atomic commit must condition on the Journey's expected `state_version`, increment it once, and insert the AlertEvent/outbox item only when the idempotency key does not already exist. In DynamoDB this is a transaction containing a conditional Journey update and a conditional outbox put keyed by the idempotency key with an absent-item condition. A conditional conflict causes a re-read and re-evaluation; it must not be treated as a successful transition. Physical table design and concurrent integration tests are Phase 2 work.

### NOT_SURE / confidence events

A `NOT_SURE` presentation does **not** create a risk-tier AlertEvent and does not write a new `risk_tier`. Define non-risk identities as follows, using canonical length-prefixed encoding and SHA-256: `lifecycle_event_id = SHA256(ENCODE("LIFECYCLE", identity_schema_version, journey_id, from_lifecycle, to_lifecycle, trigger_kind, trigger_id, policy_version))`; `confidence_event_id = SHA256(ENCODE("CONFIDENCE", identity_schema_version, journey_id, from_confidence, to_confidence, reason_code, sorted_unique_triggering_observation_ids, policy_version))`; and `reminder_event_id = SHA256(ENCODE("REMINDER", identity_schema_version, journey_id, current_risk_tier, last_risk_transition_id, reminder_due_at_utc))`. For each non-risk event, `alert_id` is its corresponding event ID and `idempotency_key = SHA256(ENCODE("EVENT", event_kind, alert_id))`. A confidence event is created only on a confidence-state transition, not on every stale poll; recovery is a separate confidence event, not a `CLEARED` risk transition.

For Case 9, the accepted Train 2 departure hard fact causes the lifecycle transition to `MISSED` and risk transition to `ACT_NOW` when those states are not already set. If both states change, atomically persist exactly two logical outbox events (one `LIFECYCLE_TRANSITION`, one `RISK_TRANSITION`) with the same `hard_fact_id` and `notification_group_id = SHA256(ENCODE("GROUP", identity_schema_version, journey_id, hard_fact_id, "MISSED"))`; the delivery layer emits exactly one passenger-facing message for that group. If one target state was already set, persist only the event for the state that actually changes. Retries must preserve both event IDs and the group ID.

Use an outbox delivery state so retries are auditable. The application guarantees one logical event per transition; downstream email/SMS transport may have duplicate-delivery characteristics and must not be described as exactly-once.

## 8. Plausibility and anomaly handling

- Validate station sequence and timestamp ordering.
- Compare a delay change with elapsed time, distance/stops and route progression.
- An extreme jump (for example, +90 minutes in one station interval) is flagged `IMPLAUSIBLE` and quarantined from state updates and risk confirmation until corroborated.
- A quarantined observation does not replace the latest accepted observation and cannot advance or satisfy the two-evaluation rule.
- Corroboration must come from a subsequent independent source observation or a separate trusted source agreeing within a versioned tolerance; exact tolerances are defined in Phase 5 from verified provider semantics.
- A platform change is a transfer-time change, not automatically a delay. Identify arrival and departure platform independently, update the platform path, widen transfer uncertainty if either is unknown, then recompute connection risk.

## 9. Notification content contracts

### WATCH

- The connection is getting tight.
- State the current Train 1 and Train 2 delay estimates and their provenance/freshness.
- Tell the passenger what is changing (buffer shrinking / platform not confirmed).
- No unsupported “will miss” claim.

### ACT_NOW

- State that the connection is at high risk or impossible/missed, with an explicit reason.
- State probability only if an evaluation is available and valid; otherwise use the hard fact and omit fabricated probability.
- Include earliest feasible alternative and safer alternative when timetable data is available.
- Identify provenance and age of key data; preserve an explicit stale-data warning when appropriate.

### CLEARED

- State that estimated risk has reduced and the connection appears recoverable.
- Do not imply certainty.

### NOT_SURE / confidence warning

- State that a usable update has not been received for N minutes.
- Explain that the buffer is tight / current risk cannot be estimated reliably.
- Do not display a made-up probability.
- If a previous ACT_NOW/MISSED outcome exists, show it prominently and append the stale-data warning rather than replacing it.

## 10. Testable transition examples

All values below are distinct usable evaluation results under Balanced policy unless stated otherwise:

- `0.34, 0.36`: WATCH threshold qualifies twice; enter WATCH on the second evaluation.
- `0.25, 0.34`: only the second evaluation qualifies; remain FINE and wait for another qualifying evaluation.
- `0.65, 0.72` while WATCH: ACT_NOW threshold qualifies twice; enter ACT_NOW on the second evaluation.
- `0.65, 0.72` while FINE: ACT_NOW takes precedence over WATCH on each evaluation; enter ACT_NOW directly on the second evaluation and emit no intermediate WATCH transition.
- `0.65, 0.34`: the first evaluation starts only the ACT_NOW streak; the second resets that streak and starts only the WATCH streak; remain FINE pending a second consecutive WATCH-qualifying evaluation.
- `0.14, 0.10` after WATCH: clear threshold qualifies twice; enter CLEARED on the second evaluation.
- `0.75` plus an accepted Train 2 cancellation: immediate hard-fact ACT_NOW; do not wait for a second evaluation.
- A duplicate invocation with the same evaluation ID as `0.34` does not count as the second evaluation.
- `0.34`, then an unusable stale observation, then `0.36`: remain FINE; the unusable evaluation resets the streak.
- `0.20` with stale required input and remaining median slack of 7 minutes: present NOT_SURE, not FINE.
- A prior ACT_NOW followed by stale input and thin slack: preserve ACT_NOW and show `DATA_STALE`; do not replace the risk presentation with NOT_SURE.
- `0.20` with stale data and remaining median slack of 25 minutes: retain the last-known risk tier with a stale badge; no NOT_SURE overlay is required.
- A second distinct accepted hard fact arrives while risk is already `ACT_NOW` and lifecycle is already `MISSED`: persist one non-notifying `HARD_FACT_EVIDENCE` event; do not create a duplicate risk/lifecycle transition or passenger alert. Retrying the same `hard_fact_id` creates no second evidence event. If a distinct hard fact changes only lifecycle while risk is already `ACT_NOW`, create only the lifecycle transition event, not an additional evidence-only event.
- Hard-fact vocabulary fixtures cover all ten valid role/event pairs in §5, plus unknown pairs rejected before event creation. Include Train 2 short termination strictly upstream, Train 2 terminal-at-transfer with a booked downstream leg, Train 2 transfer-stop skipped, a Train 2 diversion that still serves transfer (not a hard fact), and one whose accepted revised route omits transfer (hard fact). A Train 2 terminal event exactly at transfer is hard only when the registered schedule proves the booked leg requires a downstream stop; otherwise it is non-hard evidence. Assert `identity_station_code` always equals the Journey transfer station while `event_station_code` records the actual termination/diversion station. The same stable source-fact key retries to the same ID; a distinct accepted source-fact key creates a distinct ID.
- Case 9 grouped-delivery fixture: if the two transition records are committed and the worker crashes before SNS publish, the retry publishes the complete two-record group. If SNS accepts the message and the worker crashes before the group acknowledgement transaction, a retry may publish the same complete group again; it must never publish only one member.
- For stale-only slack fallback, `D1=-4` is transformed to `0`, `D2=+8` to `0`, and transfer median `9 min` to at least the configured `20 min` fallback P90; stale `D1=+12`, `D2=-3` and transfer median `27 min` remain conservative. The resulting slack cannot exceed the neutral-conservative baseline. The raw stale median, effective median, transform code and source ID are recorded per component.
