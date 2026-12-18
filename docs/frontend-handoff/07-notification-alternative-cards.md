# G. Notification and Alternative Cards

One logical event → at most one card. A Case 9 group (lifecycle +
risk) renders exactly one MISSED card. Claim/ack is group-level;
the UI renders per group, never per event.

## Card contracts (authoritative vs explanatory)

Authoritative (from response fields): template, tier, lifecycle,
transition, reason code, P(miss) + calibration label, train delays
+ provenance + ages, confidence, schedule/cutoff context,
alternative services + feasibility label, hard-fact source/time,
group and evaluation IDs (kept, not necessarily shown).

Explanatory (fixed copy): headlines, p_miss_note,
zero_miss_note, stale/degraded explanations, lock disclosure.

## Per-template content

- **WATCH:** amber; headline "Your connection is at risk. Watch
  for updates."; p + both delays + provenance; no alternatives
  required; next check expectation.
- **ACT_NOW (probability):** red; "Act now: your connection will
  likely miss."; same evidence set; alternatives when usable.
- **ACT_NOW (hard fact):** red; "Confirmed service change affects
  your connection."; source + time mandatory; lock notice; no
  recovery CTA.
- **CLEARED:** green, transient; "Good news: your connection is
  back on track." + two-check note; returns to quiet.
- **NOT_SURE:** grey; gap reason + what is stale; preserved prior
  state beside it; never an alarm tone.
- **MISSED:** terminal; "Your connection was missed."; departure
  vs cutoff vs ready-time line; alternatives card attached.
- **Alternative card:** train number, departure instant with
  `Asia/Kolkata` timezone shown, buffer minutes, `TIMETABLE_ONLY`
  feasibility label, primary vs safer role. Unavailable:
  reason-only card, no train row.
