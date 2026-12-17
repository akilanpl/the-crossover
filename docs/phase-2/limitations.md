# Phase 2 — Known Limitations and Outstanding External Gates

## Implementation limits (by design)

- No probabilistic forecasting, Monte Carlo, transfer distributions, risk
  tiers computation, alert policy, alternatives search, API/UX or AWS code.
  Risk, lifecycle, confidence and presentation are modeled as separate
  fields; no policy derives one from another yet.
- The due-run sweeper is a query interface; no scheduler drives it.
- DynamoDB adapters are contracts over injected clients; no table design
  beyond the documented key shapes and the quota window index.

## External gates (owner action required)

A. **Usage-period reset date** — obtain from the provider dashboard before
   enabling quota-managed live polling. No calendar-month assumption is made
   anywhere in the implementation or tests.
B. **Permitted historical source** — written retention grant or an approved
   alternative before storing provider-derived history or claiming L1/L3
   learning. Synthetic fixtures cover software tests only.
C. **Exception verification** — verify the exception endpoint or an approved
   corroboration source before enabling hard facts.

## Carried Phase 1 gaps (unchanged)

Jolarpettai code, station-board coverage, `isLive=false` / `authoritative`
semantics, full status/provenance enums. Each is marked UNAVAILABLE or
UNVERIFIED at the boundary with frozen-spec fallbacks; none was promoted.

Phase 2 is therefore reported as **implemented with outstanding external
blockers** (gates A–C), not fully closed. No gate is waived and no Phase 3
historical training is started.
