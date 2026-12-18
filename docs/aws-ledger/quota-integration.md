# AWS Operational Ledger — Quota Integration

Documented provider plan: 500 requests per billing period (tied to the
billing-period start, never a calendar month), 30 requests per UTC clock
minute. A valid-key request counts regardless of HTTP status.

## How the pieces fit

- `crossover/quota.py` (`DynamoQuotaStore`): store-level atomic
  reservation via one `transact_write_items` (conditional `Put` +
  conditional usage and minute-bucket `Update`s). Unchanged; the
  collector uses it only on a gated live path.
- `crossover/quota_headers.py` (`ProviderQuotaLedger`): timestamped
  snapshot ledger, fail-closed pre-poll gate, epoch tracking, restart
  recovery. In Lambda it would be hydrated from `SNAP#` records.
- Collector gate order for any future live attempt: env flag on →
  snapshot fresh with remaining balance → atomic reserve → single call →
  tally/timeout accounting → snapshot refresh from response headers.
  Any step failing closed blocks the call.

## Current session state

No verified provider quota snapshot exists for a fresh AWS collector
session, and this task sends no bootstrap request. Live calls are
therefore blocked twice over: `RAILRADAR_LIVE_ENABLED=false` (a template
parameter that only accepts `"false"`) and the reconciler's no-snapshot
fail-closed rule. Per-minute and per-period caps remain configurable
(500/30 defaults) and reconcilable from headers once a future
owner-approved bounded bootstrap establishes the first snapshot.

## Future activation (not performed)

Poll once per unique TrainRun around a ~20-minute registry cadence, never
per passenger; service-window and risk/freshness adaptation; reserve for
failures and manual tests; never exceed 500/period or 30/minute; never
assume a calendar-month reset; never invent an initial balance.
