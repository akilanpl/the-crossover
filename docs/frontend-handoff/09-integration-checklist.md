# I. Integration Checklist

Complete these against the local demo before handoff review. Every
item must pass with evidence, not assertion.

- [ ] Consumes `evaluate_journey` (or an owned thin adapter over
  it) — no parallel reimplementation of thresholds, counters, or
  identity rules.
- [ ] Handles nullable and unavailable values: `p_miss: null`,
  missing medians, absent alternatives, empty reasons all render
  explicitly; nothing crashes on `None`.
- [ ] Displays provenance and freshness per estimate (LIVE age,
  ESTIMATED method, REPLAY/SIMULATED demo labels).
- [ ] Preserves lifecycle / risk tier / confidence / presented
  tier as four separate displays.
- [ ] Supports FINE, WATCH, ACT_NOW (both causes), CLEARED,
  NOT_SURE, and MISSED with the matrix copy.
- [ ] Never invents train details: no fabricated times, platforms,
  delays, services, or recovery actions.
- [ ] Does not mislabel uncalibrated probability: every P(miss)
  shows NOT_CALIBRATED; zero-miss shows the upper bound + note.
- [ ] Respects the permanent hard-fact lock: lock notice shown, no
  recovery CTA, no dismiss/unlock control.
- [ ] Handles duplicate responses and backend errors: idempotent
  render, safe retry, group-level claim semantics preserved.
- [ ] Passes the fixture-backed integration checks in
  `tests/test_phase6_integration.py` (445-suite green) and the
  demo in `demo/corridor_demo.py` reproduces every documented
  payload shape.
