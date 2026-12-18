# Application Stack Deployment Runbook (`the-crossover-app-dev`)

Template: `infra/aws/application/template.yaml` (SAM-validated;
`sam build` artifact imports verified offline).

## Pre-deployment gates (all must pass)

1. `aws sts get-caller-identity` shows account `280337078293`,
   region `ap-southeast-2`, unexpired session. If expired, the
   owner runs `aws sso login --profile crossover-dev`
   interactively on the Mac — never paste long-lived keys.
2. `sam validate --lint` on the template: currently PASS.
3. Full suite green (`/usr/bin/python3 -B -m unittest discover
   -s tests`).
4. Owner confirms the SNS test recipient and the USD 20/month
   budget alert destination.

## Deploy (from `infra/aws/application/`)

```bash
sam build --template-file template.yaml
# inspect .aws-sam/build/template.yaml CodeUris, then:
sam deploy --template-file .aws-sam/build/template.yaml \
  --stack-name the-crossover-app-dev --capabilities CAPABILITY_NAMED_IAM \
  --resolve-s3 --confirm-changeset \
  --profile crossover-dev --region ap-southeast-2
```

Never deploy the source template directly (it bypasses the
Makefile packaging). Never `sam deploy --guided` answers on autopilot;
inspect the changeset first.

## Post-deploy smoke (synthetic only)

Register the DEMO-J1 journey via curl, fetch it, submit a REPLAY
outcome, confirm DynamoDB rows and zero provider calls; confirm a
second user gets 404. Do not seed live polling.

## Cost estimate (ap-southeast-2, idle demo)

API Gateway HTTP API ($1.00/M requests), Lambda (256 MB, short
invocations; free tier covers demo scale), DynamoDB on-demand
(pennies at demo writes), SNS email ($2.00/100k + delivery),
SQS/CloudWatch logs (7-day retention) — well under USD 5/month at
demo traffic; the USD 20 budget alert is the guardrail, not a cap.
Cognito User Pools free tier covers 50k MAU. No EC2/NAT/RDS.

## Live provider boundary

The stack has no provider credential wired in. Live polling needs
the billing-period reset date, a retention-permission decision, and
an owner-approved Secrets Manager entry plus an explicit enable
change — none of which this runbook performs.
