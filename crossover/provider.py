"""Provider boundary: ports, fake provider, RailRadar normalization.

No network I/O lives here or anywhere in Phase 2. The RailRadar mapper
follows Phase 1 live evidence and marks everything else UNKNOWN or
UNAVAILABLE. Exception-triggered hard facts default to DISABLED until the
exception endpoint is verified (Phase 1 gap carried forward).
"""
from __future__ import annotations

import dataclasses

from crossover.enums import TrainState


class ProviderError(Exception):
    pass


class CapabilityDisabled(ProviderError):
    """Raised when a default-disabled provider capability is invoked."""


class ProviderPort:
    """Interface the poller will use in later phases (fake-backed in tests)."""

    def get_live(self, train_number: str, service_date: str) -> dict:
        raise NotImplementedError

    def get_schedule(self, train_number: str) -> dict:
        raise NotImplementedError

    def trains_between(self, from_code: str, to_code: str) -> dict:
        raise NotImplementedError

    def get_delay_profile(self, train_number: str) -> dict:
        raise NotImplementedError

    def station_board(self, station_code: str) -> dict:
        raise NotImplementedError


class FakeProvider(ProviderPort):
    """Scripted in-memory provider for tests. Never touches a network."""

    def __init__(self, scripts: dict | None = None):
        self._scripts = dict(scripts or {})
        self.calls: list = []

    def script(self, method: str, payload: dict) -> None:
        self._scripts[method] = payload

    def _answer(self, method: str, *args):
        self.calls.append((method,) + tuple(args))
        if method not in self._scripts:
            raise ProviderError(f"no scripted {method} response")
        payload = self._scripts[method]
        if isinstance(payload, Exception):
            raise payload
        return payload

    def get_live(self, train_number, service_date):
        return self._answer("get_live", train_number, service_date)

    def get_schedule(self, train_number):
        return self._answer("get_schedule", train_number)

    def trains_between(self, from_code, to_code):
        return self._answer("trains_between", from_code, to_code)

    def get_delay_profile(self, train_number):
        return self._answer("get_delay_profile", train_number)

    def station_board(self, station_code):
        return self._answer("station_board", station_code)


# Verified per-stop delay keys (Phase 1 Probes 014-015). Arrival-side and
# departure-side values are different signals and are never interchanged.
ARRIVAL_DELAY_KEYS = ("delayArrival", "delay_arrival", "arrivalDelay")
DEPARTURE_DELAY_KEYS = ("delayDeparture", "delay_departure", "departureDelay")


def pick_delay(entry: dict, keys: tuple) -> object:
    for key in keys:
        if key in entry and entry[key] is not None:
            return entry[key]
    return None


def station_delay(entry: dict, *, event: str):
    """Extract the transfer-relevant delay for one route entry.

    event "arrival" reads arrival-side keys only; "departure" reads
    departure-side keys only. Returns None when absent — never zero.
    """
    if event == "arrival":
        return pick_delay(entry, ARRIVAL_DELAY_KEYS)
    if event == "departure":
        return pick_delay(entry, DEPARTURE_DELAY_KEYS)
    raise ValueError("event must be 'arrival' or 'departure'")


@dataclasses.dataclass(frozen=True)
class ExceptionCoverage:
    available: bool
    reason: str = ""


def exception_coverage(payload: dict) -> ExceptionCoverage:
    """A missing `exceptions` key means coverage is UNAVAILABLE.

    It must never be normalized into an empty list implying that no
    exceptions occurred (Phase 1 finding: neither live payload carried
    the key although docs show an empty array when none).
    """
    if not isinstance(payload, dict):
        return ExceptionCoverage(False, "not_a_mapping")
    data = payload.get("data", payload)
    if not isinstance(data, dict):
        return ExceptionCoverage(False, "no_data_envelope")
    if "exceptions" not in data:
        return ExceptionCoverage(False, "exceptions_key_absent")
    if not isinstance(data["exceptions"], list):
        return ExceptionCoverage(False, "exceptions_malformed")
    return ExceptionCoverage(True, "exceptions_list_present")


# Exact hard-fact vocabulary (frozen alert-policy §5). Anything else is
# rejected before event creation.
VALID_HARD_FACT_PAIRS = frozenset({
    ("TRAIN1", "CANCELLED"),
    ("TRAIN1", "DIVERTED"),
    ("TRAIN1", "SHORT_TERMINATED_BEFORE_TRANSFER"),
    ("TRAIN1", "TRANSFER_STOP_SKIPPED"),
    ("TRAIN2", "CANCELLED"),
    ("TRAIN2", "DIVERTED"),
    ("TRAIN2", "SHORT_TERMINATED_BEFORE_TRANSFER"),
    ("TRAIN2", "TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE"),
    ("TRAIN2", "TRANSFER_STOP_SKIPPED"),
    ("TRAIN2", "DEPARTED_TRANSFER_STATION"),
})


class ExceptionCapabilityGate:
    """Default-disabled gate for provider exception hard facts.

    The interface and deterministic vocabulary validation exist and are
    covered by synthetic tests, but production decisions must not flow
    from the unverified exception endpoint until verification flips the
    switch with explicit evidence.
    """

    def __init__(self, enabled: bool = False):
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        return self._enabled

    def validate_pair(self, train_role: str, operational_event_type: str) -> bool:
        """Pure vocabulary check; works regardless of the gate."""
        return (train_role, operational_event_type) in VALID_HARD_FACT_PAIRS

    def interpret(self, train_role: str, operational_event_type: str) -> dict:
        """Return the normalized hard-fact record or raise when disabled."""
        if not self._enabled:
            raise CapabilityDisabled(
                "provider exception hard facts are disabled pending verification")
        if not self.validate_pair(train_role, operational_event_type):
            raise ProviderError(f"invalid hard-fact pair {(train_role, operational_event_type)}")
        return {"train_role": train_role,
                "operational_event_type": operational_event_type,
                "accepted": True}


# Provider raw statuses observed or documented in Phase 1. Anything else
# normalizes to UNKNOWN with the original string preserved.
STATUS_VOCABULARY = frozenset({
    "running", "delayed", "cancelled", "diverted", "arrived", "departed",
    "not_started", "upcoming", "at-station", "between-stations",
    "notstarted", "scheduled",
})


def normalize_provider_status(raw: str) -> TrainState:
    """Map a provider status string; unfamiliar values stay UNKNOWN."""
    key = str(raw or "").strip().lower().replace(" ", "_")
    mapping = {
        "running": TrainState.RUNNING,
        "delayed": TrainState.DELAYED,
        "cancelled": TrainState.CANCELLED,
        "diverted": TrainState.DIVERTED,
        "arrived": TrainState.ARRIVED,
        "departed": TrainState.DEPARTED,
        "not_started": TrainState.NOT_STARTED,
        "notstarted": TrainState.NOT_STARTED,
    }
    return mapping.get(key, TrainState.UNKNOWN)
