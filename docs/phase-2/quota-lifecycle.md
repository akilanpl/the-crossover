# Phase 2 — Quota Reservation Lifecycle

Identity: `SHA256(provider_namespace | usage_period | train_run_id |
scheduled_slot_utc | attempt_no)` (`quota.reservation_identity`).

## States

`RESERVED → IN_FLIGHT → SUCCEEDED | FAILED`. A duplicate `reserve` for an
existing identity returns the original without incrementing usage. Every
retry is a new attempt number with a new identity. Expired `IN_FLIGHT`
leases are failed atomically, handing back fresh attempt numbers — the old
identity is never reused. Completion and recovery each change reservation
state and the matching tally in one atomic step, so a repeated completion
is idempotent and a racing completion/recovery pair has exactly one winner.

## Caps

- Hard cap: cumulative reservations per (provider, usage period).
- Per-minute cap: reservations inside the provider's UTC clock-minute
  bucket (`quota.minute_bucket_id` floors the slot to `YYYY-MM-DDTHH:MMZ`).
  The implementation previously described a rolling 60 s window; it now
  enforces the provider-documented clock-minute boundary on the DynamoDB
  transaction path, while `InMemoryQuotaStore` conservatively enforces both
  the clock-minute bucket and the rolling 60 s window.
- Fail-closed: missing namespace, usage period, train-run id or
  non-positive attempt/caps raise `QuotaMisconfigured`; unknown
  reservations and concurrent state changes raise `QuotaError`.

## Stores: single atomic operation, not read-then-write

The manager (`QuotaManager`) is a thin validation/mapping layer. All
atomicity lives in one store-level operation,
`reserve_atomically(request, hard_cap, per_minute_cap)` (with
`complete_atomically` / `fail_lease_atomically` for completion/recovery),
which checks duplicates, both caps, inserts the reservation and bumps the
counters as a single all-or-nothing step. A Python lock around separate
DynamoDB calls is explicitly not the mechanism.

- `InMemoryQuotaStore`: one store-level lock covers duplicate detection,
  both cap checks, insertion and both counter updates, so independent
  `QuotaManager` instances sharing a store cannot overspend. Tested with
  cross-manager thread races on small caps.
- `DynamoQuotaStore`: one `transact_write_items` call per operation —
  conditional reservation `Put` (`attribute_not_exists(pk)`), conditional
  usage-counter `Update` (increment only while below the hard cap) and
  conditional minute-bucket `Update` (increment only while below the
  per-minute cap). Cancellation reasons map to duplicate / exhausted /
  rate-limited outcomes; anything else fails closed without claiming the
  reservation. No SDK import, no real connections; the transaction fake
  evaluates conditional expressions and rolls back the whole transaction
  when any condition fails.
- Every reservation/bucket item carries the attributes the transaction
  relies on (`provider_period` partition key on both the reservation and
  the bucket item, `bucket_id` sort key on the bucket). No enforcement path
  depends on a GSI `COUNT` query, so a stale or paginated index read can no
  longer undercount usage.

## Concurrency

Racing managers on one shared store produce exactly the capped number of
reservations with matching counters; duplicate-identity races return the
single stored reservation; completion/recovery races tally exactly once.
Tested with barriers and joins, never sleeps.

## What the fake proves (and does not)

The in-memory transaction simulator proves the serialized item shapes, the
conditional expressions and the all-or-nothing application logic of the
transaction contract. It does not prove DynamoDB service behavior; the
first live deployment must still verify `transact_write_items` semantics
against the real API before quota-managed polling is enabled.

## Phase separation

Phase 2 quota state is independent of the Phase 1 manual probe ledger,
which is never read or written here. Live access additionally requires
`live_enabled=True` plus owner-supplied usage-period identity and budget;
until then polling stays off regardless of configuration.
