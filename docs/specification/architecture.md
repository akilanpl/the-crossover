# Fog Mode — Logical Architecture

## 1. Architecture principles

- Event-driven, serverless-first deployment on AWS.
- Poll and store train state once per unique namespaced train run, then evaluate all journeys that depend on it.
- Separate provider ingestion from deterministic railway logic, probabilistic prediction, alert policy and notification delivery.
- Persist operational state in DynamoDB; archive replayable, policy-approved history in S3.
- Python domain core runs locally and in tests without AWS or provider network calls.
- Provider, clock, persistence, scheduler and notification adapters sit outside the domain core.
- Every important value carries provenance, source timestamps and data-quality metadata.

## 2. Proposed runtime components

| Component | Responsibility | Trigger |
|---|---|---|
| Journey API | Register, retrieve and deactivate journeys; validate request shape | API Gateway |
| Journey service | Route/order validation, scheduled buffer, user preferences | Journey API Lambda |
| Timetable adapter | Read versioned per-station schedules and route sequence | Journey registration / alternative search |
| Train-run registry | Maintain one record per namespaced train run and due/active state | Journey registration / lifecycle |
| Poll scheduler | Invoke the poller for active train runs, not individual passengers | EventBridge Scheduler or global due-run sweeper |
| Provider adapter | Call RailRadar, handle timeout/rate errors, normalize source payload | Poller Lambda |
| Quota manager | Atomically reserve and record each outbound provider attempt | Before provider request |
| State estimator | Freshness-weighted update, variance growth, anomaly/staleness flags | After observation ingestion |
| Forecast service | L0/L1/L2 and optional L3 Train 1 arrival distributions; Train 2 departure baseline | Monitoring cycle |
| Transfer-time service | LogNormal transfer distribution from platform/familiarity/extra-time inputs | Prediction cycle |
| Joint probability engine | Reproducible Monte Carlo `P(miss)` computation | Prediction cycle |
| Alert policy engine | Hard overrides, usable-evaluation confirmation, tiers, confidence presentation, hysteresis, cooldown | After probability / state update |
| Alert outbox | Persist pending notification with idempotency key | Alert transition |
| Notification worker | Publish approved alert payload to SNS; retry failures | SQS/EventBridge worker (deployment choice) |
| Alternative service engine | Select earliest feasible and safer next services | Act Now / missed connection |
| Outcome evaluator | Compare predicted and actual train outcomes; append forecast error | New station evidence / journey completion |
| Replay/backtest runner | Replay timestamped observations with no future leakage; calculate metrics | CLI / offline job |

## 3. AWS service mapping

| AWS service | Fog Mode responsibility | What it must not decide |
|---|---|---|
| EventBridge Scheduler | Time-based invocation of train-run monitoring work | Train status, probability or alert tier |
| Lambda | Run provider adapters and application services | Persist long-lived state in local disk or memory |
| DynamoDB | Journey/train-run state, observations metadata, prediction/alert state, quota reservations | Long-term bulk data lake or ML dataset archive |
| S3 | Approved archival, replay fixtures, datasets and model artifacts | Operational alert state transitions |
| SNS | Deliver notification messages to subscribed endpoints | Whether a notification should be sent |
| SQS + DLQ | Buffer notification work and capture repeated processing failures | Replace application idempotency logic |
| API Gateway | Public application API surface | Domain validation outside the application service |
| CloudWatch | Logs, metrics, alarms and operational visibility | Be the only record of business state |
| Secrets Manager | Store provider credentials | Be a general configuration/database store |
| IAM | Least-privilege service access | Broad wildcard access for convenience |

## 4. End-to-end flow

### A. Journey registration

1. Passenger sends `POST /v1/journeys` to API Gateway.
2. Journey API Lambda validates request types, six journey-risk inputs and optional notification preference separately.
3. Journey service obtains the selected versioned timetable through the timetable adapter (source and required fields are verified in Phase 1).
4. It confirms both trains stop at the transfer station, Train 1 arrival precedes Train 2 departure, station timezone/service date are consistent and scheduled connection is valid.
5. It writes the Journey record and attaches it to two shared TrainRun records keyed by provider namespace, operator namespace, train number and origin service date.
6. The train-run registry ensures there is one active logical polling schedule per unique run (or one global due-run sweep); duplicate schedule creation is idempotent.
7. It returns the journey ID and initial lifecycle/risk state. No alert is sent merely because a journey was registered.

### B. Train-run monitoring and atomic quota reservation

