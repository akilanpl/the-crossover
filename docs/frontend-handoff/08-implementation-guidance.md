# H. Frontend Implementation Guidance

Grounded requirements only. No design system is established in this
repository; do not invent one. Use platform-native components.

## Responsive behavior

Phone-first single column; dashboard cards stack; risk detail
collapses evidence behind one disclosure; alternatives list stays
fully visible without horizontal scroll. No dependence on hover.

## Accessibility

Tier is never color-only: every chip pairs color with text
(FINE/Watch/Act now/Cleared/Not sure/Missed). Notifications use
live regions; countdowns and ages are text, not animation.
Touch targets ≥ 44pt; contrast AA for body copy.

## Component / state mapping

One component per backend dimension: `TierChip`
(risk_tier/presented_tier), `LifecycleBanner` (lifecycle_status),
`ConfidenceLine` (confidence + provenance + age), `RiskDetail`
(p_miss + calibration + evidence), `NotificationCard` (per group),
`AlternativeCard` (per feasible service). State flows one way:
response → store → components; no component derives a tier.

## Error and loading conventions

Skeleton → content | retry. Backend reason codes map to the fixed
copy in `06-edge-states.md` (never render raw codes). Duplicate
responses render once. Retries reuse the same evaluation identity
so a retry cannot double-notify; the UI shows "already processed"
for duplicate receipts.

## Formatting rules

- Timestamps: local `Asia/Kolkata` time with IST label on cards,
  UTC offset on detail screens; ages as "N min ago" computed from
  response instants, never the device clock alone.
- Numbers: P(miss) always with the NOT_CALIBRATED note; delays in
  whole minutes with provenance chip adjacent; buffers in minutes.
- Provenance chips: fixed labels from `05-provenance-display.md`.
