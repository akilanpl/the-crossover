# C. State and Interaction Matrix

Four backend dimensions stay separate in the UI. Never collapse
them into one status string.

| Presented tier | Passenger sees | Cause | Notification? | Recovery? | Next interaction |
|---|---|---|---|---|---|
| FINE | Quiet card, freshness line | p below Watch twice-confirmed or default | None | n/a | Keep monitoring |
| WATCH | Amber card, evidence, "watch for updates" | p ≥ Watch threshold on 2 consecutive usable evaluations | One logical event per transition; group claim/ack | Automatic on two sub-clear evals | Open alert detail |
| ACT_NOW (probability) | Red card, act message, alternatives when available | p ≥ Act threshold on 2 consecutive usable evaluations | One event per transition; cooldown suppresses repeats only | Two sub-clear evals → CLEARED | Prepare to move / alternatives |
| ACT_NOW (hard fact) | Red card, confirmed-change message, source + time | Accepted cancellation/diversion/miss evidence | Immediate (bypasses confirmation + cooldown) | **None — permanent lock.** Do not offer probability recovery actions | Alternatives / rebook outside system |
| CLEARED | Green banner, then quiet | p < 0.15 on 2 consecutive usable evals | One event | n/a (already recovered) | Keep monitoring; re-escalation possible |
| NOT_SURE | Grey explainer + stale/data-gap reason | No usable recent evaluation + thin buffer (≤600 s) | Confidence warning only, never a risk transition | Automatic when fresh evidence arrives | Wait / retry; prior ACT_NOW/MISSED stays visible |
| MISSED (lifecycle) | Terminal missed banner + alternatives | Proven Train 2 departure before passenger-ready time | Exactly one combined message for the lifecycle+risk pair | None — terminal | Alternatives only |

## Flows

- **Escalation:** FINE → WATCH → ACT_NOW needs two consecutive
  qualifying evaluations per step; one hot reading never escalates.
- **Cooldown:** same-tier repeats suppressed 15 min; genuine
  worsening, hard facts, and lifecycle changes always notify.
- **Stale/dark:** thin buffer → NOT_SURE overlay (underlying tier
  preserved); loose buffer → quiet card with stale badge.
- **Re-escalation:** allowed after CLEARED with fresh confirmation.
- **Hard facts:** bypass confirmation and cooldown, set a permanent
  lock, and are never cleared by later low probabilities.
- **Replay/duplicates:** identical evaluation IDs and repeated facts
  are strict no-ops — the UI must tolerate duplicate responses and
  must not render a second alert for them.

## What must not be implied

A zero P(miss) is not zero risk (finite-sample bound shown
separately). Uncalibrated output is not a real-world probability.
Alternative `timetable-only` feasibility is not a guarantee. A hard
fact is not reversible from the app. Missing data is never a
cancellation, diversion, or proof of anything.
