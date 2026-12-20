# The CrossOver

**Know before you miss the connection. The CrossOver watches both trains and tells you when to act.**

![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![AWS serverless](https://img.shields.io/badge/AWS-serverless-orange)
![tests passing](https://img.shields.io/badge/tests-564%20passing-brightgreen)

<!-- TODO: add after deploy
[![Demo video](link)](link)
![SNS email screenshot](link)
-->

## The problem

Your first train is running late. Updates arrive in patches, the departure
board says nothing useful, and your connection at the next junction may or
may not hold. You decide whether to sprint, wait, or replan — with no signal.

## The solution

The CrossOver tracks both trains of a connection independently, estimates the
probability of missing it, and escalates through fixed tiers only when the
evidence earns it.

- **Joint two-train risk** via seeded Monte Carlo over the Train 1
  arrival-delay distribution, the Train 2 departure-delay distribution, and
  your transfer-time distribution.
- **Traveller-aware transfer model**: first-time vs regular familiarity,
  platform changes widen uncertainty instead of pretending the layout is known.
- **Tiered alerts** — `FINE`, `WATCH`, `ACT NOW` — with hysteresis,
  two-update confirmation, and cooldown so a single wobbly reading never
  pages you.
- **Instant hard-fact path** for cancellations, diversions, short
  terminations, and early departures, with an operator correction workflow.
- **An explicit `NOT SURE` state** when data goes quiet, instead of guessing.

## How it works

```mermaid
flowchart LR
    Sched[EventBridge Scheduler] --> Eval[Evaluator Lambda]
    Eval --> DDB[(DynamoDB)]
    Eval --> SQS[SQS queue]
    SQS --> Notify[Notify Lambda]
    Notify --> SNS[SNS]
    API[API Gateway + Cognito] --> DDB
```

The stack template under `infra/aws/application/` defines this architecture:
a scheduler ticks the evaluator, which reads due train runs, evaluates every
affected journey through one deterministic pipeline, persists state
transitions, and emits one message per alert group through SQS to SNS.
API Gateway with Cognito authentication serves journey registration,
retrieval, hard facts, corrections, and outcome submission.

## Why it's different

- **Reproducible risk**: every result stores its seed, input hash, and
  runtime identity — re-run it and get the same number.
- **An upper bound instead of a false "0% risk"**: when 2,000 sampled futures
  contain zero misses, the result reports the one-sided 95% upper bound
  (≈0.15%) alongside the empirical rate, clearly labelled as simulation
  uncertainty.
- **Idempotent alerting**: groups are claimed whole, retries send nothing
  twice, and one alert group always becomes one passenger message.
- **Operator correction path**: wrong disruption data can be superseded with
  full audit history; probability alone can never clear a confirmed hard fact.

## Evidence

Evaluated on a 638-day synthetic fog-season stress corridor plus a replay of
real corridor delays. Method and scope: [docs/evidence.md](docs/evidence.md).

| Setup | Method | Precision | Recall | False alarms / journey | Lead-time median |
|---|:---:|:---:|:---:|:---:|:---:|
| Synthetic stress, buffer 30 | L2 forecast | 0.591 | 0.765 | 0.078 | 255.5 min |
| Synthetic stress, buffer 30 | Naive threshold | 0.447 | 1.000 | 0.181 | 313.0 min |
| Synthetic hard-fact runs (13) | Hard-fact path | 13/13 ACT_NOW with group | — | — | applied in-cycle |

## Quick start

```bash
/usr/bin/python3 -B demo/corridor_demo.py
/usr/bin/python3 -B -m unittest discover -s tests -p "test_*.py"
```

The demo runs the full passenger loop on deterministic fixtures with no
network, secrets, or AWS access. The suite (564 tests) covers policy,
hard facts, notification groups, alternatives, quota, retention guards,
forecasting, backtests, and the AWS replay path.

## Deploy with SAM

From `infra/aws/application/`, after the runbook gates pass
(account `280337078293`, region `ap-south-1`, owner-confirmed SNS recipient
and budget alert destination):

```bash
sam build --template-file template.yaml
# inspect .aws-sam/build/template.yaml CodeUris, then:
sam deploy --template-file .aws-sam/build/template.yaml \
  --stack-name the-crossover-app-dev --capabilities CAPABILITY_NAMED_IAM \
  --resolve-s3 --confirm-changeset \
  --profile crossover-dev --region ap-south-1
```

Full steps, smoke tests, and cost notes:
[docs/aws-app/runbook.md](docs/aws-app/runbook.md).

## Repo map

- `crossover/` — domain core, observation ingestion, timetable engine,
  lifecycle machines, monitoring registry, atomic quota manager, provider
  boundary, retention-guarded storage. No AWS, HTTP, credential, or database
  dependencies in the domain core.
- `infra/aws/application/` — SAM template, Lambda entry points, packaging
  Makefile, deployment scripts.
- `docs/specification/` — frozen Phase 0 baseline (v0.8): requirements,
  architecture, data contracts, alert policy, 16-case catalogue.
- `docs/evidence.md` — measured results with sources and scope.
- `docs/backtest/` — replay grids, reliability tables, replay-day exports.
- `docs/phase-1/` … `docs/phase-6/` — phase implementation and acceptance
  evidence (historical; do not rewrite).
- `docs/frontend-handoff/` — backend contract package for the frontend build.
- `demo/corridor_demo.py` — deterministic end-to-end corridor demo.
- `data/simulated/` — synthetic stress dataset with manifest and README.

## Roadmap

- Live provider feed (needs billing-period reset date and retention permission).
- Outcome-based calibration (needs genuine passenger outcomes; outputs stay
  uncalibrated until then).
- Timetable feed for next-service alternatives (currently fixture-backed).
- Mobile push delivery (SNS email path defined first).

## Licence

MIT — see [LICENSE](LICENSE).
