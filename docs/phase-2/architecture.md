# Phase 2 — Architecture and Module Responsibilities

Ports/adapters (clean) architecture. The domain core (`enums`, `domain`,
`observations`, `timetable`, `lifecycle`) depends on nothing outside the
standard library: no AWS SDK, no HTTP clients, no credentials, no database
connections, no schedulers, no notifiers.

## Layers

- **Domain core** — entities, value objects, pure transitions. Deterministic
  and side-effect free (clocks injected).
- **Application services** — `registry.TrainRunRegistry` (shared monitoring),
  `quota.QuotaManager` (reservation lifecycle), orchestration helpers in
  `timetable`/`lifecycle`.
- **Ports** — `provider.ProviderPort`, `quota.QuotaStore`,
  `storage` repository contracts, `registry` sweeper interface,
  `domain.Clock`. All external effects cross a port.
- **Adapters** — in-memory implementations for tests and offline runs;
  DynamoDB-shaped contracts (`DynamoQuotaStore`, `DynamoOperationalStore`)
  over injected duck-typed clients (no SDK import; never connected here).
- **Policy enforcement** — `storage.RetentionPolicy` + `GuardedStore` wrap
  every write path; `provider.ExceptionCapabilityGate` defaults hard facts
  to disabled; `quota.QuotaManager` fails closed on missing configuration.

## Data flow

`data-flow.md` traces the full path: provider-shaped dict → normalize →
accept (quality) → apply to `TrainRun` (newest-wins) → registry fan-out to
attached journeys → journey lifecycle transitions on validated schedules.
Quota reservations precede any (future) outbound call; retention guards sit
on every persistence write.

## Conventions

- Train numbers are strings; unavailable numerics are None, never zero.
- All instants are tz-aware UTC; service dates are origin-local dates.
- Original provider status strings are preserved verbatim; unfamiliar
  values normalize to UNKNOWN, never RUNNING.
- Test convention follows Phase 1: stdlib `unittest`, per-file
  `sys.path` setup, mocked transports, `tests/support.py` builders.
