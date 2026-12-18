# Operational Ledger Infrastructure (dev)

SAM/CloudFormation stack for the replay-safe collector foundation.
See `docs/aws-ledger/` for architecture, schemas, operations, costs.

## Layout

- `template.yaml` — the stack (scheduler, Lambda, 3 DynamoDB tables,
  2 DLQs, log group, 4 alarms, 2 roles, outputs).
- `collector/handler.py` — Lambda adapter over `crossover/` (lazy
  boto3; offline-testable with fakes).
- `scripts/package.sh` — allowlist packaging with forbidden-content
  checks (no Parquet, secrets, or credentials).
- `scripts/validate.py` — offline template structural validation.
- `scripts/deploy.sh` — SAM/CloudFormation deploy (needs AWS access).
- `scripts/smoke.sh` — post-deploy replay/idempotency/sweeper checks.
- `scripts/teardown.sh` — stack deletion (tables Retain; see notes).

## Safe defaults (enforced, not just documented)

`COLLECTOR_MODE=replay`, `RAILRADAR_LIVE_ENABLED=false`,
`PROVIDER_DERIVED_PERSISTENCE_ENABLED=false`, `EXCEPTIONS_ENABLED=false`
— the template only accepts these values. Live polling, provider
retention, and exception polling are not deployable from this tree
without a template change plus the outstanding written approvals.
