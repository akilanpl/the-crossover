# Sensitivity on the synthetic corridor (SIMULATED, not validation)

Generated from code actually run (`risk.dependence_sensitivity`,
seed 20261217, HUB schedule, buffer 30, fixed assumed 8-minute transfer).
Inputs fitted from the sim **train split only**:

- SIM-T1 hub arrival: mean 8.762, std 13.713 (n=419 reported).
- SIM-T2 hub departure: mean 4.760, spread (pstdev) **7.160** (n=420).
- Same-date pairs: n=419, measured correlation **0.3823**, consistent with
  the manifest's all-splits value 0.3790.

| Train 2 spread | INDEPENDENT P(miss) | PAIRED_EMPIRICAL P(miss) |
|---|---:|---:|
| 3.0 | 0.1175 | 0.0625 |
| 10.0 | 0.1540 | 0.0625 |

Reading: widening the Train 2 spread raises P(miss) under independence
(0.1175 → 0.1540) while the paired draw is fixed by the pair set (0.0625) —
the joint structure dominates the marginal spread here, the same pattern as
the real-pair analysis in `docs/sensitivity-train2-spread.md`. Neither mode
is labelled conservative: the sign of the dependence effect is
scenario-dependent. All inputs are fabricated; direction of effects only.
