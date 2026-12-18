# Phase 4 — Acceptance Report (build)

Date: 2026-12-17. Scope: transfer-time model + joint Monte Carlo
P(miss) on the accepted Phase 0–3 core. No Phase 5/6 work.

## Gate results

| Gate | Result | Evidence |
|---|---|---|
| Transfer distribution spec-shaped | MET | LogNormal, frozen (m,s)→(mu,sigma) formulas, versioned assumption table, platform/familiarity/extra-time contract |
| Frozen enum/field vocabulary | MET | REGULAR/OCCASIONAL/FIRST_TIME, LOGNORMAL, NORMAL/QUANTILE_INTERPOLATION, INDEPENDENT, 180 s cutoff default, 2000/1600 counts |
| Delay adapters without resemanticizing | MET | Quantile path uses frozen reconstruction; Gaussian path labelled approximation; unavailable stays unavailable |
| P(miss) equation and boundary | MET | Strict `>` miss rule; `missed/valid`; precedence-ordered invalid reasons; negatives valid |
| No silent zeros or fabrication | MET | Missing/scope-mismatched inputs → unusable + reasons; impossible schedules fail fast |
| Reproducibility | MET | Seeded PRNG recorded, input hash binds every run, fixed-seed tests |
| Dependence explicit | MET | 59-pair local audit (r≈0.62); INDEPENDENT default; PAIRED_EMPIRICAL opt-in with scope metadata |
| Corridor replay | MET | 52-min buffer → P(miss) ≈ 0 all variants; reported as arithmetic, not calibration |
| No Phase 5/6 leakage | MET | No alert policy, thresholds, notifications, alternatives, platform graphs, ML, API |
| Boundaries intact | MET | No AWS/infra changes, no provider calls, no dataset download, raw data local-only, retention gates untouched |

## Test totals

48 Phase 4 tests (`test_transfer`, `test_risk`), OK via
`/usr/bin/python3 -B -m unittest tests.test_transfer tests.test_risk`.
Full workspace suite result recorded in the fix-and-retest report.

## Fix-and-retest closure (F1–F4)

Independent verification returned PASS WITH BLOCKERS on four minor
findings. All are closed in this pass without changing verified
probability behaviour:

- F1: usable zero-miss results now carry `mc_upper_bound_95`
  (`1 - 0.05^(1/n_valid)`, ≈0.0015 at n=2000), method
  `EXACT_BINOMIAL_ONE_SIDED_95_V1` and reason
  `zero_misses_upper_bound_reported`; all-miss results carry bound 1.0.
  `p_miss` is unchanged (exact empirical ratio). Interior counts keep
  the plug-in SE with no bound; unusable results carry neither.
  Documented as conditional on the input distributions, not as
  passenger-risk bounds or calibration.
- F2: results record `runtime_implementation` (e.g. CPython) and
  normalized `runtime_version`, both part of the SHA-256 input hash.
  Bit identity is claimed only for identical inputs, seed, algorithm
  and recorded runtime; cross-interpreter identity is not claimed.
- F3: the caller scope precondition is explicit in the engine
  docstring, overview, sampling adapters and this report; no code-level
  run/date/station guard is possible because `DelayEstimate` carries no
  such fields (Phase 3 contracts unchanged by design). Frozen-scenario
  coverage is recorded in `scenario-mapping.md` (Cases 2, 3, 5, 8,
  10/12-prior-half, 14 and boundary subfixtures covered; alert,
  lifecycle, hard-fact and integration cases deferred with reasons).
- F4: missing transfer raises `RiskError` (not `AttributeError`);
  direct `TrainDelaySampler` construction validates family, role/event
  and distribution state (`RiskError`, not assertions). Valid
  quantile/Gaussian construction and all existing semantics unchanged.

## Remaining limitations

- Transfer parameters are unmeasured configuration assumptions;
  overall confidence caps at DEGRADED until Phase 6 measurement.
- Gaussian adapter adds symmetric-tail assumptions; quantile tails are
  unvalidated linear extrapolations.
- 59 same-date pairs cannot validate a joint model; tail dependence
  unmeasured.
- P(miss) is raw and uncalibrated by construction; stability is not
  accuracy.
- L3 remains gated; Train 2 has no ML model (per frozen spec).

## Verdict

`PHASE 4 BUILD PASS` — implementation complete with documented
limitations. Formal acceptance requires the separate independent
Phase 4 verification. Not committed or pushed pending that review.
