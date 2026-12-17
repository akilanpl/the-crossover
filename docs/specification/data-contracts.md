# The CrossOver — Logical Data Contracts (v0.8; former working title: Fog Mode)

All persisted instants are RFC 3339/ISO-8601 UTC timestamps. Timetable instants are constructed from the station's IANA timezone. The local railway service date is retained separately from UTC instants.

## 1. Identifier and time conventions

- `journey_id`: application-generated UUID/ULID.
- `train_run_id`: stable key derived from `provider_namespace + operator_namespace + train_number + service_date`.
- `observation_id`: application-generated ID or deterministic provider/run/source-time key.
- `evaluation_id`: deterministic SHA-256 identity of journey + latest accepted observation IDs for both trains + schedule snapshot + transfer profile + model version + policy version. Same identity is processed once.
- `prediction_id`: unique immutable prediction snapshot ID; exact retry reuses the stored result for the same `evaluation_id`.
- `transition_id`: deterministic risk transition identity defined in `alert-policy.md` §7.
- `alert_id`: stable unique logical event identity.
- Never use passenger contact details as identifiers or partition keys.
- `service_date` means the local calendar date on which the train departs its origin station. Overnight runs retain this origin service date even when later stations are reached on the following local calendar date.
- Store `station_timezone` as an IANA timezone identifier (for the Indian demo, ordinarily `Asia/Kolkata`, subject to selected-corridor verification). Persist UTC instants plus local service date/timezone context.

## 2. Logical entities

### ScheduleSnapshot

A ScheduleSnapshot is immutable and represents the exact route/timetable facts used for registration validation, probability timing and alternative search. The provider/source choice remains a Phase 1 gate.

| Field | Type | Required | Notes |
|---|---|---:|---|
| schedule_snapshot_id | string | yes | Immutable versioned ID |
| source_namespace | string | yes | Provider/manual/official source identifier |
| source_version | string | no | Provider timetable version or capture fingerprint |
| captured_at | datetime | yes | UTC capture time |
| service_date | date | yes | Origin-local service date |
| station_timezone | string | yes | IANA timezone identifier |
| train_number / operator_namespace | string | yes | Namespaced train identity |
| station_events | array | yes | Ordered station code, stop flag, scheduled arrival/departure UTC instants and platform if supplied |
| payload_hash | string | yes | Hash of sanitized schedule evidence |
| provenance | enum | yes | `LIVE`, `ESTIMATED`, `REPLAY`, `SIMULATED` |

### Journey

| Field | Type | Required | Notes |
|---|---|---:|---|
| journey_id | string | yes | Stable unique ID |
| lifecycle_status | enum | yes | `PENDING_VALIDATION`, `ACTIVE`, `MISSED`, `COMPLETED`, `CANCELLED`, `INVALID` |
| risk_tier | enum | yes | Underlying confirmed risk only: `FINE`, `WATCH`, `ACT_NOW`, `CLEARED` |
| presented_tier | enum | yes | Client presentation: `FINE`, `WATCH`, `ACT_NOW`, `CLEARED`, `NOT_SURE`; derived without mutating risk tier |
| data_confidence | enum | yes | `HIGH`, `DEGRADED`, `STALE`, `UNAVAILABLE`; composite precedence is `UNAVAILABLE > STALE > DEGRADED > HIGH`; `UNAVAILABLE` wins when either required distribution cannot be constructed, regardless of fresh source timestamps |
| confidence_reason_codes | string[] | yes | E.g. `SOURCE_TIMESTAMP_UNAVAILABLE`, `TRAIN2_FEED_STALE`, `THIN_BUFFER` |
| last_confirmed_risk_tier | enum | no | Last accepted underlying risk tier; never overwritten by NOT_SURE |
| last_evaluated_at | datetime | no | Most recent attempted evaluation |
| last_usable_evaluation_id | string | no | Latest unique evaluation accepted for alert counters |
| state_version | integer | yes | Optimistic concurrency version |
| train1_run_id / train2_run_id | string | yes | Shared TrainRun references |
| train1_number / train2_number | string | yes | Preserve leading zeros |
| service_date | date | yes | Origin-local service date |
| station_timezone | string | yes | IANA timezone identifier |
| transfer_station_code / transfer_station_name | string | yes | Canonical code and display label |
| schedule_snapshot_id | string | yes | Immutable schedule version used at registration |
| train1_scheduled_arrival | datetime | yes | UTC instant |
| train2_scheduled_departure | datetime | yes | UTC instant |
| familiarity | enum | yes | `REGULAR`, `OCCASIONAL`, `FIRST_TIME` |
| extra_time_required | boolean | yes | Explicit user input; no demographic inference |
| caution_level | enum | yes | `RELAXED`, `BALANCED`, `CAUTIOUS` |
| boarding_cutoff_seconds | integer | yes | Immutable journey/config snapshot; initial default 180 seconds |
| notification_endpoint_ref | string | no | Opaque protected reference; never log raw contact endpoint |
| created_at / updated_at | datetime | yes | UTC |

