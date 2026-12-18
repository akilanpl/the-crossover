# Frontend Handoff — The CrossOver Passenger Experience

This package hands the passenger-facing work to the frontend owner.
It is derived from the accepted Phase 5 backend (`crossover/`,
commit `32bdd48`) plus the Phase 6 integration suite and demo — not
from mockups. Every payload shape below was captured from real code.

## Contents

| Doc | Covers |
|---|---|
| `01-product-brief.md` | What the system does and does not claim |
| `02-screens-navigation.md` | Screen inventory and flow |
| `03-state-matrix.md` | Backend states mapped to UI |
| `04-contracts.md` | Field-level contracts with real example payloads |
| `05-provenance-display.md` | Provenance, confidence, calibration display rules |
| `06-edge-states.md` | Edge states and what the UI must/must not do |
| `07-notification-alternative-cards.md` | Card content contracts |
| `08-implementation-guidance.md` | Grounded formatting, error and loading rules |
| `09-integration-checklist.md` | Teammate verification checklist |
| `10-local-demo.md` | Deterministic demo path and evidence |

## How to use this package

1. Read the product brief and state matrix first.
2. Build against `04-contracts.md` field tables, not prose.
3. Run the demo in `10-local-demo.md` and compare your screens
   against the captured payloads.
4. Work through `09-integration-checklist.md` before handoff review.

The canonical backend entry point is `crossover/usecase.py`
`evaluate_journey()`, a framework-independent function. There is no
production HTTP API, auth layer, or notification transport: the
frontend (or its thin adapter) calls the use-case layer in-process
or through a locally hosted adapter the frontend team owns. Do not
invent train times, platforms, delays, or probabilities — every
displayed value must come from a response field documented here, and
absent values must be shown as absent.
