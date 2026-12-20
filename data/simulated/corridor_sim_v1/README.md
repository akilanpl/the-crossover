# corridor_sim_v1 — SIMULATED two-train corridor

**Provenance: SIMULATED.** Seeded random process (seed 20261220). No real trains or passengers.
Purpose: exercise and stress-test The CrossOver pipeline (L2b fitting, alert backtest, reliability
tooling, paired-vs-independent sampling, demo replay) where the real pair has zero misses.
**Not evidence of real-world accuracy. Never merge into real profiles. Never use to fit or promote calibration.**

## Corridor
- Train 1 `SIM-T1`: 12 stops (S1A … S1K, HUB), departs 06:00, scheduled hub arrival 13:35.
- Train 2 `SIM-T2`: different origin (S2A), 5 stops, scheduled hub departure 14:05. Scheduled buffer = **30 min**.
- 638 daily runs, 2024-06-01 to 2026-02-28. Time-ordered split:
  train ≤ 2025-07-31 (426), val ≤ 2025-10-31 (92), test after (120, covers a fog-heavy winter by design).

## Files
| File | Content |
|---|---|
| `stop_observations.csv` | One row per train, stop, event. `delay_min` blank when `observed=0` (patchy feed, ~8% normal / ~14% fog). `report_lag_min` = age of the report (10% are 20–60 min stale). `stops_remaining` counts stops to the hub. |
| `journey_labels.csv` | Per-run truth: hub delays, `miss_delay_based`, `miss_any`, `hard_fact_type`, and the label parameters. |
| `hard_facts.csv` | T2 cancelled, T1 diverted, T2 departed early. Source `MANUAL_NTES_SIMULATED`. |
| `generator_truth.csv` | Hidden day stress and fog flag. **Generator internals, not model features. Do not load into any model.** |
| `manifest.json` | Parameters, content hash, per-split statistics. |
| `make_synthetic_corridor.py` | Regenerates everything: `python3 make_synthetic_corridor.py --out corridor_sim_v1` |

## Label rule (fixed, assumed, not a passenger outcome)
`miss = 1` if `T1 hub arrival delay − T2 hub departure delay > buffer − 8 (transfer) − 2 (cutoff)`.
Buffer sweep for the backtest: shift T2's scheduled departure, keep the delays. Runs with hard facts have
`miss_delay_based` set where both events exist; cancelled/diverted runs have `miss_any = 1` and no delay label.

## Generated statistics (from manifest.json)
Misses by buffer (eligible runs only):

| Buffer | train | val | test |
|---|---|---|---|
| 15 | 124 (29.6%) | 22 (24.2%) | 50 (43.1%) |
| 20 | 72 (17.2%) | 11 (12.1%) | 37 (31.9%) |
| 25 | 46 (11.0%) | 10 (11.0%) | 29 (25.0%) |
| 30 | 29 (6.9%) | 3 (3.3%) | 17 (14.7%) |
| 40 | 16 (3.8%) | 0 | 12 (10.3%) |
| 50 | 11 (2.6%) | 0 | 7 (6.0%) |
| 60 | 9 (2.2%) | 0 | 5 (4.3%) |

- T1/T2 hub delay association in this data: Pearson 0.38, Spearman 0.30 (weaker than the 0.615 measured on your real pair; use the value measured here, not 0.615).
- Horizon structure: the empirical q10–q90 band of remaining delay change narrows from ~21 min at 8 stops to ~5 min at 1 stop.
- Test is deliberately harder than train (more fog), so expect a distribution shift.

## Known limits
- Delay dynamics are my modelling choices (mean-reverting walk, jumps, fog regime, one shared disruption), not measured behaviour.
- A model can look good here partly because it is fitted to the same family of process. Report results as *synthetic stress test*.
- Validation has very few misses at buffers ≥ 30, so tune thresholds at buffers 15–25 or on train via time-ordered CV.