Lifecycle semantics:

- `PENDING_VALIDATION` is an internal registration state; successful route/schedule validation moves to `ACTIVE`.
- An invalid route/order or impossible scheduled connection moves to `INVALID` and does not start monitoring.
- `ACTIVE` may end as `MISSED`, `COMPLETED` or `CANCELLED`.
- `MISSED` means the connecting departure has passed before boarding is possible or actual outcome evidence confirms failure.
- `COMPLETED` means the connection was confirmed made or the connection window conclusively ended without a miss.
- `CANCELLED` is user-requested deactivation (`DELETE`); it does not deactivate shared TrainRun records still used by other journeys.
- Terminal lifecycle states do not transition back to ACTIVE.

### TrainRun

| Field | Type | Required | Notes |
|---|---|---:|---|
| train_run_id | string | yes | Namespaced train number + origin service date |
| provider_namespace | string | yes | Source/provider identity |
| operator_namespace | string | yes | Rail operator identity where known; explicit `UNKNOWN` only when source cannot identify it |
| train_number | string | yes | String, not integer |
| service_date | date | yes | Origin-local service date |
| active | boolean | yes | True while at least one active journey depends on this run |
| train_state | enum | yes | Operational train state, separate from data quality |
| latest_observation_id | string | no | Last accepted observation |
| latest_observed_at | datetime | no | Provider/source time if supplied |
| latest_fetched_at | datetime | no | Our latest successful fetch time |
| latest_delay_minutes | number | no | Normalized signed delay; provider semantics verified in Phase 1 |
| latest_eta | datetime | no | UTC instant where meaningful |
| current_station_code | string | no | Canonical code if supplied |
| arrival_platform | string | no | Platform for arrival at transfer station if supplied |
| departure_platform | string | no | Platform for departure at transfer station if supplied |
| source_quality | enum | yes | `FRESH`, `STALE`, `MISSING`, `REJECTED`, `UNKNOWN` |
| next_poll_at | datetime | no | Quota-aware planned time |
| last_poll_result | enum | no | `SUCCESS`, `TIMEOUT`, `RATE_LIMITED`, `PROVIDER_ERROR`, `QUOTA_BLOCKED`, `INVALID_PAYLOAD` |
| updated_at | datetime | yes | UTC |

### TrainObservation

| Field | Type | Required | Notes |
|---|---|---:|---|
| observation_id | string | yes | Unique source observation |
| train_run_id | string | yes | Parent run |
| source | string | yes | e.g. `RAILRADAR`, `REPLAY`, `SIMULATED` |
| source_observed_at | datetime | no | Provider observation time; null if unavailable |
| fetched_at | datetime | yes | When our system fetched it |
| delay_minutes | number | no | Normalized delay if valid |
| status_raw | string | no | Raw status field only; not a full raw payload |
| status_normalized | enum | yes | Normalized train operational state |
| station_code | string | no | Station represented by observation |
| eta | datetime | no | UTC instant |
| arrival_platform / departure_platform | string | no | Preserve separately when provider supplies them |
| provenance | enum | yes | `LIVE`, `ESTIMATED`, `REPLAY`, `SIMULATED` |
| quality | enum | yes | `ACCEPTED`, `STALE`, `OUT_OF_ORDER`, `IMPLAUSIBLE`, `SCHEMA_INVALID`, `MISSING_FIELDS`, `REJECTED` |
| payload_hash | string | no | Hash for audit without retaining full payload |
| source_request_id | string | no | Provider request/correlation ID when available |
| source_timestamp_fallback | boolean | yes | True when fetched_at is used for age estimate because source_observed_at is absent |

### PredictionSnapshot

