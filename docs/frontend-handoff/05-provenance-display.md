# E. Provenance and Confidence Display Rules

## Provenance chips (always visible next to the number they qualify)

- `LIVE`: "Live observation, age N min". Only this plus fresh
  timestamps can ever show HIGH confidence.
- `ESTIMATED`: "Estimated value, degraded confidence". Covers
  validated priors and pre-start estimates; label the method
  (`L1_HISTORICAL_EMPIRICAL_V1`) where shown.
- `REPLAY` / `SIMULATED`: "Replay / simulated data — demo only".
  Never shown as live; confidence never exceeds DEGRADED.

## Freshness and confidence

Show evidence age in minutes next to each train estimate. Map
confidence to fixed copy: HIGH → nothing extra; DEGRADED →
"limited evidence"; STALE → "data N min old — showing last known
state"; UNAVAILABLE → "no usable data". Do not invent precision:
stale numbers keep their values but lose their authority.

## Calibration (strict)

- Every P(miss) carries `NOT_CALIBRATED` and the fixed note
  "uncalibrated model output, not a measured rate".
- A zero observed miss count renders the 95% upper bound beside it
  (`zero_miss_upper_bound_95`, `zero_miss_note`: "0/2000 simulated
  misses does not prove zero risk") — never "0% chance".
- No screen, card, or copy may present P(miss) as a real-world
  probability, guarantee, or safety certification.

## M-3 permanent hard-fact lock (always disclosed)

When `hard_facts_applied` is non-empty, the UI must show: what was
proven (reason + source + time), that monitoring continues but the
alert cannot clear on new estimates, and that rebooking happens
outside the app. Never render probability-recovery actions
("wait for the next check to clear this") for a locked journey.
There is intentionally no dismiss/unlock control.
