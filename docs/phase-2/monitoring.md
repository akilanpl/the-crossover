# Phase 2 — Shared Train-Run Monitoring

Per ADR-001, polling happens once per unique train run
(`provider_namespace + operator_namespace + train_number + service_date`),
however many passenger journeys attach to it.

## Rules implemented (`registry.py`)

- `get_or_create` is idempotent: a new passenger journey can never create a
  second poll target for an already monitored run.
- `attach_journey`/`detach_journey` are idempotent; attaching to an unknown
  run raises `RegistryError`.
- Attaching an eligible journey to an inactive non-terminal run
  reactivates it with an immediately-due poll slot, so the sweeper returns
  it again. Terminal cancelled/diverted/short-terminated runs stay
  inactive; reactivation never creates a second logical run.
- `notify_observation` fans out with a structured `FanoutResult`
  (`completed`, `failed`, `skipped`, `pending`). Delivery is claimed per
  journey/observation pair before the evaluator runs and marked delivered
  only after it succeeds: a throw is recorded as failed, the claim is
  released for retry, and every other eligible journey is still attempted.
  Repeats retry failed pairs, skip delivered pairs, and report pairs
  claimed by a concurrent caller as pending without running the callback
  twice. Evaluators receive the deterministic `(journey_id,
  observation_id)` identity and must be idempotent on it.
- `slot_for` derives deterministic UTC poll slots from interval boundaries.
- `DueRunSweeper.due_runs` is the physical scheduler decision for Phase 2:
  a single global sweeper scans runs whose `next_poll_at` has arrived
  instead of one EventBridge schedule per run (simpler at low run counts;
  revisit in Phase 6 if run volume demands per-run schedules).
- `deactivate_if_unused` retires a run only after its last journey detaches.

## Delivery guarantee (stated honestly)

In-memory guarantee: retryable at-least-once with per-process dedup. No
delivered pair is re-evaluated; no failed pair is silently dropped. Durable
distributed exactly-once delivery (outbox/transactional fan-out) is
deferred to its designated later phase and is not claimed here.

## What is NOT enabled

No continuous polling, no background provider access, no timers or
schedulers run in this phase. The sweeper is a pure query interface;
driving it on a schedule is a Phase 6 deployment concern behind the quota
manager and retention gates.