A PredictionSnapshot is immutable. It must contain enough information to reproduce the consumed probability and explain why an evaluation was or was not usable. For `prediction_status=UNAVAILABLE` or `INVALID`, record zero/actual sample counts and unusable reasons; distribution parameters and probability fields may be null. Such a snapshot remains useful audit evidence but cannot advance alert counters.

| Field | Type | Required | Notes |
|---|---|---:|---|
| prediction_id | string | yes | Unique immutable snapshot ID |
| evaluation_id | string | yes | SHA-256 deterministic identity defined in alert-policy §3; duplicate IDs are no-ops |
| identity_schema_version | string | yes | Canonical field encoding/version for evaluation_id |
| journey_id | string | yes | Journey evaluated |
| evaluated_at | datetime | yes | UTC |
| train1_run_id / train2_run_id | string | yes | Exact namespaced TrainRun IDs selected from the Journey; both must match the Journey's service date/provider/operator/direction scope |
| train1_route_signature / train2_route_signature | string | yes | Exact versioned route signatures used for evidence eligibility; no cross-route evidence mixing |
| train1_evidence_kind / train2_evidence_kind | enum | yes | `LIVE_OBSERVATION`, `L3_FORECAST`, `VALIDATED_PRIOR`, or `UNAVAILABLE`; the v0.5 MVP allows Train 1 `LIVE_OBSERVATION`/`L3_FORECAST` only and Train 2 additionally `VALIDATED_PRIOR` |
| train1_observation_id / train2_observation_id | string | conditional | Exact selected live observation references; null only when an eligible model forecast or validated prior is used instead |
| train1_selected_station_code / train2_selected_station_code | string | conditional | Station for the selected observation; must be on the exact corresponding route with stop-sequence index <= the transfer-stop index. Equality is allowed and denotes a direct transfer-station observation; a lower index denotes an upstream observation. |
| train1_forecast_id | string | conditional | Exact Train 1 L3 forecast artifact when `train1_evidence_kind=L3_FORECAST` |
| train1_forecast_input_observation_ids | string[] | conditional | Sorted unique observation IDs in the forecast lineage; each must belong to `train1_run_id` and the recorded route/validity scope |
| train1_forecast_validation_version | string | conditional | Validation scope/version authorizing the forecast for this run, route, transfer station and target arrival |
| train1_forecast_valid_from / train1_forecast_valid_until | datetime | conditional | Forecast validity interval; target arrival/evaluated service context must be inside the recorded scope |
| train1_residual_profile_version | string | conditional | Exact route/station residual profile used by the Train 1 L0 distribution, or explicit provisional config version |
| train1_prior_id / train2_prior_id | string | conditional | Versioned validated historical prior, if used; `train1_prior_id` MUST be null in the v0.5 MVP; a future non-null value requires a later versioned Train 1 model method and schema/policy version |
| train1_prior_validation_version / train2_prior_validation_version | string | conditional | Exact validation report/version authorizing prior use |
| train1_prior_valid_from / train2_prior_valid_from | datetime | conditional | Prior validation-window start instant |
| train1_prior_valid_until / train2_prior_valid_until | datetime | conditional | Prior validation-window end instant; evaluated_at must fall within the inclusive recorded window |
| schedule_snapshot_id | string | yes | Exact immutable timetable snapshot |
| train1_scheduled_arrival_used | datetime | yes | Exact UTC instant used |
| train2_scheduled_departure_used | datetime | yes | Exact UTC instant used |
| boarding_cutoff_seconds | integer | yes | Exact cutoff used |
| prediction_status | enum | yes | `AVAILABLE`, `UNAVAILABLE`, `INVALID`; probability/distribution fields below are populated only when AVAILABLE |
| train1_distribution_family | enum | conditional | `NORMAL`, `QUANTILE_INTERPOLATION`, or other versioned supported method |
| train1_distribution_method | string | conditional | E.g. `TRAIN1_L0_CARRY_FORWARD_NORMAL` or the validated L3 forecast method |
| train1_mean_minutes / train1_stddev_minutes | number | conditional | Full fallback parameters where a parametric distribution is used; null if no eligible L3 forecast or usable selected LIVE arrival-delay mean exists |
| train1_q10 / q50 / q90_minutes | number | conditional | Quantile forecast where available; all finite and monotonic `q10 <= q50 <= q90` or L3 evidence is rejected |
| train1_quantile_sampling_method | enum | conditional | Required for L3: `PIECEWISE_LINEAR_Q10_Q50_Q90_WITH_LINEAR_TAIL_EXTRAPOLATION_V1`; exact formula in foundation §5 |
| train2_distribution_family | enum | conditional | Initial baseline `NORMAL`; required when prediction_status is AVAILABLE |
| train2_distribution_method | string | conditional | E.g. `TRAIN2_LIVE_CARRY_FORWARD_NORMAL` or validated prior ID |
| train2_mean_minutes / train2_stddev_minutes | number | conditional | Full transfer-station departure-delay distribution parameters; null when no supported live mean or validated prior exists |
| train1_mean_unavailable_reason | string | conditional | `TRAIN1_ARRIVAL_DELAY_UNAVAILABLE` when no eligible L3 forecast or usable selected live arrival-delay mean exists; null when a mean is constructed |
| train2_mean_unavailable_reason | string | conditional | `TRAIN2_DEPARTURE_DELAY_UNAVAILABLE` when the selected live evidence lacks a usable transfer-station departure-delay value and no eligible prior can substitute; null when a mean is constructed |
| train2_mean_provenance | enum | conditional | `LIVE` or `ESTIMATED` |
| transfer_distribution_family | enum | conditional | `LOGNORMAL` in v0.5 |
| transfer_mu_log / transfer_sigma_log | number | conditional | Exact log-space parameters used for sampling |
| transfer_mean_seconds / transfer_stddev_seconds | number | conditional | Arithmetic parameter summary |
| transfer_profile_version | string | yes | Station/platform/familiarity/extra-time parameter version |
| caution_level_used | enum | yes | `RELAXED`, `BALANCED`, `CAUTIOUS` |
| policy_version | string | yes | Immutable policy bundle identifier |
| policy_config_snapshot | object | yes | Exact thresholds, freshness bands, thin-buffer seconds, confirmation count, cooldown and sample minimum used |
| model_version | string | yes | `L0`, `L1`, `L2`, or `L3:<version>` |
| calibration_status | enum | yes | `NOT_CALIBRATED`, `CALIBRATED`, `INVALID`, `NOT_APPLICABLE` |
| calibrator_version | string | no | Required when calibrated probability is used |
| p_miss_raw | number/null | conditional | Raw Monte Carlo probability in [0,1]; null when prediction_status is UNAVAILABLE/INVALID |
| p_miss_calibrated | number/null | no | Present only when calibration is valid |
| p_miss_used | number/null | conditional | Calibrated only when status is `CALIBRATED`; otherwise raw; null when no probability exists |
| p_miss_ci_lower / p_miss_ci_upper | number/null | no | Optional uncertainty/calibration interval; null unless the interval method and version are recorded |
| valid_samples | integer | yes | Number of valid Monte Carlo samples |
| invalid_samples | integer | yes | Number of invalid samples |
| invalid_sample_reasons | object | yes | Counts for `NON_FINITE_DELAY`, `NON_POSITIVE_TRANSFER`, `NON_FINITE_DERIVED_INSTANT`; counts sum to invalid_samples |
| sample_validity_rule_version | string | yes | Version of the deterministic per-draw validity predicate in foundation §5 |
| configured_samples | integer | yes | Requested Monte Carlo sample count |
| random_seed | integer/string | yes | Reproduction seed |
| rng_algorithm | string | yes | PRNG algorithm and version |
| sampling_dependence | enum | yes | `INDEPENDENT` in v0.5; correlated sampling requires a later validated model/version |
| evaluation_usable | boolean | yes | Result of the usable-evaluation predicate |
| unusable_reasons | string[] | yes | Empty only when usable |
| evaluated_input_hash | string | yes | SHA-256 canonical hash of all prediction-driving inputs |
| prediction_output_hash | string | yes | SHA-256 canonical hash of sampled summary and probability outputs |
| provenance | enum | yes | `LIVE`, `ESTIMATED`, `REPLAY`, `SIMULATED` |
| remaining_slack_seconds | number/null | no | Slack used only by the NOT_SURE presentation rule; null when schedule inputs are unavailable |
| slack_basis | enum | conditional | `DISTRIBUTION_MEDIAN`, `PARTIAL_FALLBACK`, `TIMETABLE_ONLY` |
| slack_component_sources | object | conditional | Per-component audit object for D1, D2 and transfer: raw median, effective median used for slack, source observation/prior ID, provenance, selected quality, substitution/transform code (`NONE`, `MISSING_COMPONENT_DEFAULT`, `STALE_SAFE_DIRECTION`) and fallback version |

