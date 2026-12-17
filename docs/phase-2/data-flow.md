# Phase 2 — Data Flow

## Observation path

1. A provider-shaped mapping arrives (in Phase 2: scripted fakes or
   checked-in synthetic fixtures only).
2. `observations.normalize_observation` validates identity, timestamps,
   delay (absent stays None), platforms and provenance; unfamiliar statuses
   become UNKNOWN with the original string kept. Quality is assigned:
   ACCEPTED, STALE (older than 25 min), or MISSING_FIELDS for auditable
   gaps; structural defects yield SCHEMA_INVALID/MISSING_FIELDS rejection.
3. `observations.apply_observation` compares source-time basis (fetch time
   when source time is missing, flagged) against the run's latest accepted
   evidence. Older evidence is recorded OUT_OF_ORDER and never overwrites
   state; identical evidence is a duplicate no-op. Acceptance and
   application are separate, independently tested operations.
4. The registry fans the accepted observation out to every attached ACTIVE
   journey exactly once per observation; each journey keeps its own
   evaluation context (shared polling never means shared passenger state).
5. Journey lifecycle moves only on explicit transitions with optimistic
   version checks (PENDING_VALIDATION → ACTIVE/INVALID → terminal outcomes).

## Polling path (interfaces ready, live access disabled)

Due-run sweeper → `QuotaManager.reserve` (attempt identity, caps) →
`begin_request` (IN_FLIGHT + lease) → provider call (future phases) →
`complete` (tally) or expiry `recover_expired` (fresh attempt number, never
a reused identity). No live calls exist in this phase.

## Retention path

Every persistence write crosses `GuardedStore`, which checks
`RetentionPolicy` and refuses raw provider bodies by shape. Operational
state (normalized current facts) is allowed; cache, history, archive, ML
and exception-fact writes are denied by default and raise `PolicyDenied`.
