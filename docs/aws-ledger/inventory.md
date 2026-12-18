# AWS Operational Ledger — Resource Inventory

Stack: `the-crossover-operational-ledger-dev` — **NOT DEPLOYED**
(deployment blocked: no AWS credentials, tooling, or network egress in
this environment; see §12 of the deployment report below).

## Intended resources (all `dev`, all tagged)

| Name | Type | Key config |
|---|---|---|
| `...-sweeper` | Scheduler schedule | rate(5 min), UTC, flexible OFF, retry 2, DLQ, ENABLED |
| `...-collector` | Lambda function | python3.12, 128 MB, 30 s, reserved 2 |
| `...-train-runs` | DynamoDB table | on-demand, SSE, RetainExceptOnCreate, DueRunsIndex |
| `...-observations` | DynamoDB table | on-demand, SSE, RetainExceptOnCreate, RunIndex, TTL |
| `...-quota` | DynamoDB table | on-demand, SSE, RetainExceptOnCreate, contract keys |
| `...-scheduler-dlq` | SQS standard queue | 14-day retention |
| `...-collector-dlq` | SQS standard queue | 14-day retention |
| `...-collector` (log group) | CloudWatch Logs | 7-day retention |
| 4 alarms | CloudWatch | errors, throttles, 2× DLQ visible messages |
| 2 roles | IAM | scheduler (invoke + scheduler-DLQ); collector (3 tables + collector-DLQ + logs) |

## Deploy (once prerequisites exist)

1. `aws sts get-caller-identity` and `aws configure get region`
   (expect `ap-southeast-2`; the scripts default to it via `AWS_REGION`).
2. Create the ~USD 20 budget with the four alerts (§costs).
3. `sh infra/aws/operational-ledger/scripts/deploy.sh`
4. Run `scripts/smoke.sh` steps and record evidence.

## Teardown

`sh infra/aws/operational-ledger/scripts/teardown.sh` deletes the
stack. Successfully deployed data tables use `RetainExceptOnCreate` (`UpdateReplacePolicy: Retain`) and survive; delete them explicitly
only with owner approval for data removal.

## Troubleshooting quick reference

See `operations.md`. Keep the schedule in replay/no-provider mode;
never seed 12243/12639 as live targets; never package or upload the
Hugging Face dataset.
