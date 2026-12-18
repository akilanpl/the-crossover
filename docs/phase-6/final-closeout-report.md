# Phase 6 Final Closeout Report

Date: 2026-12-18. Baseline `32bdd48`. Interpreter `/usr/bin/python3 -B`.
This is the authoritative Phase 6 acceptance record; the earlier
`build-evidence.md` is preserved as the pre-closeout snapshot.

## 1. Findings repaired in this execution

| ID | Severity | Location | Repair | Test |
|---|---|---|---|---|
| F-01 | High (docs) | `docs/frontend-handoff/10-local-demo.md:40`, `docs/phase-6/build-evidence.md:53` | Unsupported `NOT DEPLOYED` replaced with NOT VERIFIABLE wording + 17 Dec 2026 history | Doc review; AWS probe still `ExpiredToken` |
| F-02 | Medium (docs) | `README.md`, `docs/specification/roadmap.md` (status lines only) | Phase 3/4/5 accepted SHAs, Phase 6 scope, prototype limits, demo + handoff links | Doc review |
| F-03 | Medium (code gap) | Case 16: no `JourneyOutcome` existed | New `crossover/outcomes.py`: supplied-outcome recording, deterministic ID, strict validation, no inference, no I/O | `tests/test_outcomes.py` (9) + `OutcomeIntegration` (1) |
| F-04 | Low (docs) | `docs/frontend-handoff/04-contracts.md` | Outcome-record contract subsection | Matches `outcomes.py` fields |

No frozen-spec, Phase 1–5, quota, retention, forecast, sampler, or
policy change was required; the sweep found no live code defect.

## 2. Capability matrix (vision vs delivered)

IMPLEMENTED: journey registration/validation; independent Train 1
arrival + Train 2 departure signals; shared per-run monitoring
abstractions; historical profiles (L1, 59/69 cohorts); L0/L1/L2
estimators; Train 2 live baseline; LogNormal transfer distribution;
joint Monte Carlo P(miss) with seed/hash/diagnostics/zero-miss
bound; caution levels + full alert policy; hard facts with M-3
lock; freshness/NOT_SURE; notification event/group/message
contracts; timetable-only alternatives; JourneyOutcome recording;
replay-only AWS ledger (source); frontend handoff; corridor demo.
PARTIAL: AWS ledger (source complete, deployment unverified);
outcome feedback (record-only, no collection workflow).
DEFERRED (frozen-permitted): L3/XGBoost (gated); calibration (no
outcome set); notification transport; production API/auth;
frontend implementation.
BLOCKED (external): billing reset date; retention/ML grants;
exception verification; live polling bootstrap.
NOT IMPLEMENTED (out of scope): multi-corridor, booking/pricing,
weather, LLM decisions.

## 3. Sixteen-case results (all via real components, seed 20261217)

1 on-time FINE; 2 delay→WATCH on 2nd confirmation; 3 Train 2 delay
preserves buffer; 4 recovery→CLEARED after two sub-clear evals;
5 Train 2 delay clears (via one justified quarantine +
corroboration, then two usable clears); 6 Train 1 cancel→ACT_NOW;
7 Train 2 diversion→ACT_NOW; 8 platform change→probability path;
9 departed→MISSED + one combined message + alternatives; 10
stale/thin→NOT_SURE; 11 stale/loose→quiet; 12 validated prior→
DEGRADED usable; 13 spike quarantined then corroborated; 14
pre-start ESTIMATED usable; 15 replay/claim/ack idempotent; 16
outcome logged with prediction-hash join. Tests:
`tests/test_phase6_integration.py` (31) + `tests/test_outcomes.py`.

## 4. Test and verification evidence

- Full suite: 485/485 OK (475 prior + 10 new).
- Demo: exit 0, all 8 steps, SIMULATED provenance, NOT_CALIBRATED.
- AST 53 files OK; `git diff --check` clean; secret/raw-data scans
clean; Phase 1 ledger 15 rows untouched; no raw data tracked.
- Clean-worktree reproduction: temp worktree at the closeout commit
ran the full suite and demo green (see §6).

## 5. Boundaries still in force

No live RailRadar calls; no key access; no AWS writes (identity
probe read-only, `ExpiredToken` → NOT VERIFIABLE); no raw data in
Git; retention/ML default-deny; exceptions disabled; L3 gated;
M-3 lock permanent; probabilities uncalibrated.

## 6. Git closeout

Commit + push SHAs recorded in the final engineering report.
Deliberately untracked/local-only: `local-data/` (approved raw
dataset, git-ignored), SAM build artifacts (git-ignored).
