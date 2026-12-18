# AWS Operational Ledger — Costs and Credits

## Credit status: UNVERIFIED

No AWS credentials or console access exist in this environment (no
`~/.aws`, no AWS CLI/SAM, no network egress to AWS endpoints), so the
actual Builder-credit balance, expiry date, and service eligibility
could not be established. The previously mentioned ~USD 800 figure is
not confirmed. **No balance is fabricated here.**

Before any deployment, verify via the Billing console with the owner:
remaining credits, expiry, eligible services, and that the account is
active. No paid plan upgrades, marketplace purchases, or additional
subscriptions are part of this work.

## Cost budget specification (to create once access exists)

Target ~USD 20/month on the project (tag-filtered
`Project=TheCrossOver` where the console supports it; otherwise the
budget covers the whole account — record which at creation):

- Alert at 50% actual spend.
- Alert at 80% actual spend.
- Alert at 100% actual spend.
- Alert at 80% forecasted spend, if supported.

Notifications require a verified owner billing email; the address is
recorded in the console only, never in logs or this repository.

**A budget alert is not a hard spending cap.** AWS budgets notify; they
do not stop usage. The stack itself minimizes spend: on-demand tables,
128 MB / 30 s Lambda on unreserved account concurrency (no reservation; account limit is 10), no VPC/NAT, no S3,
no provisioned capacity, 7-day logs.

## Expected steady-state cost

With the schedule enabled in replay/no-op mode (one 128 MB tick every
5 minutes, DynamoDB on-demand ticks and heartbeats only), expected
spend is well under USD 1/month, excluding any future live polling or
data growth. Re-verify after any live activation.
