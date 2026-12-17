# The CrossOver — Phase 0 Foundation & Engineering Specification

**Specification:** v0.8 confidence-precedence and Train 1 missing-evidence correction candidate.  
**Status:** v0.8 corrections applied; one final targeted independent delta review and owner sign-off pending. Phase 0 remains OPEN.  
**Source baseline:** User-supplied workflow image and solution blueprint (original working title: Fog Mode, 17 Dec 2026), Development Roadmap, and independent Muse review artifacts dated 17 Dec 2026.

## 1. Product definition

The CrossOver helps a passenger taking two trains through a transfer station understand whether the connection is at risk and what next service is feasible. It explicitly accounts for patchy train updates and variable platform-transfer time.

### Core product promise

> Give the passenger an early, honest and actionable indication of connection risk by monitoring both trains, estimating transfer time, and communicating uncertainty instead of pretending stale data is current.

### User inputs

The journey-risk inputs are:

1. Train 1 number and local service date.
2. Transfer station.
3. Train 2 number.
4. Transfer-station familiarity: `REGULAR`, `OCCASIONAL`, or `FIRST_TIME`.
5. Whether extra time is needed: boolean.
6. Caution level: `RELAXED`, `BALANCED`, or `CAUTIOUS`.

Notification channel and destination are a separate delivery preference, not a seventh journey-risk feature. The destination is required only when a notification channel is enabled and must be handled as protected personal data.

The registration flow validates that both trains serve the transfer station in the correct order and that the scheduled connection is possible under the selected timetable snapshot before live monitoring begins.

### User-visible output

- Estimated chance of making the connection / chance of missing it, only when the input evidence supports a probability.
- Risk tier: `FINE`, `WATCH`, `ACT_NOW`, or `CLEARED`.
- `NOT_SURE` presentation when data is stale/unavailable and the remaining connection buffer is thin; it does not overwrite the underlying risk tier.
- A short deterministic reason explaining the two-train and transfer-time factors.
- Provenance and age for material readings: `LIVE`, `ESTIMATED`, `REPLAY`, or `SIMULATED`.
- Next-service options: earliest feasible service and a safer option using a conservative arrival/transfer estimate, when timetable data supports it.

## 2. Functional requirements

| ID | Requirement | Priority |
|---|---|---|
| FR-01 | Register a two-train journey with six journey-risk inputs; optionally attach a separate protected notification preference. | Must |
| FR-02 | Validate both train routes, transfer station and scheduled event order using a versioned timetable snapshot. | Must |
| FR-03 | Track Train 1 and Train 2 as independent live signals. | Must |
| FR-04 | Share provider polling by unique namespaced train run (`provider_namespace + operator_namespace + train_number + service_date`), not by passenger. | Must |
| FR-05 | Timestamp every observation with provider/source time when supplied and local fetch time. | Must |
| FR-06 | Normalize provider statuses and retain the raw status field plus a payload hash for audit; full-payload archival remains gated by provider terms. | Must |
| FR-07 | Calculate scheduled connection slack and boarding cutoff. | Must |
| FR-08 | Estimate Train 1 arrival delay at the transfer station using a forecast distribution or explicit L0 carry-forward baseline. | Must |
| FR-09 | Estimate Train 2 departure delay at the transfer station using the documented live-signal baseline and sampled uncertainty distribution; do not substitute a delay from another station without labelling it estimated. | Must |
| FR-10 | Estimate passenger transfer duration from station/platform/familiarity/extra-time inputs with a non-negative distribution. | Must |
| FR-11 | Calculate joint `P(miss)` from Train 1, Train 2 and transfer-time distributions using a recorded seed and reproducible sample procedure. | Must |
| FR-12 | Apply deterministic alert rules, hard overrides, unique usable-evaluation confirmation, hysteresis, cooldown and idempotent transitions. | Must |
| FR-13 | Present `NOT_SURE` when data confidence is `STALE` or `UNAVAILABLE` and estimated remaining median slack is at or below the configured thin-buffer threshold; preserve a prior `ACT_NOW`/`MISSED` presentation. | Must |
| FR-14 | Suggest next feasible service(s) when an immediate action is required and timetable evidence exists. | Must |
| FR-15 | Retain only provider data permitted by current terms and replay snapshots without future-data leakage. | Must, subject to provider terms |
| FR-16 | Atomically reserve and account for every outbound provider request attempt before sending it; deduplicate a repeated scheduled poll attempt. | Must |
| FR-17 | Record prediction-vs-outcome error when arrival/outcome evidence becomes available. | Should |
| FR-18 | Keep all simulated/replayed information visibly labelled as `REPLAY` or `SIMULATED`. | Must |

