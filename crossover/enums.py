"""Frozen-spec enumerations (v0.8 data contracts).

Risk, lifecycle, confidence and presentation are intentionally separate
types: they must never be collapsed into one status field.
"""
from __future__ import annotations

import enum


class TrainState(str, enum.Enum):
    NOT_STARTED = "NOT_STARTED"
    RUNNING = "RUNNING"
    DELAYED = "DELAYED"
    CANCELLED = "CANCELLED"
    DIVERTED = "DIVERTED"
    SHORT_TERMINATED = "SHORT_TERMINATED"
    ARRIVED = "ARRIVED"
    DEPARTED = "DEPARTED"
    UNKNOWN = "UNKNOWN"


TERMINAL_TRAIN_STATES = frozenset(
    {
        TrainState.CANCELLED,
        TrainState.DIVERTED,
        TrainState.SHORT_TERMINATED,
    }
)


class LifecycleStatus(str, enum.Enum):
    PENDING_VALIDATION = "PENDING_VALIDATION"
    ACTIVE = "ACTIVE"
    MISSED = "MISSED"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    INVALID = "INVALID"


TERMINAL_LIFECYCLE_STATES = frozenset(
    {
        LifecycleStatus.MISSED,
        LifecycleStatus.COMPLETED,
        LifecycleStatus.CANCELLED,
        LifecycleStatus.INVALID,
    }
)


class RiskTier(str, enum.Enum):
    FINE = "FINE"
    WATCH = "WATCH"
    ACT_NOW = "ACT_NOW"
    CLEARED = "CLEARED"


class PresentedTier(str, enum.Enum):
    FINE = "FINE"
    WATCH = "WATCH"
    ACT_NOW = "ACT_NOW"
    CLEARED = "CLEARED"
    NOT_SURE = "NOT_SURE"


class DataConfidence(str, enum.Enum):
    HIGH = "HIGH"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"


class Provenance(str, enum.Enum):
    LIVE = "LIVE"
    ESTIMATED = "ESTIMATED"
    REPLAY = "REPLAY"
    SIMULATED = "SIMULATED"


class ObservationQuality(str, enum.Enum):
    ACCEPTED = "ACCEPTED"
    STALE = "STALE"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    IMPLAUSIBLE = "IMPLAUSIBLE"
    SCHEMA_INVALID = "SCHEMA_INVALID"
    MISSING_FIELDS = "MISSING_FIELDS"
    REJECTED = "REJECTED"


class PollResult(str, enum.Enum):
    SUCCESS = "SUCCESS"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    QUOTA_BLOCKED = "QUOTA_BLOCKED"
    INVALID_PAYLOAD = "INVALID_PAYLOAD"


class ReservationState(str, enum.Enum):
    RESERVED = "RESERVED"
    IN_FLIGHT = "IN_FLIGHT"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"


class CautionLevel(str, enum.Enum):
    RELAXED = "RELAXED"
    BALANCED = "BALANCED"
    CAUTIOUS = "CAUTIOUS"


class Familiarity(str, enum.Enum):
    REGULAR = "REGULAR"
    OCCASIONAL = "OCCASIONAL"
    FIRST_TIME = "FIRST_TIME"
