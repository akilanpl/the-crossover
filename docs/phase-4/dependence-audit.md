# Phase 4 — Dependence Audit

## Question

Do the pinned local data contain valid, matched service-date pairs for
the exact Train 1 arrival and Train 2 departure events at KPD that could
support paired-empirical joint sampling?

## Evidence (local audit, aggregates only)

- Scope: `2026-10-10_` config, revision `6a0c2617…`, station KPD.
- Train 12243 arrival, reported actuals: 59 service dates.
- Train 12639 departure, reported actuals: 69 service dates.
- Same-date overlap with both events reported: **59 dates**,
  2026-10-07 → 2026-12-16.
- Same-day Pearson correlation of the two delays: **r ≈ 0.62**.
- No raw rows or pair lists are committed; only these aggregates.

## Decision

- Default remains `INDEPENDENT` (frozen assumption). The 59-pair sample
  is small, same-day association is not a causal joint model for a
  future transfer day, and paired sampling is unvalidated. The engine
  records the assumption on every output.
- `PAIRED_EMPIRICAL` is implemented as an explicit opt-in mode: uniform
  draw over audited same-date pairs with scope metadata (trains,
  station, date range, n, pair hash, provenance). Pairs are matched by
  service date only — never across dates or events — and malformed
  pairs are rejected at construction.
- Sensitivity check on the corridor (52-minute buffer, FIRST_TIME +
  extra-time same-platform transfer, seed 20261217): INDEPENDENT gives
  P(miss) = 0.0 (0/2000) and PAIRED gives P(miss) = 0.0 (0/2000) — the
  scheduled slack dwarfs both
  marginal and joint uncertainty, so the dependence choice is immaterial
  here. It would matter on tighter connections, where the paired mode
  preserves the observed same-day association instead of assuming it away.

## Limitations

- 59 pairs cannot validate a joint model; tail dependence is unmeasured.
- Same-day correlation may reflect shared network conditions, not a
  stable predictive relationship for the next service day.
- Re-deriving the pair list requires the pinned local dataset; the
  committed evidence is the construction rule plus the pair-list hash
  recorded on any paired output.