## 3. Non-functional requirements

- **Correctness:** Core domain calculations must be deterministic for fixed inputs, distribution parameters, sampling algorithm and random seed.
- **Auditability:** Every prediction records input snapshot IDs, source/fetch timestamps, schedule and policy snapshots, model versions, sampling seed and provenance.
- **Resilience:** Provider failures, duplicate invocations, retries and stale data must not silently corrupt journey state.
- **Quota safety:** Reservation must be atomic across concurrent workers and idempotent for duplicate invocations of the same scheduled attempt. The physical concurrency test belongs to Phase 2.
- **Security:** Provider credentials belong in Secrets Manager in AWS and ignored local environment files in development; never in source control or event payloads.
- **Least privilege:** Separate IAM roles by workload and grant only required table, bucket, secret, scheduler and SNS permissions.
- **Cost control:** Use bounded polling, short Lambda execution, small data retention windows and measured Monte Carlo sample counts.
- **Explainability:** Code owns probabilities, alert decisions and alternative selection. An LLM, if ever added, may only phrase a decision already made by deterministic code.
- **Reproducibility:** Replay runs can reconstruct the exact distributions, schedule instants, random stream, alert policy and probability consumed by the alert engine.

## 4. Scope boundaries

### In scope for the first coherent release

- One corridor, one selected transfer station, and one demonstrable train pair.
- Both train states and connection-specific transfer-time modelling.
- An L0/L1 deterministic baseline and L2 freshness-aware update.
- Joint Monte Carlo probability calculation.
- Fine/Watch/Act Now/Cleared risk policy, with Not Sure presentation.
- At least one next-service alternative path.
- Email notification and operational AWS deployment.
- Historical replay, case catalogue and a measurable backtest.

### Conditional / stretch

- L3 XGBoost quantile model, only if there is enough lawful per-run training data and it beats a held-out baseline.
- Correlated delay sampling, only if historical evidence justifies dependence modelling.
- Weather/visibility features, only if they improve held-out results and licensing permits use.
- Train 2 ML model, only if the dataset supports it; transparent live-signal baseline is valid otherwise.
- SMS and polished front end.

## 5. Core probability definition

Let:

- `A1_sched` = scheduled arrival instant of Train 1 at the transfer station.
- `D1` = sampled Train 1 arrival delay at the transfer station.
- `T_transfer` = sampled passenger transfer duration.
- `D2` = sampled Train 2 departure delay at the transfer station (positive means later departure).
- `D2_sched` = scheduled departure instant of Train 2 from the transfer station.
- `C_board` = boarding cutoff before Train 2's estimated departure.

A simulated sample is a missed connection when:

`A1_sched + D1 + T_transfer > D2_sched + D2 - C_board`

`P(miss) = missed_samples / valid_samples`

All instants are timezone-aware and normalized to UTC for computation. `C_board` is a configurable **3-minute initial assumption**, not a railway-wide fact; it is captured in each prediction snapshot and revisited against evidence.

### Train 1 delay distribution and selected-evidence scope

Every Train 1 input is selected for the exact `TrainRun` referenced by the journey. The selection key is the complete namespaced run identity: provider namespace, operator/service namespace, train number, service date, direction/route signature and transfer station. Evidence from another service date, direction, train run, operator namespace or route is never eligible merely because its train number or station matches. The selected route and timetable snapshot must place the evidence station on the same run at or upstream of the transfer stop: its ordered stop-sequence index must be less than or equal to the transfer-stop sequence index. Equality is explicitly allowed and means the evidence is for the transfer station itself; a lower index is an upstream station. This inclusive boundary is used consistently for Train 1 and Train 2 evidence selection.

