# Phase 3 — Quota Header Reconciliation

`crossover/quota_headers.py` (`QUOTA_HEADER_RECONCILIATION_V1`) reconciles
the atomic Phase 2 reservation ledger with RailRadar response headers.
No live calls were made; all behaviour is covered by mocked tests
(`tests/test_quota_headers.py`, 18 tests).

## Contract

- Headers parsed case-insensitively, strictly validated as non-negative
  integers: `X-RateLimit-Limit-Month`, `X-RateLimit-Remaining-Month`,
  `X-RateLimit-Limit-Min`, `X-RateLimit-Remaining-Min`. Missing,
  non-integer, negative or contradictory (remaining > limit) values raise
  `QuotaHeaderInvalid`. Nothing is defaulted.
- Provider semantics honored: monthly quota ties to the billing-period
  start (never a calendar month); any request on a valid active key
  counts, including timeouts and valid-key errors (the atomic reservation
  already counts them; only a fresh snapshot refreshes the view).
- Per-minute decisions use the provider's timestamped `remaining_min`
  snapshot signal for its own clock minute (documented Free/Hobby:
  30/min), configurable and reconcilable. A zero minute signal blocks;
  a stale snapshot fails closed. This ledger never decrements the minute
  signal for local attempts and must never be read as a durable
  15-minute minute balance. Race-safe same-minute enforcement belongs
  solely to the Phase 2 atomic store (transactional clock-minute bucket
  plus rolling-60s cap), which every outbound attempt must still pass
  through. Never infer a new minute's external usage from a stale
  snapshot.

## Ledger behaviour

- `record_snapshot` persists timestamped snapshots, rejects out-of-scope
  and older-than-latest snapshots, and opens a new quota epoch when the
  reported monthly remaining increases (possible new cycle recorded with
  an explicit note; no reset timestamp claimed). Post-snapshot local
  accounting resets on an epoch.
- `check_before_poll` fails closed for unattended polling: no snapshot,
  future-dated or stale snapshot (default max age 15 min), or zero
  remaining in either window blocks. Background priority additionally
  stops at the 80% soft-stop fraction; imminent journeys are preserved.
- Every locally reserved attempt after the latest snapshot decrements the
  effective remaining monthly balance, so concurrent workers cannot all
  consume the same reported monthly number. (Same-minute consumption is
  enforced by the Phase 2 atomic store, not by this ledger.) A 429 with valid headers refreshes the
  snapshot (typically to zero, which then blocks); a timeout without
  headers only increments local accounting.
- Restart recovery rebuilds from exported snapshot records with an
  explicit post-snapshot count; epoch boundaries are re-derived. Unknown
  post-restart consumption fails closed until a fresh snapshot arrives.

## Separation preserved

- The Phase 1 manual 15/30 probe ledger is never read or written here.
- Live access stays disabled (`live_enabled=False`); a future authorized
  bootstrap request may establish the first snapshot, but this phase
  sends none.