Canonical `evaluated_input_hash` input list, in a stable schema-versioned order:

1. `journey_id`, `evaluation_id` schema version and service timezone.
2. Train 1 and Train 2 namespaced run IDs, route signatures, evidence-kind enums, selected station codes, observation/forecast/prior IDs (including Train 1 forecast input observation lineage), source times, fetch times, payload hashes, selected source quality, forecast/prior validation versions and validity windows, Train 1 residual-profile version, and the sample-validity rule version. These fields bind every selected item to the exact journey run and target transfer event.
3. Schedule snapshot ID, exact Train 1 arrival instant, exact Train 2 departure instant and boarding cutoff seconds.
4. Train 1/Train 2 distribution family, method, full parameters/quantiles, provenance, and `train1_quantile_sampling_method` when L3 is selected.
5. Transfer distribution family, `mu_log`, `sigma_log`, arithmetic summary and transfer-profile version.
6. Model version, caution level, policy version and canonical policy-config snapshot hash.
7. Monte Carlo sample count, random seed, PRNG algorithm/version and sampling-dependence assumption.
8. Calibration status and calibrator version when calibration is selected.
9. Sample-validity rule version.

The `prediction_output_hash` also includes `p_miss_raw`, `p_miss_calibrated`, `p_miss_used`, sample counts/diagnostics and, when slack is computed, `remaining_slack_seconds`, `slack_basis` and each component's source/substitution label; these are outputs, not prediction-driving inputs.