1. A validated L3 forecast is eligible only when its immutable input lineage identifies the same namespaced `TrainRun`, route signature, transfer station, target arrival instant and schedule snapshot as the journey; its model validation scope and forecast-validity interval must cover that service. Sample its stored q10/q50/q90 distribution using `PIECEWISE_LINEAR_Q10_Q50_Q90_WITH_LINEAR_TAIL_EXTRAPOLATION_V1`, defined below. A forecast with missing or mismatched run lineage is not selected.

2. Otherwise use `TRAIN1_L0_CARRY_FORWARD_NORMAL`: select the newest `ACCEPTED` live observation for that exact run whose source age is at or below `STALE_AFTER_MINUTES=25`, whose station lies on the selected route with stop-sequence index less than or equal to the transfer-stop index (the transfer station itself is allowed), and whose station sequence/time ordering is valid. At the transfer station, use an explicit normalized arrival-delay-at-transfer value as the mean and mark it `LIVE`; when that field is absent, derive it only if both the actual arrival instant and matching scheduled arrival instant at that same transfer station are present, using `(actual_arrival_at - scheduled_arrival_at)` in minutes. If neither representation is available, the selected direct observation supplies no Train 1 mean: do not infer zero, reuse an older upstream observation, or mark the mean LIVE. Record `TRAIN1_ARRIVAL_DELAY_UNAVAILABLE` and proceed to step 4. For a selected observation strictly upstream of transfer, carry its normalized arrival-delay value forward as the transfer-arrival mean only when that value is present and valid; mark it `ESTIMATED`. Do not derive a transfer-arrival mean from upstream actual/scheduled instants, and do not fall back to an older observation when the newest selected upstream observation lacks the normalized delay value. Do not combine observations from separate runs or route branches.
3. Use a validated route/station residual profile for the exact selected route/transfer-station scope when available; otherwise use the explicit provisional `TRAIN1_BASELINE_SIGMA_MINUTES=10`. This is an engineering assumption, not an empirical claim. Record the residual-profile ID/version or provisional-config version in the PredictionSnapshot.
4. A stale Train 1 live observation is excluded from current prediction inputs. **The MVP does not substitute a Train 1 historical prior.** A Train 1 prior may be introduced only by a later versioned model method that defines its station/service/route scope, validation window, lineage and confidence cap. If no eligible L3 forecast and no usable mean from the newest accepted fresh live observation exist, Train 1's distribution is unavailable; do not substitute zero, borrow Train 2 evidence, or bypass an incomplete newest observation by selecting an older observation. Set `prediction_status=UNAVAILABLE`, `evaluation_usable=false`, add `TRAIN1_ARRIVAL_DELAY_UNAVAILABLE` to `unusable_reasons`, leave probability fields null, and reset all consecutive risk-confirmation counters. The slack-only fallback may use only the explicit missing-component default from alert-policy §6 and must not manufacture `P(miss)`.
5. Every selected Train 1 forecast/observation records its `train_run_id`, source observation/forecast ID, source time, fetch time, route signature, selected station, target transfer-arrival instant, quality and provenance. A value not directly observed at the transfer-station arrival is `ESTIMATED`, including a live upstream carry-forward.

#### Deterministic L3 quantile reconstruction

For every Monte Carlo draw, obtain `u` from the snapshot's recorded PRNG stream, where `0 <= u < 1`, and require all three quantiles to be finite with `q10 <= q50 <= q90` (ties are allowed). Convert signed delay quantiles to a sampled delay using the continuous piecewise-linear inverse-CDF approximation:

- If `u <= 0.5`: `Q(u) = q10 + ((u - 0.10) / 0.40) * (q50 - q10)`.
- If `u > 0.5`: `Q(u) = q50 + ((u - 0.50) / 0.40) * (q90 - q50)`.

