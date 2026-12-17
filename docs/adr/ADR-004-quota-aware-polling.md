# ADR-004: Quota-aware polling and atomic reservations

**Status:** Logical contract accepted; physical implementation and concurrency evidence deferred to Phase 2.

## Context

The supplied blueprint records a 500-request/month free allowance, but cap, reset time, billing timezone, counting semantics and endpoint fan-out must be verified in Phase 1. Concurrent Lambda invocations and scheduler retries must not oversubscribe the provider allowance or double-count the same poll event.

## Decision

- Reserve quota before every outbound request using a deterministic reservation ID: `SHA256(provider_namespace | usage_period | train_run_id | scheduled_slot_utc | attempt_no)`.
- The logical atomic operation conditionally inserts the reservation only if absent and increments `reserved_calls` only when below the configured hard cap.
- Duplicate invocation for an existing reservation ID reuses its state and does not increment usage or send a second outbound call.
- A blocked attempt does not increment usage and does not call the provider.
- Once reserved, a new outbound attempt counts locally even if it fails, unless verified provider terms show that failed attempts are not counted.
- A retry that makes a new outbound call increments `attempt_no` and consumes a new reservation.
- Reservation state progresses `RESERVED` → `IN_FLIGHT` → `SUCCEEDED` or `FAILED`; lease expiry and state/version transitions are conditional. An ambiguous expired `IN_FLIGHT` lease is recovered with a new attempt number and reservation, never by sending again under the old identity. Physical lease recovery is Phase 2.
- A configurable soft stop initially pauses low-priority polling at 80% of the verified hard cap. This is a design setting, not a provider guarantee.
- Phase 1 uses a project-level hard cap of 30 manual outbound RailRadar request attempts across all probes, including failures and retries. The full ledger and stop conditions are defined in `docs/specification/phase-0-foundation.md` §6. Continuous polling and automated retries are prohibited in Phase 1.

## Consequences

- The design is safe by construction against duplicate scheduled invocations at the logical contract level.
- DynamoDB conditional transaction, crash recovery and concurrent Lambda/load tests are mandatory Phase 2 evidence.
- Phase 1 uses a manually tracked probe budget and does not start continuous collection.
