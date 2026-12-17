# Phase 0 review history (sanitized summary)

This file records the outcomes of the independent Phase 0 specification reviews. Detailed working papers are not published; only verdicts, themes, and residual tickets are kept here.

## Review sequence

The Phase 0 specification matured from an initial draft through eight released candidates (v0.1–v0.8). Each candidate received an independent delta review against the exact source documents. Every review returned **PASS WITH BLOCKERS**: the architecture was repeatedly judged sound, with each round narrowing the findings to smaller, precisely located corrections — from core definitions (Train 2 departure-delay semantics, thin-buffer rule, usable-evaluation predicate, transition identity, snapshot reproducibility, quota atomicity, state separation) down to single-sentence boundary interactions (confidence precedence, missing-delay symmetry, hard-fact vocabulary, group atomicity, slack fallback direction).

The v0.8 candidate is the owner's frozen implementation baseline. Its review confirmed both of its corrections (composite `UNAVAILABLE`-first confidence precedence; Train 1 missing-arrival-delay symmetry) with one remaining Medium interaction carried below as a ticket.

## Standing review principles (carried into implementation)

- Train 2 delay always means departure delay at the transfer station, never a generic current delay.
- Stale or missing data widens uncertainty or abstains (`NOT SURE`); it never downgrades a confirmed hard alert.
- Quota reservation is atomic and precedes every provider request; replay fixtures replace live calls in tests.
- Predictions are reproducible: distributions, seeds, policy versions, and input hashes are persisted per evaluation.
- Provisional numbers (thresholds, sigmas, buffers) are labelled assumptions until replay evidence tunes them.

## Residual engineering tickets (acceptance-tested, phase-gated)

| Ticket | Description | Acceptance test | Gate |
|---|---|---|---|
| T-01 | Train 1 slack-fallback wording must affirm §6 safe-direction stale-median machinery (not zero-only) | T1-missing slack fixtures match §6 component-wise behavior | Phase 0 touch-up |
| T-02 | Confidence bands need an explicit L3-forecast clause | L3-backed evaluations map to exactly one band | Phase 7 (before first L3 use) |
| T-03 | `evaluation_id` must bind the L3 forecast artifact | Same-model forecast refresh yields a distinct ID | Phase 7 (before first L3 use) |
| T-04 | Notification-group mismatch recovery playbook + TTL exemption for unacknowledged members | Mismatch recovers without subset publish; TTL never deletes pending members | Phase 11 |
| T-05 | GET slack `component_sources` shape vs snapshot audit object; closed reason/label vocabularies | Contract shapes match; vocabularies enumerated | Phase 3/9 fixture authoring |
| T-06 | Registration validity criterion + `scheduled_buffer_seconds` formula | Invalid-connection fixtures deterministic | Phase 3 |
| T-07 | Journey-registration request idempotency | Retried POST yields one journey | Phase 10 |
| T-08 | `STALE` confidence value is currently unreachable — document as reserved/defensive | Bands document reserved status | Touch-up |

No ticket above reopens architecture. T-01 is the only Phase 0-scope item; the rest are owned by their named phases.