Do not include volatile `evaluated_at` in the input hash; it is audit metadata, not a prediction-driving value. A schema change that alters canonicalization increments the hash schema version.

### AlertEvent / Outbox

| Field | Type | Required | Notes |
|---|---|---:|---|
| alert_id | string | yes | Stable logical event identity; equals the event-specific ID below |
| event_kind | enum | yes | `RISK_TRANSITION`, `CONFIDENCE_WARNING`, `LIFECYCLE_TRANSITION`, `COOLDOWN_REMINDER`, `HARD_FACT_EVIDENCE` |
| transition_id | string | conditional | Required for risk transition; SHA-256 definition in alert policy §7 |
| idempotency_key | string | yes | `SHA256(ENCODE("EVENT", event_kind, alert_id))`; stable across retries |
| journey_id | string | yes | Parent journey |
| trigger_kind / trigger_id | enum/string | conditional | `PREDICTION`, `HARD_FACT`, `USER_COMMAND`, `OUTCOME_EVIDENCE` or `SYSTEM`, paired with its stable source/command ID; risk transitions use only PREDICTION or HARD_FACT |
| hard_fact_id | string | conditional | Stable accepted source-fact identity for a hard-fact-driven transition or `HARD_FACT_EVIDENCE` record; vocabulary, identity station and ID are pinned in alert policy §5 |
| identity_station_code | string | conditional | Always equals the Journey's canonical `transfer_station_code`; this fixed journey-scoped anchor is included in `hard_fact_id` for every hard-fact type |
| event_station_code | string | no | Actual normalized station associated with the source event, when supplied; audit evidence only and excluded from `hard_fact_id` identity |
| hard_fact_type | object | conditional | `{train_role, operational_event_type, normalized_reason_code}` using exact enums/mapping in alert policy §5; includes `TRAIN2 + TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE` only with terminal-at-transfer and required-onward-leg proof; unknown tuples are rejected before event creation |
| hard_fact_evidence_id | string | conditional | Required only for `HARD_FACT_EVIDENCE`; equals `alert_id` and uses alert policy §5 formula; event is audit-only/non-notifying |
| notification_group_id | string | conditional | Immutable parent NotificationGroup ID; all grouped members are committed with the group aggregate in one logical transaction (Case 9) |
| from_tier / to_tier | enum | conditional | Only for risk transitions |
| from_lifecycle / to_lifecycle | enum | conditional | Only for lifecycle transitions |
| from_confidence / to_confidence | enum | conditional | Only for confidence events |
| reason_code | string | yes | Deterministic reason |
| triggering_observation_ids | string[] | conditional | Sorted unique source observations that caused a confidence transition |
| reminder_due_at_utc | datetime | conditional | Required for cooldown reminder identity |
| prediction_id | string | no | Exact prediction evidence snapshot when one exists |
| created_at | datetime | yes | UTC |
| delivery_status | enum | yes | `PENDING`, `SENT_TO_SNS`, `RETRYING`, `DEAD_LETTERED`, `SUPPRESSED` |
| attempts | integer | yes | Delivery attempt count |
| ttl_epoch | integer | no | Dedup/outbox cleanup; application still checks logical expiry |

