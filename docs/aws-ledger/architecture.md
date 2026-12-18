# AWS Operational Ledger — Architecture

Stack `the-crossover-operational-ledger-dev` (SAM/CloudFormation,
`infra/aws/operational-ledger/template.yaml`), region `ap-southeast-2`
(the current project Region; override with `AWS_REGION` only deliberately).
Single-region, serverless-only: no EC2, no NAT, no VPC, no S3 archival
in this deployment.

```
EventBridge Scheduler (rate 5 min, UTC, flexible OFF, retry x2, DLQ)
  └─▶ Collector Lambda (py3.12, 128 MB, 30 s, unreserved account concurrency)
        ├─▶ DynamoDB TrainRunRegistry (due-run query, heartbeat updates)
        ├─▶ DynamoDB ObservationLedger (append-only SIMULATED writes)
        ├─▶ DynamoDB QuotaLedger (tick markers; reservations if live)
        └─▶ SQS CollectorDLQ (per-run failure records only)
CloudWatch: 7-day log group, error/throttle/DLQ alarms, redacted metrics.
```

The 5-minute tick is a heartbeat, not a poll cadence: the collector
queries the `DueRunsIndex` and only due TrainRuns are touched; each run
carries its own `next_poll_at` (default +20 min). With no due synthetic
runs the sweep is a logged no-op. The scheduled path makes zero provider
calls by construction — no HTTP client exists in the handler.

## Service responsibilities

- Scheduler: one global tick with an idempotent `tick_id` (5-minute
  floor); bounded retries then the scheduler DLQ. Invokes only the
  collector.
- Collector: reads due runs, applies the shared-run contract, checks
  quota state, runs replay/synthetic work, persists only permitted
  records, advances schedules, emits structured redacted metrics.
- DynamoDB: registry state, observation events, quota/tick records.
- SQS: two standard DLQs (scheduler delivery failures; collector
  per-run failures). No blind retry of external provider requests —
  every actual provider attempt would need a fresh quota reservation.
- CloudWatch: logs (no payloads, keys, or PII), error/throttle/DLQ
  alarms, due-run/replay/provider-call/quota-remaining metrics.

## IAM summary

- Scheduler role: `lambda:InvokeFunction` on the collector only +
  `sqs:SendMessage` on the scheduler DLQ.
- Collector role: DynamoDB query/get/put/update/transact scoped to the
  three project tables (+ registry/observation indexes),
  `sqs:SendMessage` on the collector DLQ only, basic Lambda log rights.
- No Administrator/PowerUser, no wildcards, no S3, no KMS/secret
  actions. Every resource tagged
  `Project=TheCrossOver, Component=OperationalLedger, Environment=dev`.
