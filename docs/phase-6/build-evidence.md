# Phase 6 Build Evidence

Interpreter: `/usr/bin/python3 -B` throughout. Baseline `32bdd48`.

## Test results (reproduced 2026-12-18)

| Suite | Command | Result |
|---|---|---|
| Full workspace | `-m unittest discover -s tests` | 475/475 OK |
| Phase 6 integration | `-m unittest tests.test_phase6_integration` | 30/30 OK |
| AWS ledger (pre-existing) | `-m unittest tests.test_aws_ledger` | 23/23 OK |
| Demo | `demo/corridor_demo.py` | exit 0, all 7 steps |

445 (Phases 1–5) + 30 (Phase 6) = 475. No regressions.

## Scenario → test map (all in `tests/test_phase6_integration.py`)

Cases 1–16 → `test_case1_…` through `test_case16_…` in
`ScenarioChain`/`ScenarioChainB`, each asserting lifecycle, risk,
confidence, event/group/message counts, response contract, and
alternatives against the real Phase 4 engine (seed `20261217`).

Failure/recovery matrix: `test_missing_train1_distribution`,
`test_unknown_ready_time_no_feasible_alternative`,
`test_unevaluable_predicate_downgrades_without_missed`,
`test_repeated_fact_is_idempotent`,
`test_contradictory_facts_first_wins_audit_rest`,
`test_wrong_run_fact_rejected_end_to_end`,
`test_alternatives_unavailable_without_feasibility`,
`test_invalid_journey_rejected_loudly`,
`test_m3_lock_visible_in_response`.

Registration (`RegistrationIntegration`): valid corridor ACTIVE,
non-halt INVALID, impossible schedule INVALID, non-PENDING
pass-through, registered-journey end-to-end FINE.

## Static/security checks

- AST parse of 51 files (crossover + tests + demo): OK.
- `git diff --check`: clean.
- Secret scan over all Phase 6 files: clean (one benign hit: the
  phrase "no secrets" in a doc heading).
- Forbidden dependency/network scan (boto3, requests, sklearn,
  sockets, SNS, urlopen): no hits in Phase 6 files.
- Phase 5 files diff vs `32bdd48`: zero lines changed.
- Protected paths (`.gitignore` aside): unmodified; AWS-ledger
  files remain untracked and untouched by Phase 6.

## AWS status

Read-only review of `infra/aws/operational-ledger/`: replay-only
parameters hard-locked, live flags forced off, handler refuses
live actions. AWS deployment state: NOT VERIFIABLE from this
environment (historical deployment and replay-smoke acceptance were
reported on 17 December 2026; current resource state unconfirmed).
Smoke claims re-audited against source; no invocation or deployment
performed.