For hard-fact records, `identity_station_code` is always copied from the immutable Journey `transfer_station_code`; never derive it from the provider's event station or the polling station. `event_station_code` preserves the reported event location separately and is not an identity input.

`alert_id` is `transition_id` for `RISK_TRANSITION`, `lifecycle_event_id` for `LIFECYCLE_TRANSITION`, `confidence_event_id` for `CONFIDENCE_WARNING`, and `reminder_event_id` for `COOLDOWN_REMINDER`, or `hard_fact_evidence_id` for `HARD_FACT_EVIDENCE`, with the formulas in `alert-policy.md` §§5 and 7. A NOT_SURE presentation does not create a risk-tier AlertEvent. If a data-gap notification is enabled, it is a distinct `CONFIDENCE_WARNING` event and cannot change the underlying risk tier. A Case 9 notification group contains the exact two applicable logical transition records when both lifecycle and risk state change, and is delivered as exactly one passenger-facing message. A `HARD_FACT_EVIDENCE` record is audit-only and is never delivered.

### NotificationGroup

A notification group is the indivisible delivery aggregate for one passenger-facing message that may represent multiple logical AlertEvents (notably the two Case 9 transitions).

| Field | Type | Required | Notes |
|---|---|---:|---|
| notification_group_id | string | yes | Deterministic group identity from alert policy §7 |
| journey_id | string | yes | Parent journey |
| expected_event_ids | string[] | yes | Sorted, unique, immutable complete membership list |
| expected_event_count | integer | yes | Must equal `len(expected_event_ids)`; Case 9 is 2 when both states change, otherwise 1 |
| payload_version | string | yes | Immutable renderer/template version |
| payload_hash | string | yes | SHA-256 of canonical group payload inputs and ordered member event IDs |
| group_state | enum | yes | `PENDING`, `CLAIMED`, `PUBLISH_ACCEPTED`, `RETRYABLE`, `DEAD_LETTERED` |
| lease_owner / lease_expires_at | string/datetime | conditional | Atomic group-level worker lease |
| attempts | integer | yes | Group publish attempts, not per-member partial attempts |
| sns_message_id | string | no | Transport acknowledgement when returned |
| updated_at | datetime | yes | UTC |

The group record and all expected AlertEvent records are created in one logical transaction before notification work is published. Workers claim and process the group, never individual members of a grouped message. Before publishing, the worker loads the complete immutable `expected_event_ids` set and verifies that every member exists, belongs to the group and is still eligible; an incomplete or mismatched group is not sent and is left for recovery/alerting. The renderer creates one payload from the full ordered member set. Group state and every member's transport status are updated atomically after SNS accepts the payload. A crash after SNS acceptance but before the acknowledgement transaction may cause a retry of the same complete group (at-least-once transport), but must never split one group into separate partial passenger messages. No global exactly-once transport guarantee is made.

### ProviderUsage / QuotaReservation

| Field | Type | Required | Notes |
|---|---|---:|---|
| provider_namespace | string | yes | Provider identity |
| usage_period | string | yes | Provider-defined month/period after Phase 1 verification |
| configured_hard_cap | integer | yes | Verified or deliberately configured cap |
| soft_cap | integer | yes | Initial 80% planning threshold |
| reserved_calls | integer | yes | All local reservations, including outbound attempts that later fail |
| successful_calls | integer | yes | Successful responses |
| failed_calls | integer | yes | Failed outbound attempts |
| updated_at | datetime | yes | UTC |

Each QuotaReservation has:

