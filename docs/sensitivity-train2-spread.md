# Sensitivity: Train 2 spread and dependence mode

Generated from code actually run (`risk.dependence_sensitivity`,
seed 20261217, corridor schedule, Train 1 N(45, 8), Train 2 mean 10,
synthetic two-regime pair set). Synthetic inputs: direction of
effects only, not corridor measurements.

| Train 2 spread | INDEPENDENT P(miss) | PAIRED_EMPIRICAL P(miss) |
|---|---:|---:|
| 3.0 | 0.183 | 0.030 |
| 10.0 | 0.2645 | 0.030 |

Reading: widening the Train 2 spread raises P(miss) under
independence (0.183 → 0.2645) while the paired draw is fixed by the
pair set (0.030) — the joint structure dominates the marginal
spread here. Neither mode is labelled conservative: the sign of the
dependence effect is scenario-dependent.

Measured values adopted by `CORRIDOR_RISK_CONFIG_V2`
(`crossover/risk.py`):

- Train 2 departure spread 8.26 min: sample std of 69 reported
  12639/KPD departures (`train-coverage.csv`; reproduces the
  corridor q10/q50/q90 of 9/18/27).
- Same-date association ~0.615 over 59 KPD pairs (prior audit;
  observed association, not a calibrated joint model).
- Corridor default dependence: PAIRED_EMPIRICAL; INDEPENDENT stays
  selectable in the engine.