This linearly interpolates between q10/q50/q90 and linearly extrapolates each end segment into the unmodelled 0–10% and 90–100% tails. Do not clip negative delay samples: early running is valid. The approximation is identified by the exact method name above, recorded as `train1_quantile_sampling_method` in PredictionSnapshot, and included in `evaluated_input_hash`. If a quantile is non-finite or the ordering check fails, the L3 forecast is ineligible and normal fallback selection proceeds; never silently sort or repair quantiles. This reconstruction is a deterministic approximation, not evidence that tail calibration is accurate; L3 remains conditional on held-out validation.

### Train 2 departure-delay distribution (initial live-signal baseline)

Train 2 does not require an ML model for the MVP. Use `TRAIN2_LIVE_CARRY_FORWARD_NORMAL`:

1. Select the newest accepted live observation for the exact Train 2 run and route only when its source age is at or below `STALE_AFTER_MINUTES=25` and its station stop-sequence index is less than or equal to the transfer-stop index. Equality is allowed. At the transfer station, use an explicit normalized departure-delay value as the mean and mark it `LIVE`; when that field is absent, derive the delay only if both the actual departure instant and the matching scheduled departure instant at that station are present, using `(actual_departure_at - scheduled_departure_at)` in minutes. If neither representation is available, this observation supplies no Train 2 mean: do not infer zero, reuse an older upstream value, or mark the mean LIVE. Record `TRAIN2_DEPARTURE_DELAY_UNAVAILABLE` and continue to the validated-prior fallback in step 4.
2. If the selected fresh accepted observation is strictly upstream of the transfer station (its stop-sequence index is lower than the transfer-stop index), carry its normalized delay forward as the mean at the transfer station only when that observation contains a valid normalized delay value. Mark the result `ESTIMATED`; do not imply that an upstream delay is a direct transfer-station observation. If the selected upstream observation also lacks a usable delay value, no live mean exists and the validated-prior fallback in step 4 applies. A stale live observation is excluded from current inputs and can be replaced only by the validated-prior rule in step 4.
3. Add uncertainty as the scheduled transfer-station departure approaches:

   `sigma2_minutes = sqrt(TRAIN2_BASE_SIGMA_MINUTES^2 + (TRAIN2_UNCERTAINTY_GROWTH_MINUTES_PER_HOUR * max(0, hours_until_scheduled_departure))^2)`

   Initial configurable values are `TRAIN2_BASE_SIGMA_MINUTES=3` and `TRAIN2_UNCERTAINTY_GROWTH_MINUTES_PER_HOUR=4`. These are provisional assumptions only and must be evaluated in replay/backtesting before any performance claim. The `prediction_status` is `UNAVAILABLE` if no Train 2 distribution can be constructed; in that case probability fields are null, a PredictionSnapshot records the unusable reason, and the alert policy may use only the component-wise slack fallback defined in `docs/specification/alert-policy.md` §6 for the NOT_SURE presentation decision.
4. If no usable live Train 2 mean can be derived because the latest live observation is stale, absent, or lacks the required departure-delay value, exclude that incomplete/stale observation from current prediction inputs and use a validated Train 2 station/service prior only when its validation record matches operator, station/service and evaluation window. Persist the prior ID, validation version and validity window. The prior is `ESTIMATED` and cannot yield confidence above `DEGRADED`. A prior may inform variance for a fresh live carry-forward only when the versioned model method explicitly records that combination; it may not silently replace a fresh observed mean. A selected direct-transfer observation missing the departure-delay value must not cause the system to fall back to an older upstream observation.
5. If no usable live mean and no eligible validated historical prior exist, Train 2's distribution is unavailable; do not create a zero-delay point mass. Set `prediction_status=UNAVAILABLE`, `evaluation_usable=false`, `unusable_reasons` includes `TRAIN2_DEPARTURE_DELAY_UNAVAILABLE`, probability fields are null, and all consecutive risk-confirmation counters reset. The slack-only fallback may affect only `NOT_SURE` presentation and must not manufacture `P(miss)`.