- `reservation_id = SHA256(provider_namespace | usage_period | train_run_id | scheduled_slot_utc | attempt_no)`.
- `train_run_id`, `scheduled_slot_utc`, `attempt_no`, `request_state`, `reserved_at`, and provider request/correlation ID if returned.
- Atomic logical invariant: in one conditional transaction, insert a reservation only if absent and increment `reserved_calls` only if it remains below the hard cap.
- A duplicate invocation with the same reservation ID must not increment usage or issue a second outbound request. A new retry request increments `attempt_no` and consumes a new reservation. Reservation state progresses through `RESERVED`, `IN_FLIGHT`, then `SUCCEEDED` or `FAILED`; recovery from an expired ambiguous in-flight lease uses a new attempt number/reservation rather than replaying an outbound call under the old reservation ID. Every reservation has a lease expiry and the state transition is conditional on its current state/version; the physical lease worker and concurrency test are Phase 2.
- A blocked reservation does not increment usage and causes no provider request. After reservation, failed requests count locally unless verified provider semantics prove otherwise.

### JourneyOutcome

| Field | Type | Required | Notes |
|---|---|---:|---|
| outcome_id | string | yes | Immutable outcome ID |
| journey_id | string | yes | Parent journey |
| actual_train1_arrival | datetime | no | UTC actual arrival at transfer |
| actual_train2_departure | datetime | no | UTC actual departure from transfer |
| outcome | enum | yes | `CONNECTION_MADE`, `CONNECTION_MISSED`, `TRAIN1_FAILED`, `TRAIN2_UNAVAILABLE`, `UNKNOWN` |
| evidence_source | string | yes | Provider, timetable, replay or passenger confirmation |
| provenance | enum | yes | `LIVE`, `ESTIMATED`, `REPLAY`, `SIMULATED` |
| recorded_at | datetime | yes | UTC |

### AlternativeService

Each candidate next service contains:

- `train_run_id`, `train_number`, `operator_namespace`, `departure_station_code` (the transfer station), `destination_station_code` (the journey destination inferred from Train 2 route), `scheduled_departure_at`, `scheduled_arrival_at` when known, and `schedule_snapshot_id`.
- `estimated_passenger_ready_at` and its provenance, derived from conservative Train 1 arrival plus transfer duration.
- `boarding_cutoff_seconds`, `feasible` boolean and `feasibility_reason_code`.
- `option_kind`: `EARLIEST_FEASIBLE` or `SAFER_OPTION`.
- Only services with a departure later than the conservative passenger-ready instant plus boarding cutoff can be marked feasible. Alternatives must be derived only from schedule evidence available at the prediction/evaluation time, not future timetable corrections. Never invent a service when timetable data is missing.

## 3. Normalized enums

### Train operational state

`NOT_STARTED`, `RUNNING`, `DELAYED`, `CANCELLED`, `DIVERTED`, `SHORT_TERMINATED`, `ARRIVED`, `DEPARTED`, `UNKNOWN`.

`STALE` is not a train operational status; it belongs to observation quality/data confidence. Station code and event type must establish which station an ARRIVED/DEPARTED status refers to. The normalization thresholds and provider mapping are verified in Phase 1.

### Journey lifecycle

`PENDING_VALIDATION`, `ACTIVE`, `MISSED`, `COMPLETED`, `CANCELLED`, `INVALID`.

### Risk tier

`FINE`, `WATCH`, `ACT_NOW`, `CLEARED`.

### Presented tier

`FINE`, `WATCH`, `ACT_NOW`, `CLEARED`, `NOT_SURE`.

### Data confidence

`HIGH`, `DEGRADED`, `STALE`, `UNAVAILABLE`.

### Provenance

`LIVE`, `ESTIMATED`, `REPLAY`, `SIMULATED`.

### Observation quality

`ACCEPTED`, `STALE`, `OUT_OF_ORDER`, `IMPLAUSIBLE`, `SCHEMA_INVALID`, `MISSING_FIELDS`, `REJECTED`.

### Poll result

`SUCCESS`, `TIMEOUT`, `RATE_LIMITED`, `PROVIDER_ERROR`, `QUOTA_BLOCKED`, `INVALID_PAYLOAD`.

## 4. API contracts (logical; transport schema finalized in implementation)

### `POST /v1/journeys`

Request:

```json
{
  "train1_number": "12675",
  "service_date": "2026-12-20",
  "transfer_station_code": "KPD",
  "train2_number": "12637",
  "familiarity": "FIRST_TIME",
  "extra_time_required": true,
  "caution_level": "BALANCED",
  "notification": { "channel": "EMAIL", "endpoint": "<protected-input>" }
}
```

