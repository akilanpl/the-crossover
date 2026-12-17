# Phase 2 — Shared Train-Run Monitoring

Per ADR-001, polling happens once per unique train run
(`provider_namespace + operator_namespace + train_number + service_date`),
however many passenger journeys attach to it.

## Rules implemented (`registry.py`)

- `get_or_create` is idempotent: a new passenger journey can never create a
  second poll target for an already monitored run.
- `attach_journey`/`detach_journey` are idempotent; attaching to an unknown
  run raises `RegistryError`.
- `notify_observation` re-evaluates every attached journey exactly once per
  observation id; repeats are no-ops while new observations fan out again.
- `slot_for` derives deterministic UTC poll slots from interval boundaries.
- `DueRunSweeper.due_runs` is the physical scheduler decision for Phase 2:
  a single global sweeper scans runs whose `next_poll_at` has arrived
  instead of one EventBridge schedule per run (simpler at low run counts;
  revisit in Phase 6 if run volume demands per-run schedules).
- `deactivate_if_unused` retires a run only after its last journey detaches.

## What is NOT enabled

No continuous polling, no background provider access, no timers or
schedulers run in this phase. The sweeper is a pure query interface;
driving it on a schedule is a Phase 6 deployment concern behind the quota
manager and retention gates.
