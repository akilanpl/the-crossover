# AWS Operational Ledger — DynamoDB Schemas

All tables: `PAY_PER_REQUEST`, SSE enabled, `DeletionPolicy:
RetainExceptOnCreate` with `UpdateReplacePolicy: Retain`. Tables created
during a failed initial stack creation are cleaned up; successfully
deployed data tables remain protected on intentional stack deletion.
Derived from the Phase 2 transaction contracts; no scan replaces the
atomic guarantees.

## TrainRunRegistry (`...-train-runs`)

- `pk = RUN#<provider|operator|number|service_date>` (HASH).
- Attributes: `run_key`, `active` (bool), `next_poll_at` (ISO UTC),
  `train_state`, `data_class` (`synthetic` only in this deployment),
  `updated_at`.
- `DueRunsIndex` (sparse): `gsi1pk = "ACTIVE"` (present only on active
  runs), `gsi1sk = next_poll_at`. Sweep query: `gsi1pk = ACTIVE AND
  gsi1sk <= now`, paginated. Sparse indexing keeps inactive runs out of
  the query with no filter cost.
- Writes: conditional create (`attribute_not_exists(pk)`); heartbeat
  update of `next_poll_at`/`gsi1sk`/`updated_at`.

## ObservationLedger (`...-observations`, append-only)

- `pk = OBS#<observation_id>` (HASH), conditional put
  (`attribute_not_exists(pk)`) — duplicate replay of the same event is
  refused, never double-written.
- Attributes: `train_run_key`, `source_observed_at`, `fetched_at`,
  `station_code`, `station_sequence`, `event`, `provenance`
  (`SIMULATED` only in this deployment), `quality`, `delay_minutes`,
  `payload_hash`, `data_class=synthetic`.
- `RunIndex`: `gsi1pk = TRAIN#<run_key>`, `gsi1sk = source_observed_at`
  for per-run evidence reads.
- TTL attribute `expires_at` enabled for bounded retention windows.
- No provider-derived rows are permitted while
  `PROVIDER_DERIVED_PERSISTENCE_ENABLED=false`; the handler refuses any
  non-`SIMULATED` provenance.

## QuotaLedger (`...-quota`)

- Reservation items exactly as the `DynamoQuotaStore` contract specifies:
  `RES#<id>` (with `provider_period`, `bucket_minute`), `USAGE#<ns>#<period>`
  (reserved/successful/failed tallies, caps), `BUCKET#<ns>#<period>#<bucket>`
  (clock-minute counters). Single-transaction `transact_write_items`
  enforcement, unchanged from Phase 2.
- Header snapshots: `pk = SNAP#<period>#<observed_at>` storing the four
  `X-RateLimit-*` values plus endpoint and schema version
  (`PROVIDER_QUOTA_SNAPSHOT_V1`).
- Epoch markers: `pk = EPOCH#<period>#<n>` when a reported monthly
  remaining increases (possible new billing cycle; reset never claimed).
- Tick markers: `pk = TICK#<id>` for idempotent scheduler ticks.