1. EventBridge Scheduler or the selected sweeper invokes `TrainRunPoller` for a due train run with a deterministic `scheduled_slot_utc` and `attempt_no`.
2. Poller reads train-run state and determines whether polling is still necessary.
3. Quota manager derives `reservation_id = SHA256(provider_namespace | provider_usage_period | train_run_id | scheduled_slot_utc | attempt_no)`.
4. Before the external call, quota manager atomically inserts the reservation and increments reserved usage in one conditional transaction only if no reservation with that ID exists and `reserved_calls < configured_hard_cap`.
5. A duplicate invocation for the same reservation returns the existing reservation and cannot issue a second outbound request. A blocked reservation does not increment usage and does not call the provider. If the worker crashes with an ambiguous expired in-flight reservation, recovery uses a new `attempt_no` and a new reservation (counting another possible outbound attempt) rather than reusing the old identity. A new outbound retry increments `attempt_no` and requires a new reservation.
6. Once reserved, the local quota counter counts the attempt even if it times out, errors or receives a rate limit unless verified provider semantics establish different accounting. The Phase 2 implementation must test the transaction under concurrency.
7. Provider adapter fetches the selected train run and records `fetched_at`, source timestamp if supplied, request ID if available, endpoint name and a sanitized payload hash. Raw full payload is retained only after provider terms permit it.
8. Validator normalizes operational status, station progression, delay, ETA and separate arrival/departure platform fields. Invalid or implausible input is stored as rejected evidence, not accepted state.
9. State estimator updates current state and uncertainty using source age/reliability. `fetched_at` fallback must be marked and cannot produce HIGH confidence.
10. Poller queries all active journeys associated with the train run and evaluates each connection using the per-train selected evidence: fresh accepted live observations or eligible validated priors; stale live observations are not selected as current inputs.
11. Predictor constructs Train 1 arrival-delay, Train 2 departure-delay and passenger transfer-time distributions, then computes a seeded Monte Carlo `P(miss)`.
12. Alert policy evaluates the unique evaluation ID, sample validity, freshness and risk counters. Duplicate evaluation IDs are no-ops. Unusable evaluations reset confirmation counters.
13. Risk, lifecycle and confidence transitions are committed with an optimistic Journey `state_version` condition and conditional outbox inserts using their event-kind-specific deterministic IDs. Case 9 writes the risk and lifecycle event records atomically under one `notification_group_id`; the delivery layer emits one combined passenger message for the group. A conditional conflict causes a re-read and re-evaluation.
14. Only after the logical outbox commit is notification work published/queued. Retries preserve event IDs and notification-group identity. Persist prediction snapshot, train-run state, quota result and operational metrics.

### C. Notification delivery and recovery

1. The notification worker claims a `NotificationGroup` aggregate under one conditional group-level lease; an ungrouped event is represented by a one-member group. The worker does not independently claim or publish individual members of a grouped message.
2. Load exactly the immutable sorted `expected_event_ids` recorded on the group. Verify that the full expected count is present, every event references this group, and all members are eligible. A missing, extra or mismatched member blocks publication and raises a recoverable consistency error; never render the currently pending subset.
3. Render one immutable payload from the complete member set and verify its `payload_hash`. Publish that single payload once for the group to the Fog Mode SNS topic.
4. After SNS accepts the payload, atomically update the group to `PUBLISH_ACCEPTED` and all member transport statuses using a conditional transaction tied to the group lease/version. If a crash occurs after SNS acceptance but before this transaction, retry the same complete group payload; a duplicate complete message is possible, but a split/partial message is not.
5. Repeated delivery attempts preserve the same member event IDs, group ID, payload version and payload hash. Do not claim globally exactly-once email/SMS delivery. `HARD_FACT_EVIDENCE` events are audit-only and are never enqueued for passenger delivery.
6. Repeated failures go to a DLQ and raise a CloudWatch alarm.
7. Because DynamoDB and SQS/SNS cannot commit atomically, a Phase 11 outbox sweeper must periodically find stale `PENDING` groups and re-enqueue the complete group. The sweeper's selection lease, age threshold and max delivery attempts are configuration-backed and tested before production deployment.

### D. Outcome feedback

When Train 1 reaches/clears the transfer station or the connection window ends, store actual arrival/departure evidence in a JourneyOutcome. Compare actual outcome against immutable prediction snapshots and append forecast error. Passenger “Did you make it?” can be an additional label, not the only source of truth.

## 5. Scheduling decision and lifecycle

**Logical grain: one poll schedule per unique namespaced TrainRun, not per passenger.** The key is `provider_namespace + operator_namespace + train_number + service_date`.

When many passengers monitor the same run, they share the poll. One accepted observation triggers re-evaluation of all affected active journeys. Each journey retains its own transfer distribution, caution, probability and alert state.

