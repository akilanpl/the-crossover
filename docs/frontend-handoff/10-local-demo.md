# J. Local Demo Handoff

## Setup (no secrets, no network, no AWS)

From the repository root, with the system interpreter:

```
/usr/bin/python3 -B demo/corridor_demo.py
/usr/bin/python3 -B -m unittest discover -s tests
```

No environment variables, API keys, or credentials are required.
All inputs are deterministic fixtures (seed `20261217`).

## What the demo runs

1. Registers journey `DEMO-J1` (12243 → 12639 via KPD) —
   PENDING_VALIDATION → ACTIVE with reason `ok`.
2. On-time evaluation → FINE, no events.
3. Delay 55 min → FINE (single hit never escalates).
4. Delay 55 min again → WATCH with one RISK event, group, message.
5. Delay 60 min → still WATCH (needs a second consecutive ACT).
6. Delay clears twice → CLEARED with transition event + message.
7. Accepted Train 1 cancellation → ACT_NOW hard-fact event,
   permanent lock, HARD_FACT message with source.

Expected outputs are captured in `04-contracts.md` and the demo
prints the live JSON for each step; diffing the two is the
acceptance check. The MISSED + alternatives path is exercised in
`ScenarioChain.test_case9_departed_missed_with_alternatives`
(departure verified against the passenger-ready predicate).

## AWS role (verified local-only)

The operational ledger (`infra/aws/operational-ledger/`) is a
separately owned replay/synthetic collector: template parameters
hard-lock `CollectorMode=replay` and force live, persistence, and
exception flags off; the handler refuses live actions and
non-SIMULATED provenance. Its 23 mocked tests pass.
AWS deployment state: NOT VERIFIABLE from this environment.
Historical deployment and replay-smoke acceptance were reported on
17 December 2026; current resource state has not been confirmed.
No AWS invocation, deployment, or cost was exercised in Phase 6,
and none is needed for frontend work. Do not present the demo as
live railway integration.

## Known limitations (do not demo past these)

Calibration is unavailable (NOT_CALIBRATED everywhere);
plausibility tolerances are provisional; the hard-fact lock is
permanent by design; durable outbox transactions and transport
belong to future deployment work; live provider polling needs an
explicit owner-approved bootstrap that has not happened.
