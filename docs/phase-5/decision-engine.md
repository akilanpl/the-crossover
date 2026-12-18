# Phase 5 — Deterministic Decision Engine

Implements frozen alert-policy §§3–6 and §8. All decision-driving
values live in the immutable `PolicyConfig` (`POLICY_V1`); any change
requires a new policy version.

## Thresholds (frozen)

| Caution | Watch ≥ | Act Now ≥ |
|---|---:|---:|
| Cautious | 0.20 | 0.45 |
| Balanced | 0.30 | 0.60 |
| Relaxed | 0.40 | 0.70 |

Clear: `p_miss < 0.15` on two consecutive usable evaluations.
Stale threshold: 25 min. HIGH freshness band: 10 min. Thin buffer:
600 s. Transfer fallback P90: 1200 s. Samples: 1600/2000.

## Usability (§3)

An evaluation is usable only when all hold:

- Both trains pass the per-train gate: known kind, scope match,
  non-bad quality, correct role, a finite delay mean, and freshness
  (LIVE needs a source timestamp within 25 min; validated Train 1
  priors need an allowlisted method and a live validation window).
- Plausibility: no uncorroborated implausible jump (±90 min vs the
  latest accepted delay; corroboration within ±15 min clears it).
- Provenance: REPLAY/SIMULATED only with `replay_mode=True`.
- Risk output usable with ≥1600 valid Monte Carlo draws.

Any failure resets all confirmation counters, leaves probability
null, and records the frozen `TRAIN1_ARRIVAL_DELAY_UNAVAILABLE` /
`TRAIN2_DEPARTURE_DELAY_UNAVAILABLE` codes alongside granular gates.
A fresh observation without a constructible delay mean is
`UNAVAILABLE`, never zero.

## Counters and precedence (§7)

- Watch/Act entry: two consecutive qualifying usable evaluations.
- A dual-qualifying evaluation starts only the ACT streak; the
  WATCH streak advances on watch-only qualification. ACT takes
  precedence on transition with no intermediate WATCH. A single
  qualifying evaluation never escalates. Duplicate evaluation IDs
  are no-ops.
- A value below a threshold resets that tier's entry streak; an
  unusable evaluation resets all counters.
- A proven inability (hard-fact lock) blocks probability entry and
  clearing while the lock is set. The lock is permanent for the
  journey: the frozen contract defines no revocation or supersession
  path, and inventing one would weaken hard-fact integrity. A
  rebooked connection is a new journey.

## Hysteresis, cooldown, preservation

- Recovery uses the lower clear threshold (no oscillation).
- Re-escalation after CLEARED is allowed with fresh confirmation.
- Same-tier repeats are suppressed for 15 min (cooldown); genuine
  transitions, hard facts and lifecycle changes always notify.
- NOT_SURE never erases a confirmed ACT_NOW, MISSED, or hard-fact
  decision. Terminal journeys stay terminal.

## Confidence and Not Sure (§§5–6)

Precedence: UNAVAILABLE > STALE > DEGRADED > HIGH. HIGH requires
usable prediction, LIVE evidence with source timestamps on both
trains, and ages ≤10 min. Thin remaining slack (≤600 s) with
STALE/UNAVAILABLE confidence presents NOT_SURE; loose buffers stay
quiet with a stale badge.

Slack is component-wise: D1 uses `max(median, 0)`, D2 uses
`min(median, 0)`; missing medians substitute zero, a missing
transfer substitutes the 1200 s fallback. Accepted-but-stale medians
enter only through that safe direction and are labelled
`STALE_SLACK_ONLY`. Slack basis is `DISTRIBUTION_MEDIAN`,
`PARTIAL_FALLBACK`, or `TIMETABLE_ONLY`. Slack never becomes a
probability.

## Lifecycle

```
ACTIVE -> MISSED  (accepted DEPARTED_TRANSFER_STATION fact only)
ACTIVE -> terminal (CANCELLED / INVALID via hard-fact paths)
MISSED / terminal states are never silently reopened
```

Risk tier, journey lifecycle, confidence and presented tier are
separate fields and are never collapsed into one status.
