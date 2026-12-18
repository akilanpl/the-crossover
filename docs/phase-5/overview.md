# Phase 5 — Decision Engine and Passenger Experience

Pure domain layer that converts a Phase 4 connection-risk evaluation
plus accepted railway facts into a journey state, a deterministic
decision, logical notification events and a passenger-facing response.

## Module map

| File | Responsibility |
|---|---|
| `crossover/policy.py` | Thresholds, usability, counters, hysteresis, cooldown, confidence, slack, plausibility, `evaluate()` |
| `crossover/hardfacts.py` | Hard-fact vocabulary, acceptance, stable identities |
| `crossover/notify.py` | Logical events, groups, idempotent store, message templates |
| `crossover/alternatives.py` | Next-service selection, conservative ready time |
| `crossover/usecase.py` | Orchestration: evidence adaptation, materialization, alternatives |
| `crossover/identity.py` | Canonical encoding, hashing, `PolicyError` |

## Key contracts

- Frozen source: `docs/specification/alert-policy.md`, the 16-case
  catalogue, and the Phase 0 data contracts. Where this layer and the
  frozen text disagree, the frozen text wins; deviations are recorded
  in the acceptance report, not silently adopted.
- `evaluate_journey()` is framework-independent and side-effect free
  except for the injected in-memory outbox. No HTTP, AWS, credentials,
  transport or UI code.
- Probability is never calibrated here. `p_miss` is raw Phase 4
  output labelled `NOT_CALIBRATED`; the zero-miss upper bound travels
  with its documented meaning only.
- REPLAY/SIMULATED inputs are honored only with `replay_mode=True`,
  and even then confidence never exceeds DEGRADED.

## Caller responsibilities (not inferred by the engine)

Before invoking the risk engine or this use case, the caller verifies
each estimate against the intended connection legs: train number,
train-run identity, service date, transfer station, event type
(Train 1 arrival, Train 2 departure), stop sequence, role, provenance,
freshness and quality eligibility under the Phase 3 contract. The
engine validates role/event and records hashed lineage, but hashed
IDs do not prove the caller scoped the inputs correctly.

## Boundaries

- No live provider calls, exception-feed dependency, or AWS wiring.
- No ML, LLM, or calibrated-probability claims.
- No Phase 6 transport, API, auth, or deployment work.
- Train 1 prior substitution is denied by default (see
  `decision-engine.md`); hard-fact automation from the unverified
  provider exceptions feed stays disabled.
