"""Retention-guarded storage (provider-data policy enforcement).

Default state is deny: operational short-term cache, long-term history,
S3 archival, ML datasets/training and exception hard-fact writes are all
disabled until the owner records explicit permission. Only normalized
operational state (current train/journey/quota facts, never raw provider
bodies) may persist, and only through policy-checked repositories — the
guard wraps every write path so direct repository calls cannot bypass it
by accident.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import os
import threading


class PolicyDenied(Exception):
    """Raised when a write violates the active retention policy."""


@dataclasses.dataclass(frozen=True)
class ProviderDataGrant:
    """Immutable evidence of written provider permission.

    No valid grant exists in this repository and none may be constructed
    without owner-held written permission. Persistent adapters require a
    valid grant before accepting provider-derived state; every other
    value, including a missing grant, denies.
    """

    grant_id: str = ""
    scope: tuple = ()
    granted_by: str = ""
    granted_at: str = ""
    expires_at: str | None = None

    def reject_reason(self, capability: str, now: dt.datetime) -> str | None:
        """None when this grant authorizes persistent `capability`, else why."""
        if not self.grant_id or not self.granted_by or not self.granted_at:
            return "grant lacks identity/issuer/timestamp evidence"
        if capability not in tuple(self.scope):
            return f"grant scope {list(self.scope)} does not cover {capability}"
        if self.expires_at is not None:
            try:
                expiry = dt.datetime.fromisoformat(self.expires_at)
            except ValueError:
                return "grant expiry is not a valid ISO instant"
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=dt.timezone.utc)
            instant = now if now.tzinfo is not None else now.replace(tzinfo=dt.timezone.utc)
            if instant > expiry:
                return "grant has expired"
        return None


@dataclasses.dataclass(frozen=True)
class RetentionPolicy:
    """Central switchboard. Everything defaults to denied.

    `allow_operational_state` covers ephemeral in-memory processing and
    non-provider/user-originated operational data only. Provider-derived
    persistent writes additionally require `provider_data_grant`; no
    default configuration supplies one.
    """

    allow_operational_state: bool = True
    allow_operational_cache: bool = False
    allow_history: bool = False
    allow_archive: bool = False
    allow_ml_datasets: bool = False
    allow_ml_training: bool = False
    allow_exception_hard_facts: bool = False
    provider_data_grant: ProviderDataGrant | None = None

    def check(self, capability: str) -> None:
        allowed = {
            "operational_state": self.allow_operational_state,
            "operational_cache": self.allow_operational_cache,
            "history": self.allow_history,
            "archive": self.allow_archive,
            "ml_datasets": self.allow_ml_datasets,
            "ml_training": self.allow_ml_training,
            "exception_hard_facts": self.allow_exception_hard_facts,
        }.get(capability, False)
        if not allowed:
            raise PolicyDenied(f"retention capability denied: {capability}")

    def check_provider_persistence(self, capability: str, now: dt.datetime) -> None:
        """Gate provider-derived persistent writes on an explicit grant."""
        grant = self.provider_data_grant
        if grant is None:
            raise PolicyDenied(
                f"provider-derived persistent {capability} denied: "
                "no permission grant (default-deny)")
        reason = grant.reject_reason(capability, now)
        if reason is not None:
            raise PolicyDenied(
                f"provider-derived persistent {capability} denied: {reason}")


DENY_ALL = RetentionPolicy(
    allow_operational_state=False,
    allow_operational_cache=False,
    allow_history=False,
    allow_archive=False,
    allow_ml_datasets=False,
    allow_ml_training=False,
    allow_exception_hard_facts=False,
)


def _reject_raw_body(value: object, path: str = "$") -> None:
    """Refuse anything shaped like a retained raw provider payload."""
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).lower()
            if lowered in ("raw_payload", "raw_body", "raw_response"):
                raise PolicyDenied(f"raw provider body refused at {path}.{key}")
            _reject_raw_body(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _reject_raw_body(item, f"{path}[{index}]")


class _InnerOperationalStore:
    """Module-private state holder; only reachable via GuardedStore."""

    def __init__(self):
        self._lock = threading.RLock()
        self.runs: dict = {}
        self.journeys: dict = {}
        self.observations: dict = {}
        self.quota: dict = {}


class GuardedStore:
    """Policy-checked facade. Construct only via StoreFactory."""

    def __init__(self, policy: RetentionPolicy, inner: _InnerOperationalStore):
        object.__setattr__(self, "_policy", policy)
        object.__setattr__(self, "_inner", inner)

    def __setattr__(self, name, value):
        raise PolicyDenied("stores are immutable facades; use write methods")

    def _guarded(self, capability: str, payload: object) -> None:
        self._policy.check(capability)
        _reject_raw_body(payload)

    def put_run(self, run) -> None:
        self._guarded("operational_state", {"key": run.key})
        with self._inner._lock:
            self._inner.runs[run.key] = run

    def put_journey(self, journey) -> None:
        self._guarded("operational_state", {"id": journey.journey_id})
        with self._inner._lock:
            self._inner.journeys[journey.journey_id] = journey

    def put_observation(self, observation) -> None:
        self._guarded("operational_state", {"id": observation.observation_id})
        with self._inner._lock:
            self._inner.observations[observation.observation_id] = observation

    def put_cached_payload(self, key: str, payload: object) -> None:
        """Provider-shaped short-term cache entry: denied by default."""
        self._guarded("operational_cache", {"key": key, "payload": payload})

    def archive_history(self, key: str, payload: object) -> None:
        """Long-term history/S3 archival: denied by default."""
        self._guarded("history", {"key": key, "payload": payload})
        self._guarded("archive", {"key": key, "payload": payload})

    def put_ml_dataset(self, key: str, payload: object) -> None:
        """ML dataset retention: denied by default."""
        self._guarded("ml_datasets", {"key": key, "payload": payload})

    def record_exception_fact(self, fact: dict) -> None:
        """Exception-triggered hard-fact write: denied by default."""
        self._guarded("exception_hard_facts", fact)
        with self._inner._lock:
            self._inner.quota.setdefault("exception_facts", []).append(fact)

    def get_run(self, key: str):
        with self._inner._lock:
            return self._inner.runs.get(key)

    def get_journey(self, journey_id: str):
        with self._inner._lock:
            return self._inner.journeys.get(journey_id)

    def get_observation(self, observation_id: str):
        with self._inner._lock:
            return self._inner.observations.get(observation_id)


class StoreFactory:
    """Single construction point; never hands out unguarded stores."""

    @staticmethod
    def in_memory(policy: RetentionPolicy | None = None) -> GuardedStore:
        return GuardedStore(policy or RetentionPolicy(), _InnerOperationalStore())


class DynamoOperationalStore:
    """DynamoDB-oriented operational contract over an injected client.

    Duck-typed client ({get_item, put_item}); no AWS SDK import. Only
    normalized operational state may be written; raw bodies are refused
    before the client is ever called. Provider-derived runs are denied by
    default and require an explicit permission grant; the in-memory
    GuardedStore instead permits ephemeral offline processing. Never
    connect a real client here.
    """

    def __init__(self, table, table_name: str, policy: RetentionPolicy | None = None):
        self._table = table
        self._table_name = table_name
        self._policy = policy or RetentionPolicy()

    def put_run(self, run) -> None:
        self._policy.check("operational_state")
        item = {"pk": f"RUN#{run.key}", "train_state": run.train_state.value,
                "updated_at": run.updated_at.isoformat()}
        _reject_raw_body(item)
        if getattr(run, "provider_derived", False):
            self._policy.check_provider_persistence(
                "operational_state",
                dt.datetime.now(dt.timezone.utc))
        self._table.put_item(TableName=self._table_name, Item=item)

    def put_journey(self, journey) -> None:
        self._policy.check("operational_state")
        item = {"pk": f"JOU#{journey.journey_id}",
                "lifecycle": journey.lifecycle_status.value,
                "risk_tier": journey.risk_tier.value,
                "state_version": journey.state_version}
        _reject_raw_body(item)
        self._table.put_item(TableName=self._table_name, Item=item)

    def get_run(self, key: str):
        response = self._table.get_item(TableName=self._table_name,
                                        Key={"pk": f"RUN#{key}"})
        return response.get("Item")


class ReplayFixtureStore:
    """Read-only access to checked-in synthetic/replay fixtures."""

    def __init__(self, fixtures_dir: str):
        self._dir = os.path.realpath(fixtures_dir)

    def load(self, name: str) -> dict:
        if not isinstance(name, str) or not name or os.path.isabs(name):
            raise PolicyDenied(f"fixture name refused: {name!r}")
        candidate = os.path.realpath(os.path.join(self._dir, name))
        if candidate != self._dir and not candidate.startswith(self._dir + os.sep):
            raise PolicyDenied(f"fixture path escapes fixture root: {name!r}")
        if os.path.isdir(candidate):
            raise PolicyDenied(f"fixture is a directory: {name!r}")
        try:
            with open(candidate, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except FileNotFoundError as exc:
            raise PolicyDenied(f"fixture not found: {name!r}") from exc
        provenance = payload.get("provenance", "")
        if provenance not in ("REPLAY", "SIMULATED", "SYNTHETIC"):
            raise PolicyDenied(f"fixture {name} lacks replay/synthetic provenance")
        return payload
