# Prediction-Quality Report (component audit + calibration gates)

Date: 2026-12-18. Code: `crossover/calibration.py` (`CALIBRATION_V1`).
Data: `pjay-in/indian-railways-delays`, config `2026-10-10_`, pinned
revision `6a0c261774b710db3fe2287701ccfce67466f54f` (66 Parquet
files, 105,213,798 bytes, git-ignored local storage). Declared
licence CC BY 4.0; upstream NTES authority unconfirmed — bounded
local experiment only, no redistribution, no cloud storage.

## A. Train-delay distributions (measured, small-sample)

From the accepted Phase 3 chronological backtest (13 expanding
splits, 4–7 test runs each):

- L1 empirical quantiles beat the zero-delay schedule baseline on
  all 13 held-out splits for both corridor events.
- q10–q90 coverage 0.71–1.00 per split; interval widths 13–21 min.
- Day-to-day persistence beats L1 on some splits (12243 splits 3–4;
  12639 splits 0, 3, 4, 5): short-term autocorrelation is real and
  worth modelling, not a reason to discard history.
- Train 1 ↔ Train 2 same-date association ≈ 0.615 (59 pairs):
  dependence is neither assumed away nor modelled as calibrated
  joint truth; INDEPENDENT stays the default with paired sampling
  available and labelled.

These are descriptive held-out results, not calibration claims.

## B. Connection-miss probability (NOT_CALIBRATED — honestly gated)

No genuine connection outcomes exist: the dataset has train delays
but no measured passenger transfer durations and no made/missed
labels. Therefore:

- No calibrator has been fitted to real outcomes; `P(miss)` stays
  `NOT_CALIBRATED` in every response.
- The 95% zero-miss bound (≈0.001497 at 0/2000) is simulation
  sampling noise only, stated as such.
- `fit_platt` refuses below 30 labelled outcomes or single-class
  input; isotonic fitting requires 100+. Both carry version plus
  training-manifest hash; held-out Brier-vs-baseline evaluation is
  built in (`evaluate_calibrator`) but has nothing legitimate to
  run on yet.
- Durable outcome ingestion exists (`POST
  /v1/journeys/{id}/outcome`, `DynamoAppStore.append_outcome` with
  put-if-absent on `outcome_id`, prediction-hash lineage), so real
  outcomes can accumulate toward the gate.

## C. What would change the verdict

30+ genuine outcomes with both classes → Platt pilot; 100+ →
isotonic comparison; held-out Brier/log-loss/ECE win required
before any status leaves NOT_CALIBRATED. Nothing is scheduled or
assumed.