### Passenger transfer-time distribution

Use a **LogNormal** distribution so sampled transfer duration is strictly positive. Persist its log-space parameters (`mu_log`, `sigma_log`) and corresponding arithmetic mean/standard deviation in seconds. Convert an arithmetic mean `m > 0` and standard deviation `s > 0` using:

- `sigma_log^2 = ln(1 + (s / m)^2)`
- `mu_log = ln(m) - sigma_log^2 / 2`

Station/platform route, familiarity and extra-time preference determine `m` and `s`. Unknown or changed platforms widen `s`; they must not be silently treated as the same platform. Station-specific parameter estimation and validation are Phase 6 work. Any fallback station-size assumptions must be explicitly labelled `ESTIMATED` and versioned.

### Sampling and probability consumption

- Provisional online sample count: `MONTE_CARLO_SAMPLES=2000`.
- Provisional minimum usable sample count: `MIN_VALID_MONTE_CARLO_SAMPLES=1600` (80% of configured sample count; must not exceed configured count).
- Initial dependence assumption is independent sampling of Train 1 delay, Train 2 departure delay and transfer duration (`sampling_dependence=INDEPENDENT`). Correlated sampling is a stretch only when Phase 4/8 evidence justifies and validates it. Record this assumption in every snapshot.
- Offline convergence checks compare fixed-seed 2,000-sample and 10,000-sample runs on representative fixtures before the Phase 8 gate.
- Store the PRNG algorithm/version and seed. Reusing the same complete input snapshot, model/policy versions, sample count and seed must reproduce the same samples and `P(miss)` within the documented numeric tolerance.
- The alert engine consumes `p_miss_calibrated` only when calibration status is `CALIBRATED` and a valid calibrator version is recorded; otherwise it consumes `p_miss_raw`. Store the exact consumed value as `p_miss_used` and the calibration status. No calibrated value is implied merely because a field exists.
- A Monte Carlo draw is valid only when sampled `D1` and `D2` are finite numeric durations, sampled `T_transfer` is finite and strictly greater than zero, and both derived connection instants are finite representable UTC instants; otherwise exclude it and increment exactly one deterministic invalid reason (`NON_FINITE_DELAY`, `NON_POSITIVE_TRANSFER`, or `NON_FINITE_DERIVED_INSTANT`, in that precedence order). Negative `D1`/`D2` values remain valid because trains may run early; do not clip them to zero. If valid samples fall below the minimum, the evaluation is unusable and cannot advance alert confirmation counters.

### Model ladder (prediction only)

| Level | Method | Use |
|---|---|---|
| L0 | Current-delay carry-forward with explicit uncertainty distribution | Safe baseline when no validated history/model is available |
| L1 | Historical train/station profiles + transfer model + Train 2 live signal + Monte Carlo | First probabilistic implementation |
| L2 | Freshness-aware Bayesian/Kalman-style state update and anomaly/staleness treatment | Target MVP intelligence level if evidence supports it |
| L3 | XGBoost q10/q50/q90 Train 1 arrival-delay forecasts | Conditional enhancement when enough lawful data exists |

Alert policy is a separate, model-level-independent consumer of `p_miss_used`; it is not part of L2. Do not train a direct user-specific miss/no-miss classifier. Model train delays, then calculate user-specific outcomes from transfer and Train 2 distributions.

## 6. Data and source policy

- Primary live provider under evaluation: RailRadar.
- Provider data is third-party/crowd-sourced according to the supplied blueprint, not an official Indian Railways feed.
- Exact API field semantics, polling cost, limits and rights to retain raw/normalized readings or train ML models must be verified in Phase 1.
- Operational audit storage is limited to normalized fields, raw status strings and payload hashes until provider terms explicitly permit full-payload retention. Long-term raw archival and model-training ingestion remain disabled until terms are reviewed and documented.
- Official NTES can be used as a manual cross-check for the demo if helpful; do not assume a supported public developer API.
- Open-Meteo is optional and must pass licensing/use-case review plus backtest value review.

