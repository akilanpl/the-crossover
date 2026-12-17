# Phase 2 — Data Flow

## Observation path

1. A provider-shaped mapping arrives (in Phase 2: scripted fakes or
   checked-in synthetic fixtures only).
2. `observations.normalize_observation` validates identity, timestamps,
   delay (absent stays None; non-finite NaN/±inf rejected with
   `delay_non_finite`, never zeroed), platforms and provenance; unfamiliar
   statuses become UNKNOWN with the original string kept. Quality is
   assigned: ACCEPTED, STALE (older than 25 min), or MISSING_FIELDS for
   auditable gaps; structural defects yield SCHEMA_INVALID/MISSING_FIELDS
   rejection.
3. `observations.apply_observation` compares source-time basis (fetch time
   when source time is missing, flagged) against the run's latest accepted
   evidence. Older evidence is recorded OUT_OF_ORDER and never overwrites
   state; identical evidence is a duplicate no-op. Train-state changes fold
   through the lifecycle guard, so UNKNOWN never downgrades known state
   and terminal states stay sticky; LIVE/ESTIMATED evidence marks the run
   provider-derived (sticky) for the retention gate. Acceptance and
   application are separate, independently tested operations.
4. The registry fans the accepted observation out to every attached ACTIVE
   journey with retryable at-least-once delivery (claimed before the
   evaluator runs, marked delivered only after it succeeds); each journey
   keeps its own evaluation context (shared polling never means shared
   passenger state).
5. Journey lifecycle moves only on explicit transitions with optimistic
   version checks (PENDING_VALIDATION → ACTIVE/INVALID → terminal outcomes).

## Polling path (interfaces ready, live access disabled)

Due-run sweeper → `QuotaManager.reserve` (attempt identity, caps) →
`begin_request` (IN_FLIGHT + lease) → provider call (future phases) →
`complete` (tally) or expiry `recover_expired` (fresh attempt number, never
a reused identity). No live calls exist in this phase.

## Retention path

Every persistence write crosses a policy check (`GuardedStore` for
ephemeral in-memory state, grant-gated `DynamoOperationalStore` for
persistent state) and raw provider bodies are refused by shape.
Non-provider operational facts are allowed; provider-derived persistent
state additionally requires an explicit permission grant (none exists);
cache, history, archive, ML and exception-fact writes are denied by
default and raise `PolicyDenied`.
