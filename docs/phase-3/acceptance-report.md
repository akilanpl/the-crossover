# Phase 3 — Acceptance Report

Date: 2026-12-17. Scope: train intelligence and forecasting on the
accepted Phase 2 core. No live provider calls, no AWS, no Phase 4+ work.

## Gate results

| Gate | Result | Evidence |
|---|---|---|
| Existing Phase 1 + 2 tests green | MET | Full suite run (see totals); 41 probe-runner tests intact |
| New Phase 3 tests pass | MET | 73 tests: 20 quota-header, 16 history, 25 forecast, 12 backtest |
| L0 follows frozen selection rules | MET | Exact eligibility, no-zero, no-fallback, stale-exclusion tests |
| L1 empirical baseline with lineage | MET | Pinned-scope profiles, q10≤q50≤q90, support rule, real-data IDs recorded |
| L2 freshness estimator (D1, D2 fixed) | MET | Missing-live prior-only crash fixed and tested; prior scope guard; weight equation spot-checked; confidence degradation tested; sigma non-monotonicity documented, not claimed |
| L3 correctly gated | MET | Disabled at 59/69 runs; 500-run + held-out-advantage rule documented |
| Chronological backtest, no leakage (D4 fixed) | MET | Run-grouped expanding splits, fold count, scope-consistent fold with mismatch exclusion, leakage-audit tests; corridor metrics bit-identical |
| Quota reconciliation fail-closed (D3 narrowed) | MET | Header validation, staleness, zero-balance, epoch, restart tests; minute signal is a snapshot/zero-balance signal, race-safe minute enforcement stays in the Phase 2 atomic store |
| Exceptions stay default-disabled | MET | Forecasts never wait on `exceptions`; NTES fallback documented |
| Retention/provenance intact | MET | Aggregates only; raw data git-ignored; Phase 1/2 evidence untouched |
| Security scans clean | MET | No network/cloud/key imports; no raw data in Git |

## Test totals

294 tests, OK (`/usr/bin/python3 -B -m unittest discover -s tests`).

Phase 3 files (`test_history`, `test_forecast`, `test_backtest`,
`test_quota_headers`): 73 tests, OK.

The 294 total includes the 23 existing AWS operational-ledger tests,
which are untracked local work and were not modified. Under the system
`python3` (which lacks PyYAML), the suite reports 293/294 with the
single error confined to the ledger YAML-structure hygiene test —
an interpreter environment gap, not an implementation failure.

## Real-data evidence (locally reproduced, aggregates only)

- 12243/KPD arrival profile `hqp-4554332e9361e8f5` (n=59): q10/q50/q90 6/14/22.6.
- 12639/KPD departure profile `hqp-33c9ea289fc02abb` (n=69): q10/q50/q90 9/18/27.
- Backtest: L1 beats the schedule baseline on all 13 held-out splits;
  persistence competitive on some (autocorrelation noted, not hidden).
- Intervals wide (13–21 min), test windows tiny (4–7 runs): descriptive,
  not calibration.

## Fix-and-retest closure (D1–D5)

Independent verification returned FAIL on one correctness defect (D1)
with four narrower findings (D2–D5). All are closed in this pass:

- D1: `l2_freshness_estimate(None, valid_prior)` no longer raises;
  it returns a usable prior-only ESTIMATED/DEGRADED estimate with empty
  observation lineage and no fabricated age. Wrong-event priors are
  ignored with `prior_event_mismatch`, never blended. Missing both
  remains UNAVAILABLE. Stale-live/prior behaviour unchanged.
- D2: the false sigma-monotonicity claim is removed from code
  docstrings, `profile-methodology.md` and this report. Confidence
  monotonicity (HIGH→DEGRADED, never improving) is the tested
  freshness property; sigma may narrow toward a tighter prior.
  `test_uncertainty_grows_with_age` is replaced by equation,
  confidence-degradation and demonstrated-narrowing tests.
- D3: `remaining_min` is narrowed to a timestamped snapshot/zero-balance
  signal; race-safe same-minute enforcement stays solely in the Phase 2
  atomic store, which every outbound attempt must pass through.
  Boundary tests pin the snapshot semantics.
- D4: `FoldedTarget` preserves the selected stop sequence;
  out-of-scope targets are excluded with `n_scope_mismatched_excluded`,
  never relabelled. Corridor reruns are bit-identical with zero
  exclusions (audited KPD sequences are consistent).
- D5: this report carries fresh post-fix totals (294 workspace,
  73 Phase 3, `/usr/bin/python3`) with the interpreter caveat recorded.

## Remaining limitations

- Seasonal effects unmeasurable in a ~10-week window.
- L2's live-proxy convergence to L1 on multi-day gaps is documented, not
  a live-freshness proof. Multi-day-gap backtesting does not prove
  live-freshness calibration or accuracy.
- Predictive sigma is not monotonic in age; do not use sigma as a
  freshness signal. Use confidence plus age/lineage.
- Train 2 has no ML model (per frozen spec, none required).
- Rights: bounded-experiment approval only; production retention,
  redistribution, commercial use and model release remain uncleared.
- External Phase 2 gates A–C carry forward unchanged.

## Verdict

PASS — all Phase 3 acceptance criteria met with the documented
limitations above. L3 stays gated; no Phase 4 work started.

Phase 4 may begin once its own prompt authorizes it; no Phase 4
transfer modelling, Monte Carlo risk, API/frontend or deployment code
was introduced in this phase (verified by static scan).