### Phase 1 manual probe budget (hard stop)

- Phase 1 is limited to **30 total outbound RailRadar requests** for the entire feasibility study, not 30 per endpoint or per day. Count every request attempt, including failed calls, schema probes, retries and rate-limited requests.
- Probes are manual, deliberate and one-at-a-time. Do not enable EventBridge, a continuous poller, background logger, automated retry loop or model-training collection in Phase 1.
- Maintain a probe ledger with UTC time, endpoint/purpose, train/run identifiers (not passenger identifiers), request attempt number, response outcome, request count before/after where visible, and sanitized field findings. Do not store full payloads unless current provider terms explicitly permit it.
- Stop when the 30-request budget is exhausted or earlier if provider limits/terms are unclear, quota counters behave unexpectedly, or the test risks affecting another user/account. Do not rotate accounts or credentials to extend the budget.
- This is a project-level Phase 1 safety budget; it does not replace the provider's verified monthly hard cap. Any additional live probing requires a new explicit project-owner decision after the first feasibility results.

## 7. Quota-management policy

The supplied blueprint records 500 RailRadar requests/month on the free tier and estimates roughly 144 requests for two trains polled every 10 minutes during a 12-hour journey window. These are planning figures, not live-verified facts.

1. Poll one unique namespaced train run once and share its state among all associated journeys.
2. Before every outbound provider request, create an idempotent quota reservation. The reservation identity is `provider_namespace + provider_usage_period + train_run_id + scheduled_slot_utc + attempt_no`.
3. The logical atomic invariant is: create the unique reservation and increment `reserved_calls` in one conditional transaction only when `reserved_calls < configured_hard_cap`. A duplicate invocation for the same reservation identity returns the existing reservation and does not increment or send a second outbound request.
4. A blocked reservation does not increment usage and must not call the provider. Once a reservation is made, the outbound request attempt counts against the local hard cap even on timeout, error or rate limit, unless verified provider documentation establishes different billing/counting semantics. Every retry that makes a new outbound request uses a new `attempt_no` and a new reservation.
5. Keep a hard cap equal to the verified provider limit. Never allow concurrent workers to oversubscribe it. The physical DynamoDB transaction and concurrency/load test are Phase 2 acceptance work.
6. Use a configurable soft stop (initial design: 80% of allowance) to pause low-priority/background polling and preserve a reserve for imminent journeys and controlled retries.
7. Prioritize by journey imminence, connection slack and current risk, not registration order alone.
8. Do not promise a 5–10-minute polling interval for every active train while on the free tier. The quota manager controls the actual cadence.
9. Never bypass provider limits by rotating accounts or credentials.

## 8. Initial alert policy summary

Balanced defaults are starting thresholds only and are versioned in `policy_version`:

- `FINE`: `P(miss) < 0.30` unless a hard fact applies.
- `WATCH`: `P(miss) >= 0.30` for two consecutive **distinct usable evaluations**.
- `ACT_NOW`: `P(miss) >= 0.60` for two consecutive distinct usable evaluations; hard facts bypass confirmation.
- `CLEARED`: after WATCH/ACT_NOW, `P(miss) < 0.15` for two consecutive distinct usable evaluations while recovery remains operationally possible.
- `NOT_SURE`: a presentation state when confidence is `STALE` or `UNAVAILABLE` and estimated remaining median slack is at or below `THIN_BUFFER_SECONDS=600`; it never overwrites the underlying risk tier or hides a prior `ACT_NOW`/`MISSED` state.

Caution thresholds:

| Caution | Watch | Act Now |
|---|---:|---:|
| Cautious | 0.20 | 0.45 |
| Balanced | 0.30 | 0.60 |
| Relaxed | 0.40 | 0.70 |

