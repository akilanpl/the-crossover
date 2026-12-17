"""Shared train-run monitoring registry (ADR-001).

One logical monitoring target per unique TrainRun, however many journeys
attach to it. A newly accepted observation re-evaluates every attached
ACTIVE journey; journeys keep independent evaluation contexts. Delivery
is retryable at-least-once with in-memory dedup: a journey/observation
pair is marked complete only after its evaluator succeeds, so a failed
evaluator never loses sibling or future work. The physical scheduler
decision is a global due-run sweeper: one schedule scans due runs instead
of one schedule per run.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import threading

from crossover.domain import Clock, TrainRun, TrainRunId, ensure_utc, utcnow
from crossover.enums import TERMINAL_TRAIN_STATES


class RegistryError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class FanoutResult:
    """Structured outcome of one fan-out pass over attached journeys."""

    completed: tuple = ()
    failed: tuple = ()
    skipped: tuple = ()
    pending: tuple = ()


_DELIVERED = "DELIVERED"
_IN_FLIGHT = "IN_FLIGHT"


class TrainRunRegistry:
    """In-memory registry; persistence adapters wrap this logic in Phase 6."""

    def __init__(self, clock: Clock | None = None):
        self._clock = clock
        self._runs: dict[str, TrainRun] = {}
        self._journeys: dict[str, set[str]] = {}
        self._deliveries: dict[tuple[str, str], str] = {}
        self._lock = threading.RLock()

    def _now(self) -> dt.datetime:
        return self._clock.now() if self._clock is not None else utcnow()

    def get_or_create(self, run_id: TrainRunId) -> TrainRun:
        """Idempotent: an existing run is returned, never duplicated."""
        with self._lock:
            run = self._runs.get(run_id.key)
            if run is None:
                run = TrainRun(run_id=run_id, updated_at=self._now())
                self._runs[run_id.key] = run
                self._journeys.setdefault(run_id.key, set())
            return run

    def attach_journey(self, run_key: str, journey_id: str) -> bool:
        """Attach idempotently; True when newly attached.

        Attaching an eligible journey to an inactive non-terminal run
        reactivates it with an immediately-due poll slot, so the sweeper
        picks it up again. Terminal cancelled/diverted/short-terminated
        runs stay inactive.
        """
        with self._lock:
            run = self._runs.get(run_key)
            if run is None:
                raise RegistryError(f"unknown train run {run_key}")
            attached = self._journeys.setdefault(run_key, set())
            if journey_id in attached:
                return False
            attached.add(journey_id)
            if not run.active and run.train_state not in TERMINAL_TRAIN_STATES:
                run.active = True
                run.next_poll_at = self._now()
                run.updated_at = self._now()
            return True

    def detach_journey(self, run_key: str, journey_id: str) -> bool:
        with self._lock:
            attached = self._journeys.get(run_key, set())
            if journey_id in attached:
                attached.remove(journey_id)
                return True
            return False

    def journeys_for(self, run_key: str) -> tuple:
        with self._lock:
            return tuple(sorted(self._journeys.get(run_key, set())))

    def runs_snapshot(self) -> tuple:
        """Read-only (key, TrainRun) pairs for sweeper/scheduler ports."""
        with self._lock:
            return tuple(self._runs.items())

    def deactivate_if_unused(self, run_key: str) -> bool:
        """Mark a run inactive only when no journey remains attached."""
        with self._lock:
            run = self._runs.get(run_key)
            if run is None:
                raise RegistryError(f"unknown train run {run_key}")
            if self._journeys.get(run_key):
                return False
            run.active = False
            run.updated_at = self._now()
            return True

    def notify_observation(self, run_key: str, observation_id: str,
                           evaluator) -> FanoutResult:
        """Fan out one accepted observation to attached journeys.

        `evaluator(journey_id, observation_id)` carries the deterministic
        idempotency identity, so evaluators must be idempotent on that pair
        and safe to retry. Delivery is claimed before the callback runs and
        marked delivered only after it succeeds: a throw is recorded as a
        failure, the claim is released for retry, and every other eligible
        journey is still attempted. A repeated call retries failed pairs,
        skips delivered pairs, and reports pairs claimed by a concurrent
        caller as pending without running the callback twice. Returns a
        structured result of completed, failed, skipped and pending ids.

        In-memory guarantee: retryable at-least-once with per-process
        dedup. Durable distributed exactly-once delivery is deferred to the
        outbox phase and is not claimed here.
        """
        due = []
        skipped = []
        pending = []
        with self._lock:
            for journey_id in sorted(self._journeys.get(run_key, set())):
                marker = (journey_id, observation_id)
                state = self._deliveries.get(marker)
                if state == _DELIVERED:
                    skipped.append(journey_id)
                elif state == _IN_FLIGHT:
                    pending.append(journey_id)
                else:
                    self._deliveries[marker] = _IN_FLIGHT
                    due.append(journey_id)
        completed = []
        failed = []
        for journey_id in due:
            try:
                evaluator(journey_id, observation_id)
            except Exception:  # noqa: BLE001 - recorded as failed, stays retryable
                failed.append(journey_id)
                with self._lock:
                    if self._deliveries.get((journey_id, observation_id)) == _IN_FLIGHT:
                        del self._deliveries[(journey_id, observation_id)]
            else:
                completed.append(journey_id)
                with self._lock:
                    self._deliveries[(journey_id, observation_id)] = _DELIVERED
        return FanoutResult(completed=tuple(completed), failed=tuple(failed),
                            skipped=tuple(skipped), pending=tuple(pending))


def slot_for(run_key: str, now: dt.datetime, interval_minutes: int) -> dt.datetime:
    """Deterministic poll slot: interval boundary at or before now (UTC)."""
    if interval_minutes < 1:
        raise ValueError("interval_minutes must be positive")
    instant = ensure_utc(now, "now").replace(second=0, microsecond=0)
    slot = instant - dt.timedelta(minutes=instant.minute % interval_minutes)
    return slot


class DueRunSweeper:
    """Global sweeper: one schedule scans runs due for polling."""

    def __init__(self, registry: TrainRunRegistry):
        self._registry = registry

    def due_runs(self, now: dt.datetime) -> tuple:
        """Run keys with next_poll_at reached and still active."""
        instant = ensure_utc(now, "now")
        due = []
        for key, run in self._registry.runs_snapshot():
            if not run.active:
                continue
            if run.next_poll_at is not None and run.next_poll_at <= instant:
                due.append(key)
        return tuple(sorted(due))
