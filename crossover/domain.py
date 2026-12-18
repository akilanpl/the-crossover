"""Domain entities and value objects (frozen v0.8 data contracts).

Conventions:
- Train numbers are strings (leading zeros preserved).
- All persisted instants are timezone-aware UTC datetimes; the origin-local
  service date and station IANA timezone travel alongside.
- An unavailable numeric field is None, never zero.
- Entities carry no I/O: clocks are injected via the Clock port.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover.enums import (
    CautionLevel,
    DataConfidence,
    Familiarity,
    LifecycleStatus,
    ObservationQuality,
    PollResult,
    PresentedTier,
    Provenance,
    ReservationState,
    RiskTier,
    TrainState,
)

# Frozen tunables referenced by the specification (provisional values kept).
STALE_AFTER_MINUTES = 25
FRESH_WITHIN_MINUTES = 10
DEFAULT_BOARDING_CUTOFF_SECONDS = 180
DEFAULT_POLICY_VERSION = "crossover-alert-v0.6"


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def ensure_utc(instant: dt.datetime, field: str) -> dt.datetime:
    if not isinstance(instant, dt.datetime) or instant.tzinfo is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return instant.astimezone(dt.timezone.utc)


class Clock:
    """Port: source of current time."""

    def now(self) -> dt.datetime:
        raise NotImplementedError


class SystemClock(Clock):
    def now(self) -> dt.datetime:
        return utcnow()


class FixedClock(Clock):
    def __init__(self, instant: dt.datetime):
        self._instant = ensure_utc(instant, "instant")

    def now(self) -> dt.datetime:
        return self._instant

    def advance(self, delta: dt.timedelta) -> None:
        self._instant = self._instant + delta


@dataclasses.dataclass(frozen=True)
class TrainRunId:
    """Namespaced train-run identity.

    Key: provider_namespace + operator_namespace + train_number +
    origin-local service_date (departure date at the origin station).
    """

    provider_namespace: str
    operator_namespace: str
    train_number: str
    service_date: dt.date

    def __post_init__(self) -> None:
        if not self.provider_namespace or not self.operator_namespace:
            raise ValueError("namespaces must be non-empty")
        if not isinstance(self.train_number, str) or not self.train_number:
            raise ValueError("train_number must be a non-empty string")
        if not isinstance(self.service_date, dt.date):
            raise ValueError("service_date must be a date")

    @property
    def key(self) -> str:
        return "|".join(
            [
                self.provider_namespace,
                self.operator_namespace,
                self.train_number,
                self.service_date.isoformat(),
            ]
        )

    def __str__(self) -> str:
        return self.key


@dataclasses.dataclass(frozen=True)
class StationScheduleEntry:
    station_code: str
    station_name: str = ""
    sequence: int = 0
    is_halt: bool = True
    scheduled_arrival_utc: dt.datetime | None = None
    scheduled_departure_utc: dt.datetime | None = None
    arrival_day_offset: int = 1
    departure_day_offset: int = 1
    platform: str = ""

    def __post_init__(self) -> None:
        if not self.station_code:
            raise ValueError("station_code must be non-empty")
        if self.sequence <= 0:
            raise ValueError("sequence must be positive")
        if self.scheduled_arrival_utc is not None:
            object.__setattr__(
                self, "scheduled_arrival_utc",
                ensure_utc(self.scheduled_arrival_utc, "scheduled_arrival_utc"),
            )
        if self.scheduled_departure_utc is not None:
            object.__setattr__(
                self, "scheduled_departure_utc",
                ensure_utc(self.scheduled_departure_utc, "scheduled_departure_utc"),
            )


@dataclasses.dataclass(frozen=True)
class ScheduleSnapshot:
    """Immutable timetable facts used for validation and timing."""

    schedule_snapshot_id: str
    source_namespace: str
    captured_at: dt.datetime
    service_date: dt.date
    station_timezone: str
    train_number: str
    operator_namespace: str
    entries: tuple = ()
    provenance: Provenance = Provenance.ESTIMATED

    def __post_init__(self) -> None:
        if not self.schedule_snapshot_id or not self.source_namespace:
            raise ValueError("snapshot identity must be non-empty")
        object.__setattr__(self, "captured_at", ensure_utc(self.captured_at, "captured_at"))
        sequences = [e.sequence for e in self.entries]
        if sequences != sorted(sequences) or len(set(sequences)) != len(sequences):
            raise ValueError("entries must be strictly sequence-ordered")

    def find_station(self, station_code: str) -> StationScheduleEntry | None:
        for entry in self.entries:
            if entry.station_code == station_code:
                return entry
        return None

    def transfer_index(self, station_code: str) -> int | None:
        for index, entry in enumerate(self.entries):
            if entry.station_code == station_code:
                return index
        return None


@dataclasses.dataclass(frozen=True)
class TrainObservation:
    """One normalized source observation (audit-complete, no raw payload)."""

    observation_id: str
    train_run_id: str
    source: str
    fetched_at: dt.datetime
    status_normalized: TrainState
    provenance: Provenance
    quality: ObservationQuality
    source_observed_at: dt.datetime | None = None
    delay_minutes: float | None = None
    status_raw: str = ""
    station_code: str = ""
    station_sequence: int = 0
    eta_utc: dt.datetime | None = None
    arrival_platform: str = ""
    departure_platform: str = ""
    payload_hash: str = ""
    source_request_id: str = ""
    source_timestamp_fallback: bool = False

    def __post_init__(self) -> None:
        if not self.observation_id or not self.train_run_id or not self.source:
            raise ValueError("observation identity must be non-empty")
        object.__setattr__(self, "fetched_at", ensure_utc(self.fetched_at, "fetched_at"))
        if self.source_observed_at is not None:
            object.__setattr__(
                self, "source_observed_at",
                ensure_utc(self.source_observed_at, "source_observed_at"),
            )
        if self.eta_utc is not None:
            object.__setattr__(self, "eta_utc", ensure_utc(self.eta_utc, "eta_utc"))

    def age_basis_instant(self) -> tuple[dt.datetime, bool]:
        """Return (age basis instant, used_fetch_fallback)."""
        if self.source_observed_at is not None:
            return self.source_observed_at, False
        return self.fetched_at, True


@dataclasses.dataclass
class TrainRun:
    """Mutable operational state for one shared namespaced train run."""

    run_id: TrainRunId
    active: bool = True
    train_state: TrainState = TrainState.UNKNOWN
    latest_observation_id: str = ""
    latest_observed_at: dt.datetime | None = None
    latest_fetched_at: dt.datetime | None = None
    latest_delay_minutes: float | None = None
    current_station_code: str = ""
    arrival_platform: str = ""
    departure_platform: str = ""
    source_quality: str = "UNKNOWN"
    next_poll_at: dt.datetime | None = None
    last_poll_result: PollResult | None = None
    provider_derived: bool = False
    provider_source: str = ""
    updated_at: dt.datetime = dataclasses.field(default_factory=utcnow)

    @property
    def key(self) -> str:
        return self.run_id.key


@dataclasses.dataclass
class Journey:
    """One passenger connection; risk, lifecycle and confidence stay separate."""

    journey_id: str
    train1_run_key: str
    train2_run_key: str
    transfer_station_code: str
    transfer_station_name: str = ""
    lifecycle_status: LifecycleStatus = LifecycleStatus.PENDING_VALIDATION
    risk_tier: RiskTier = RiskTier.FINE
    presented_tier: PresentedTier = PresentedTier.FINE
    data_confidence: DataConfidence = DataConfidence.UNAVAILABLE
    confidence_reason_codes: tuple = ()
    last_confirmed_risk_tier: RiskTier | None = None
    last_evaluated_at: dt.datetime | None = None
    last_usable_evaluation_id: str = ""
    state_version: int = 0
    train1_number: str = ""
    train2_number: str = ""
    service_date: dt.date | None = None
    station_timezone: str = "Asia/Kolkata"
    schedule_snapshot_id: str = ""
    train1_scheduled_arrival: dt.datetime | None = None
    train2_scheduled_departure: dt.datetime | None = None
    familiarity: Familiarity = Familiarity.OCCASIONAL
    extra_time_required: bool = False
    caution_level: CautionLevel = CautionLevel.BALANCED
    boarding_cutoff_seconds: int = DEFAULT_BOARDING_CUTOFF_SECONDS
    notification_endpoint_ref: str = ""
    owner_sub: str = ""
    created_at: dt.datetime = dataclasses.field(default_factory=utcnow)
    updated_at: dt.datetime = dataclasses.field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if not self.journey_id or not self.train1_run_key or not self.train2_run_key:
            raise ValueError("journey identity and train-run references must be non-empty")
        if not self.transfer_station_code:
            raise ValueError("transfer_station_code must be non-empty")
        if self.state_version < 0:
            raise ValueError("state_version must be non-negative")
        for field in ("train1_scheduled_arrival", "train2_scheduled_departure",
                      "last_evaluated_at", "created_at", "updated_at"):
            value = getattr(self, field)
            if value is not None:
                object.__setattr__(self, field, ensure_utc(value, field))


@dataclasses.dataclass(frozen=True)
class QuotaReservation:
    reservation_id: str
    provider_namespace: str
    usage_period: str
    train_run_id: str
    scheduled_slot_utc: dt.datetime
    attempt_no: int
    reserved_at: dt.datetime
    request_state: ReservationState = ReservationState.RESERVED
    lease_expires_at: dt.datetime | None = None
    provider_request_id: str = ""

    def __post_init__(self) -> None:
        if not self.reservation_id or not self.provider_namespace or not self.usage_period:
            raise ValueError("reservation identity must be non-empty")
        if self.attempt_no < 1:
            raise ValueError("attempt_no must be positive")
        object.__setattr__(
            self, "scheduled_slot_utc",
            ensure_utc(self.scheduled_slot_utc, "scheduled_slot_utc"),
        )
        object.__setattr__(self, "reserved_at", ensure_utc(self.reserved_at, "reserved_at"))
        if self.lease_expires_at is not None:
            object.__setattr__(
                self, "lease_expires_at",
                ensure_utc(self.lease_expires_at, "lease_expires_at"),
            )


@dataclasses.dataclass
class ProviderUsage:
    provider_namespace: str
    usage_period: str
    configured_hard_cap: int
    soft_cap: int
    per_minute_cap: int
    reserved_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0
    updated_at: dt.datetime = dataclasses.field(default_factory=utcnow)

    def __post_init__(self) -> None:
        if not self.provider_namespace or not self.usage_period:
            raise ValueError("quota configuration requires namespace and usage period")
        for field in ("configured_hard_cap", "soft_cap", "per_minute_cap"):
            if getattr(self, field) < 1:
                raise ValueError(f"{field} must be positive")
        for field in ("reserved_calls", "successful_calls", "failed_calls"):
            if getattr(self, field) < 0:
                raise ValueError(f"{field} must be non-negative")