The exact per-train selected-evidence scope, usable-evaluation, confirmation-counter, thin-buffer and presentation rules are defined in `docs/specification/alert-policy.md` and this Section 5. A Train 2 validated-prior substitution yields an ESTIMATED/DEGRADED evaluation when all other usability predicates pass; it is not classified STALE merely because the latest live observation is stale. The MVP has no Train 1 historical-prior substitution. Initial same-tier cooldown is 15 minutes; worsening risk and hard facts are not blocked.

## 9. Acceptance metrics

Do not state “95% accurate” without a defensible metric and test set. Report:

- Lead time gained over naive baseline (minutes/stations) on journeys that truly missed.
- Precision and recall of Act Now.
- False-alarm rate per journey.
- Brier score and reliability/calibration curve once enough labelled outcomes exist.
- Not-Sure rate and subsequent outcome/coverage.
- Coverage of q10–q90 forecast intervals if L3 is trained.
- Data freshness, provider request consumption, failure/retry/DLQ metrics.

Metrics must include test-window dates, corridor, number of journeys and separation method (split by train run to avoid leakage).

## 10. Open questions and owners/gates

| Open item | Resolution phase | Required evidence |
|---|---|---|
| Hackathon rubric, deadline, demo/video length and submission format | Phase 1 / project admin | Official event material |
| Corridor, transfer station and representative train pair | Phase 1 | Valid routes, timetable and provider coverage |
| Timetable/route source, per-station scheduled arrival/departure, stop flags, cancellation/diversion fields and snapshot/version semantics | Phase 1 | Sanitized endpoint responses or a documented manual timetable source |
| RailRadar endpoint schema, request counting, cap, reset time/timezone and live field availability | Phase 1 | Sanitized sample responses and quota meter before/after probe |
| Whether one provider call can return multiple trains/runs | Phase 1 | Measured request probe and response evidence |
| RailRadar terms for operational caching, raw retention, redistribution and ML training | Phase 1 | Current terms and a permission matrix |
| API authentication, rate limiting, email endpoint verification and log redaction | Before real-user data / Phase 11 | Threat model and security test evidence |
| Service-date interpretation and IANA station timezone for chosen corridor | Phase 1 / Phase 3 | Timetable source semantics and overnight-run fixtures |
| Station platform graph / walk times | Phase 6 | Official map or explicitly labelled assumptions |
| Transfer distribution parameter estimation | Phase 6 | Route fixtures and measured/defensible assumptions |
| Train delay correlation | Phase 4 / Phase 8 | Empirical correlation test or documented independence assumption |
| XGBoost training-data sufficiency | Phase 4 / Phase 7 | Number of runs, coverage and held-out performance |
| Lambda model packaging choice | Phase 7 / Phase 11 | Reproducible package-size and cold-start test |
| Notification subscription/confirmation handling, including email confirmation UX | Phase 10 | Verified SNS subscription state and tested user-facing confirmation flow; SMS remains optional |
| India SMS setup | Phase 10 / Phase 11 | AWS account/regulatory prerequisites; email is default |

## 11. Phase 0 acceptance gate

Specification correction checklist (document completeness only; independent confirmation remains pending):

- [x] Product goal, user inputs, separate notification preference and output presentation are explicit.
- [x] In-scope and non-goal boundaries are explicit.
- [x] Two-train probability formula, both delay distributions, transfer distribution and sampling rule are documented.
- [x] Alert usable-evaluation, threshold, hard-fact, thin-buffer and stale-data rules are testable on paper.
- [x] Logical entities, replay-complete prediction snapshot and API contracts are documented.
- [x] Transition identity and quota-reservation invariants are documented logically.
- [x] All 16 workflow scenarios map to deterministic expected behaviour.
- [x] Phase 1 open items have evidence requirements.
- [ ] Independent Muse re-review accepts the corrections without unresolved Critical or Phase 0 High blockers.
- [ ] Project owner reviews and signs off the corrected specification.
- [ ] A dedicated private `akilanpl/the-crossover` GitHub repository is initialized and this reviewed Phase 0 package is committed.

**Current gate result: NOT CLOSED.** The v0.5 document corrections are present, but they are not yet independently verified or owner-approved. No code, continuous logger, ML training or AWS resources are part of this revision.