The physical scheduling mechanism is deliberately open until Phase 2: per-run EventBridge schedules or one global scheduled sweeper scanning due runs. Whichever is selected must own schedule creation, updates, deletion, orphan cleanup and duplicate-trigger safety. Do not assume per-run schedules are mandatory. The blueprint's 5–10-minute interval is a desired target only; actual cadence is quota-controlled.

## 6. Logical deployment topology

```mermaid
flowchart TD
    U[Passenger / Demo Client] --> APIGW[API Gateway]
    APIGW --> JL[Journey API Lambda]
    JL --> TT[Versioned Timetable Adapter]
    JL --> DDB[(DynamoDB operational state)]
    JL --> ES[EventBridge Scheduler / Due-run Sweeper]
    ES --> PL[TrainRun Poller Lambda]
    PL --> QM[Atomic Quota Reservation]
    QM --> RR[RailRadar API]
    RR --> VA[Validate and Normalize]
    VA --> SE[Freshness-aware State Estimator]
    SE --> DDB
    DDB --> PE[Prediction + Transfer + Monte Carlo]
    PE --> POL[Deterministic Risk + Confidence Policy]
    POL --> DDB
    POL --> OUT[Conditional Alert Outbox]
    OUT --> Q[SQS / Recovery Sweeper]
    Q --> NW[Notification Worker Lambda]
    NW --> SNS[Amazon SNS]
    SNS --> P[Passenger Email / Push]
    PL --> S3[(S3: approved history, replay, datasets, model artifacts)]
    PE --> S3
    PL --> CW[CloudWatch]
    NW --> CW
```

## 7. Operational boundaries

- **Synchronous user path:** journey validation and initial persistence; keep it quick and return an ID.
- **Asynchronous monitoring path:** train polling, prediction and notification work.
- **External dependency boundary:** RailRadar is wrapped by an adapter with timeouts, retries, schema validation and a fake implementation for tests.
- **Timetable boundary:** store immutable schedule snapshot ID and per-station schedule facts used for validation/alternatives; timetable source is a Phase 1 gate.
- **Pure domain boundary:** schedule math, state transitions, transfer-time distributions, Monte Carlo and alert policy must not import AWS SDK clients.
- **Storage boundary:** DynamoDB is the system of record for current operational state. S3 is the policy-approved archive/replay/model store.
- **Notification boundary:** domain code emits a typed notification request; SNS integration handles transport only.

## 8. Failure handling

| Failure | Required behaviour |
|---|---|
| Provider timeout/5xx | Bounded retry with backoff; do not overwrite latest valid state; mark freshness; reserved attempt counts locally |
| Provider 429/quota exceeded | Stop provider calls; preserve usage; use last-known data and confidence policy |
| Duplicate scheduled invocation | Same reservation/evaluation identities are no-ops; do not double-count a request or confirmation |
| Missing platform | Use a wider positive transfer-time distribution; disclose assumption |
| Stale observation | Exclude the stale live value from current inputs; use an eligible validated prior only within its validity window and label ESTIMATED/DEGRADED; otherwise the evaluation is unusable |
| Missing source timestamp | Use fetch-time only as a degraded fallback and record the age basis |
| Out-of-order observation | Reject/retain for audit; do not roll latest state backward |
| Implausible delay jump | Quarantine/down-weight pending corroboration; one spike cannot alone trigger escalation or hard override |
| DynamoDB conditional conflict | Re-read state and recompute; bounded retries; emit metric |
| Crash after outbox commit before publish | Phase 11 stale-PENDING sweeper re-enqueues with same event identity |
| SNS publish failure | Keep outbox pending; bounded retry; DLQ after configured attempts; alarm |
| Lambda crash | Retry according to invocation type; reservation/event/evaluation identities make repeated execution safe |

## 9. Security and privacy

- Use one IAM role per Lambda responsibility where practical.
- Limit DynamoDB actions to required tables/indexes and S3 actions to specific prefixes/buckets.
- Store RailRadar key in Secrets Manager; do not pass it in event payloads or logs.
- Redact phone/email and avoid storing passenger identity unless notification delivery requires it.
- Treat a passenger contact endpoint as personal data; encrypt at rest, verify ownership for email and restrict read access.
- Apply API authentication and rate limiting before real-user exposure; demo-mode exceptions must be explicitly scoped.
- Use KMS encryption for sensitive tables/buckets where configured.
- Do not archive raw provider payloads or use them for ML until provider terms are reviewed.

## 10. Deferred physical-design choices

Physical DynamoDB table/index layout, scheduler target permissions, Lambda packaging, SQS topology, outbox sweeper schedule, retention, alarms and IaC are finalized in implementation/deployment phases after access patterns and provider semantics are verified. The logical entity, quota, evaluation and idempotency contracts are in `data-contracts.md`.
