# Phase 5 — Notification Events, Groups, Messages

Logical notification intent only. No transport, no delivery claims.

## Identities (frozen §7, implemented verbatim)

- Risk: `SHA256(ENCODE("RISK", schema, journey, from, to,
  trigger_kind, trigger_id, policy))` with `PREDICTION` /
  `HARD_FACT` triggers. A new triggering evaluation or fact makes
  re-escalation distinct; exact replay is identical.
- Non-risk: `LIFECYCLE`, `CONFIDENCE` (sorted unique observation
  IDs), and `REMINDER` formulas from the frozen spec.
- All six families take the single frozen `policy_version`
  (`POLICY_V1`); no per-concern version is substituted.
- Every event: `idempotency_key = SHA256(ENCODE("EVENT", kind,
  alert_id))`. Duplicate processing returns the recorded decision
  with no new event, no counter change, no outbox write.
- Case 9 MISSED group: `SHA256(ENCODE("GROUP", schema, journey,
  hard_fact_id, "MISSED"))`. Other groups use a generalized
  GROUP formula (documented extension; the frozen text specifies
  only the Case 9 shape).
- Hard-fact audit events use the frozen `HARD_FACT_EVIDENCE` alert
  formula with the `EVENT` idempotency wrapper.

## Groups and delivery semantics

- One group per evaluation; immutable membership; claim/ack at
  group level so a crash cannot split a combined notification.
- The Case 9 pair (lifecycle + risk) emits exactly one passenger
  message (the MISSED template with alternatives).
- A same-tier cooldown reminder is a separate event class and never
  mutates risk state. The application guarantees one logical event
  per transition; downstream transports may duplicate.

## Message templates

FINE, WATCH, ACT_NOW, CLEARED, NOT_SURE, HARD_FACT, MISSED. Only
known-valid fields are rendered; unavailable values are omitted,
never invented.

- Raw `p_miss` is always labelled `NOT_CALIBRATED`; no template
  claims a measured rate or certainty.
- A zero-miss result carries the finite-sample 95% upper bound with
  an explicit not-a-safety-guarantee note.
- WATCH/ACT_NOW state both train delay estimates with their
  provenance, confidence, schedule/cutoff context, and alternatives
  when available. Hard-fact messages cite source and time.
- NOT_SURE explains the gap without a made-up probability and
  preserves any prior ACT_NOW/MISSED outcome.
