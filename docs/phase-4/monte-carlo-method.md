# Phase 4 — Joint Monte Carlo Method

`crossover/risk.py::evaluate_connection`
(`JOINT_MONTE_CARLO_P_MISS_V1`).

## Equation and boundary

Per draw, with delays in minutes and transfer in seconds:

- `arrival_1 = A1_sched + D1`
- `departure_2 = D2_sched + D2`
- `required_end = arrival_1 + T_transfer`
- miss iff `required_end > departure_2 - C_board` (strict `>`).

Equality counts as made. `P(miss) = n_missed / n_valid`, bounded to
`[0, 1]`. Schedules must satisfy `D2_sched > A1_sched` (cross-midnight
works: instants, not wall times); otherwise construction fails fast —
an impossible schedule is a caller bug, not a zero-risk result.

## Draw validity (frozen precedence)

A draw is valid only when sampled `D1`/`D2` are finite, sampled
transfer is finite and strictly positive, and both derived instants are
finite representable UTC values. Failures increment exactly one reason,
in order: `NON_FINITE_DELAY`, `NON_POSITIVE_TRANSFER`,
`NON_FINITE_DERIVED_INSTANT`. Negative delays are valid. If valid draws
fall below `MIN_VALID_MONTE_CARLO_SAMPLES` (1600 of 2000 default), the
evaluation is unusable with `MIN_VALID_SAMPLES_UNMET` — never a
fabricated probability.

## Reproducibility and error

- PRNG: `random.Random(seed)` (`PYTHON_RANDOM_MERSENNE_TWISTER_V1`);
  algorithm, seed, sample count and dependence mode are recorded, and
  the same complete inputs reproduce identical samples and P(miss).
- `evaluated_input_hash` (SHA-256, canonical JSON) binds model version,
  schedules, cutoff, seed, RNG, dependence, per-input summaries and the
  pair hash when paired.
- `mc_standard_error = sqrt(p(1-p)/n_valid)` is reported as Monte Carlo
  sampling error only. It is not predictive uncertainty and not
  real-world calibration. A stable Monte Carlo result does not prove the
  input distributions are accurate.
- Zero/all-miss qualification: the plug-in standard error is 0.0 at both
  degenerate endpoints, which must not be read as certainty. Usable
  results therefore also carry `mc_upper_bound_95`, the exact one-sided
  95% binomial (Clopper-Pearson) upper bound
  (`1 - 0.05^(1/n_valid)` at zero misses, ≈0.0015 for n=2000; exactly
  1.0 when every valid draw misses), with method
  `EXACT_BINOMIAL_ONE_SIDED_95_V1` and reason
  `zero_misses_upper_bound_reported` / `all_misses_upper_bound_reported`.
  Interior miss counts carry no bound (plug-in SE only); unusable results
  carry neither. The bound is conditional on the selected input
  distributions and dependence mode — it is not a bound on real
  passenger risk, a safety guarantee, or calibration evidence.

## Reproducibility boundary

- PRNG: `random.Random(seed)` (`PYTHON_RANDOM_MERSENNE_TWISTER_V1`).
  Bit-identical replay is claimed only for identical canonical inputs,
  seed, algorithm **and recorded runtime** (`runtime_implementation`,
  e.g. CPython, plus normalized `runtime_version`). No cross-interpreter
  bit identity is claimed. Both runtime fields are part of the
  SHA-256 input hash, so a runtime change alters the hash even when the
  empirical result is unchanged. No machine-specific data beyond the
  interpreter identity is recorded.

## Outputs and confidence

Each result carries per-input summaries (family, method, parameters or
quantiles, profile/observation IDs, provenance, confidence), transfer
lineage, provenances, overall weakest-link provenance, reasons and the
input hash. Overall confidence is HIGH only when both train inputs are
HIGH-confidence and transfer is not assumption-based; V1 transfer is
always assumption-based, so V1 overall confidence caps at DEGRADED.
Essential-input failures yield `usable=False`, null probabilities and
explicit `unusable_reasons` (`TRAIN1_ARRIVAL_DELAY_UNAVAILABLE`,
`TRAIN2_DEPARTURE_DELAY_UNAVAILABLE`, …).