Successful response (illustrative):

```json
{
  "journey_id": "<generated-id>",
  "lifecycle_status": "ACTIVE",
  "risk_tier": "FINE",
  "presented_tier": "FINE",
  "validation": "VALID",
  "scheduled_buffer_seconds": 1500,
  "schedule_snapshot_id": "<immutable-snapshot-id>",
  "monitoring": "REGISTERED"
}
```

Notification endpoint is optional and separate from the six risk inputs. It must be validated for the chosen channel, stored only through a protected reference, encrypted at rest and excluded from logs/events. Never log the raw endpoint.

### `GET /v1/journeys/{journey_id}`

Illustrative response; values are examples, not accuracy claims:

```json
{
  "journey_id": "<generated-id>",
  "lifecycle_status": "ACTIVE",
  "risk_tier": "WATCH",
  "presented_tier": "WATCH",
  "data_confidence": "DEGRADED",
  "confidence_reason_codes": [],
  "last_confirmed_risk_tier": "WATCH",
  "last_evaluated_at": "2026-12-01T05:00:00Z",
  "risk": {
    "p_miss_raw": 0.34,
    "p_miss_calibrated": null,
    "p_miss_used": 0.34,
    "calibration_status": "NOT_CALIBRATED",
    "lower": null,
    "upper": null,
    "prediction_id": "<prediction-id>"
  },
  "freshness": {
    "train1": {
      "provenance": "LIVE",
      "source_observed_at": "2026-12-01T04:57:00Z",
      "fetched_at": "2026-12-01T04:58:00Z",
      "age_seconds": 180,
      "age_basis": "SOURCE_OBSERVED_AT"
    },
    "train2": {
      "provenance": "ESTIMATED",
      "source_observed_at": "2026-12-01T04:56:00Z",
      "fetched_at": "2026-12-01T04:58:00Z",
      "age_seconds": 240,
      "age_basis": "SOURCE_OBSERVED_AT"
    }
  },
  "slack": {
    "remaining_slack_seconds": 540,
    "slack_basis": "PARTIAL_FALLBACK",
    "component_sources": {
      "train1_delay": "LIVE_MEDIAN",
      "train2_delay": "ZERO_SUBSTITUTION",
      "transfer_time": "ESTIMATED_MEDIAN"
    }
  },
  "reason_codes": ["BUFFER_SHRINKING", "TRAIN1_DELAYED"],
  "next_services": []
}
```

The response keeps lifecycle, underlying risk, data confidence and user presentation separate. `NOT_SURE` appears only as `presented_tier` and never overwrites `risk_tier` or `last_confirmed_risk_tier`. Risk/probability values may be null when no available PredictionSnapshot exists; lifecycle, last confirmed risk and confidence fields remain present. When the last confirmed risk is ACT_NOW or lifecycle is MISSED, retain that presentation and include a stale-data confidence warning.

### `DELETE /v1/journeys/{journey_id}`

Maps the journey lifecycle to `CANCELLED`. Shared TrainRun polling continues if another active journey still depends on that run.

## 5. Data contract invariants

- All persisted timestamps are timezone-aware UTC instants; retain origin-local service date and station IANA timezone.
- Train numbers are strings to preserve leading zeros and provider formatting.
- A source observation never overwrites a newer accepted observation.
- Malformed/implausible observations are auditable but not used as trusted state or usable evaluation inputs.
- `LIVE`, `ESTIMATED`, `REPLAY` and `SIMULATED` must never be conflated.
- Unknown platform increases transfer-time uncertainty; it must not be silently replaced by “same platform”. Arrival and departure platforms are distinct.
- An unavailable field is `null`/unknown, not zero.
- Prediction snapshots are immutable and store every value needed for deterministic replay.
- A repeated evaluation identity cannot increment confirmation counters or emit a duplicate logical event.
- A stale live observation cannot be used as current prediction evidence; an eligible validated prior may substitute only within its recorded validation window and yields ESTIMATED evidence with confidence no higher than DEGRADED.
- Every AlertEvent event_kind has a deterministic event identity; Case 9 grouped transitions are one passenger-facing notification even when two logical state-transition events are stored.
- Confidence presentation does not mutate lifecycle or risk-tier state.
- Full provider-payload retention and ML ingestion remain disabled until provider terms are reviewed and explicitly approved.
