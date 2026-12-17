# ADR-001: Shared train-run monitoring

**Status:** Accepted.

## Context

Polling once per passenger duplicates provider requests and can exceed the supplied provider quota. Passenger-specific risk still varies by connection, station platform, familiarity, extra-time preference and caution.

## Decision

- Poll once per unique train run identified by `provider_namespace + operator_namespace + train_number + service_date`.
- A newly accepted train observation re-evaluates every active journey attached to that TrainRun.
- Keep journey-specific prediction and alert state separate; shared polling never means shared passenger probability.
- Poll reservations use provider usage period, train_run_id, scheduled UTC slot and attempt number as a deterministic idempotency key.

## Consequences

- Duplicate schedule invocations cannot make duplicate outbound calls for the same reservation attempt.
- The physical scheduler may be one EventBridge schedule per run or a global due-run sweeper; Phase 2 chooses based on observed run count and lifecycle complexity.
- Each journey's immutable PredictionSnapshot records its own schedule, transfer distribution, caution and probability inputs.
