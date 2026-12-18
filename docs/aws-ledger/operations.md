# AWS Operational Ledger — Operations

## Scheduler and Lambda behavior

- `SweeperSchedule`: `rate(5 minutes)`, UTC, flexible window OFF,
  retry ≤ 2 within 300 s, then the scheduler DLQ. Input is
  `{"action":"sweep"}`; the collector floors the tick to the 5-minute
  boundary (`tick_id`) and writes a conditional tick marker so a
  duplicate delivery is a logged no-op.
- Collector (`handler.lambda_handler`): `sweep` queries `DueRunsIndex`
  for `next_poll_at <= now`, heartbeats each due run forward by
  `POLL_INTERVAL_MINUTES` (default 20), and emits counts. `replay`
  accepts only known synthetic fixture IDs (currently
  `smoke-train-basic`), normalizes via `crossover.observations`, writes
  the run (create-if-absent) and the `SIMULATED` observation under
  conditional puts; repeats return `duplicate:true` with no second
  write. `live` is always refused in this deployment.
- Logs are structured JSON metrics (due/processed/failures/duration);
  never payloads, headers, keys, or personal data. Log group retention
  is 7 days.

## Replay and synthetic-data instructions

1. Invoke with `{"action":"replay","fixture_id":"smoke-train-basic"}`.
2. Query `RunIndex` for `TRAIN#RAILRADAR|SYN|90001|2026-12-17`; expect
   exactly one observation.
3. Invoke identically again; expect `duplicate:true` and still one row.
4. Invoke `{"action":"sweep"}`; expect `due_runs` ≥ 0 and
   `provider_calls: 0`.
5. Invoke `{"action":"live"}`; expect `ok:false` with the disabled
   message.
6. Never seed real trains 12243/12639 as live targets; never use the
   Hugging Face dataset as a smoke payload (it is not packaged and the
   handler has no Parquet reader).

## Provider-live enablement prerequisites (all outstanding)

- Owner-approved bounded bootstrap request with header reconciliation.
- A verified fresh quota snapshot and an explicit usage-period identity.
- Written provider-data retention permission (persistent adapter stays
  default-deny; no `ProviderDataGrant` exists).
- Exception-source verification before any hard-fact use.
- A funded cost budget with a verified notification destination.

## Troubleshooting

- Duplicate tick/replay responses are safe by design; check tick and
  observation IDs before re-invoking.
- Scheduler DLQ messages: inspect `SchedulerDLQ`, check Lambda errors
  alarm, replay the tick manually after fixing.
- Collector DLQ messages carry `{pk, error, at}` per failed run; fix
  forward, then let heartbeats resume (no blind re-drive of provider
  calls — each real attempt needs a fresh reservation).
- Quota table `RES#` growth is expected (one row per attempt identity);
  `USAGE#` tallies are the source of truth for consumption.
