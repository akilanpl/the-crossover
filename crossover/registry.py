"""Shared train-run monitoring registry (ADR-001).

One logical monitoring target per unique TrainRun, however many journeys
attach to it. A newly accepted observation re-evaluates every attached
ACTIVE journey exactly once per observation; journeys keep independent
evaluation contexts. The physical scheduler decision is a global due-run
sweeper: one schedule scans due runs instead of one schedule per run.
"""
from __future__ import annotations

import datetime as dt
import threading

from crossover.domain import Clock, TrainRun, TrainRunId, ensure_utc, utcnow


class RegistryError(Exception):
    pass


class TrainRunRegistry:
    """In-memory registry; persistence adapters wrap this logic in Phase 6."""

    def __init__(self, clock: Clock | None = None):
        self._clock = clock
        self._runs: dict[str, TrainRun] = {}
        self._journeys: dict[str, set[str]] = {}
        self._notified: set[tuple[str, str]] = set()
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
        """Attach idempotently; True when newly attached."""
        with self._lock:
            if run_key not in self._runs:
                raise RegistryError(f"unknown train run {run_key}")
            attached = self._journeys.setdefault(run_key, set())
            if journey_id in attached:
                return False
            attached.add(journey_id)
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
                           evaluator) -> tuple:
        """Fan out one accepted observation to attached journeys exactly once.

        `evaluator(journey_id, observation_id)` runs once per journey for a
        given observation; repeats are no-ops. Returns the journey ids that
        were (re)evaluated by this call.
        """
        evaluated = []
        with self._lock:
            for journey_id in sorted(self._journeys.get(run_key, set())):
                marker = (journey_id, observation_id)
                if marker in self._notified:
                    continue
                self._notified.add(marker)
                evaluated.append(journey_id)
        for journey_id in evaluated:
            evaluator(journey_id, observation_id)
        return tuple(evaluated)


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
