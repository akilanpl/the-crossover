# Phase 2 — Quota Reservation Lifecycle

Identity: `SHA256(provider_namespace | usage_period | train_run_id |
scheduled_slot_utc | attempt_no)` (`quota.reservation_identity`).

## States

`RESERVED → IN_FLIGHT → SUCCEEDED | FAILED`. A duplicate `reserve` for an
existing identity returns the original without incrementing usage. Every
retry is a new attempt number with a new identity. Expired `IN_FLIGHT`
leases are failed by `recover_expired`, which hands back fresh attempt
numbers — the old identity is never reused.

## Caps

- Hard cap: cumulative reservations per (provider, usage period).
- Per-minute cap: reservations inside a rolling 60 s window.
- Fail-closed: missing namespace, usage period, train-run id or
  non-positive attempt/caps raise `QuotaMisconfigured`; unknown
  reservations and concurrent state changes raise `QuotaError`.

## Stores

- `InMemoryQuotaStore`: mutex-guarded, used by all tests and offline runs.
- `DynamoQuotaStore`: same protocol over an injected table client using
  `attribute_not_exists(pk)` inserts, state-conditional updates and a
  provider-period-time index COUNT for the window. No SDK import, no real
  connections; contract tests use a fake honoring the conditionals.

## Concurrency

`QuotaManager` serializes check-then-insert under a re-entrant lock and the
store enforces insert-if-absent plus conditional updates, so 16 racing
threads produce exactly one reservation and racing distinct attempts all
count. Tested without sleeps (barrier-free deterministic asserts; thread
joins only).

## Phase separation

Phase 2 quota state is independent of the Phase 1 manual probe ledger,
which is never read or written here. Live access additionally requires
`live_enabled=True` plus owner-supplied usage-period identity and budget;
until then polling stays off regardless of configuration.
