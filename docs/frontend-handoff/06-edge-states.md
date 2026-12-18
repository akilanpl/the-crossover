# F. User Interaction and Edge States

For every state: what triggers it, what the UI shows, and what is
forbidden. The backend never invents data; the UI must not either.

- **Loading:** skeleton cards; no state shown until the first
  evaluation resolves. No cached tier from a previous journey.
- **Empty journey:** registration prompt; no monitoring implied.
- **Invalid journey input:** registration rejects loudly with the
  backend reason (`transfer_station_not_a_halt`,
  `schedule_arrival_not_before_departure`, empty identity).
  Journey stays INVALID; monitoring never starts.
- **Stale/no data:** NOT_SURE overlay with the gap reason when the
  buffer is thin; stale badge on the quiet card when loose. Prior
  ACT_NOW/MISSED remains displayed.
- **One train unavailable:** evaluation unusable with the
  `TRAIN*_UNAVAILABLE` reason; probability null; slack still
  computed for the buffer rule. Show which leg is missing and why.
- **Both trains unavailable:** same, both reasons; no P(miss), no
  transition, no recovery action offered.
- **Hard-fact evidence:** source + time + reason shown verbatim;
  audit-only repeats produce no new banner. Lock disclosure always
  visible (see state matrix).
- **Platform change:** informational only — recompute path, never a
  cancellation/diversion banner, never an override.
- **Missed connection:** terminal banner + alternatives; no retry of
  the same connection; no probability shown as reversible.
- **No alternatives:** "no verified alternative right now" + reason
  (`no_feasible_candidate`, `train1_delay_unknown_for_ready_time`);
  never a guessed train or time.
- **Alternative feasibility unavailable:** same as above; the
  `TIMETABLE_ONLY` label stays even when only one service exists.
- **Backend/API failure:** retry affordance; duplicate-safe: retries
  reuse evaluation IDs so a retry can never double-notify.
- **Retry:** safe to repeat identically; show "already processed"
  rather than a second alert when the backend reports a duplicate.
- **Duplicate response:** render once; group claim/ack is
  group-level so partial delivery cannot split a combined message.
- **Previously processed notification:** idempotent render; no new
  banner, no counter increment.
- **Permanent hard-fact lock:** persistent notice, no dismiss, no
  unlock, no recovery CTA; rebook outside the app.
