"""Response-aware quota reconciliation (Phase 3).

Extends the atomic Phase 2 quota manager with RailRadar response-header
awareness. The provider documents a monthly quota tied to the billing-period
start (never a calendar month) and per-clock-minute rate limits; a request
made with a valid active key counts regardless of HTTP status.

Rules enforced here:

- Headers parse case-insensitively and strictly (non-negative integers).
- Missing, malformed, stale or contradictory snapshots fail closed for
  unattended polling: no remaining value is ever invented.
- Every outbound attempt is still reserved atomically BEFORE sending
  through the Phase 2 store. That store is the ONLY race-safe enforcement
  for same-minute consumption (transactional clock-minute bucket plus
  rolling-60s cap); this ledger must never substitute for it.
- `remaining_min` is a timestamped provider-reported snapshot signal for
  its own clock minute, not a durable minute balance: it is read here as
  a zero-balance/blocking signal and a staleness input, and it is never
  decremented for post-snapshot local attempts. Same-minute local
  consumption is enforced by the Phase 2 atomic store, not here.
- Post-snapshot attempts are accounted locally for the monthly balance,
  so concurrent workers cannot all consume the same reported monthly
  number.
- Timeouts and valid-key error responses count as consumed attempts
  (the local reservation already counts them); only a new snapshot can
  refresh the provider's view. Never infer a new minute's external usage
  from a stale snapshot.
- Zero reported remaining blocks further calls in that window.
- A later server-reported monthly increase is recorded as a new local
  quota epoch (possible new billing cycle); no exact reset timestamp is
  claimed and no calendar-month boundary is assumed.
- If the safe state cannot be established, fail closed.
- The Phase 1 manual probe ledger is never read or written here.

Live access stays disabled by default (`live_enabled=False` on the
manager); a future explicitly authorized bootstrap request may establish
the first provider snapshot, but this phase sends none.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover.domain import Clock, ensure_utc, utcnow
from crossover.quota import QuotaBlocked, QuotaError, QuotaExhausted, QuotaMisconfigured

HEADER_LIMIT_MONTH = "x-ratelimit-limit-month"
HEADER_REMAINING_MONTH = "x-ratelimit-remaining-month"
HEADER_LIMIT_MIN = "x-ratelimit-limit-min"
HEADER_REMAINING_MIN = "x-ratelimit-remaining-min"

REQUIRED_HEADERS = (
    HEADER_LIMIT_MONTH,
    HEADER_REMAINING_MONTH,
    HEADER_LIMIT_MIN,
    HEADER_REMAINING_MIN,
)

DEFAULT_MAX_SNAPSHOT_AGE_SECONDS = 900
DEFAULT_SOFT_STOP_FRACTION = 0.8
SNAPSHOT_SCHEMA_VERSION = "PROVIDER_QUOTA_SNAPSHOT_V1"
RECONCILER_VERSION = "QUOTA_HEADER_RECONCILIATION_V1"


class QuotaHeaderInvalid(QuotaError):
    """Raised when response headers are missing, malformed or contradictory."""


@dataclasses.dataclass(frozen=True)
class ProviderQuotaSnapshot:
    """One timestamped provider-reported quota view. Immutable."""

    provider_namespace: str
    usage_period: str
    limit_month: int
    remaining_month: int
    limit_min: int
    remaining_min: int
    observed_at: dt.datetime
    endpoint: str = ""
    schema_version: str = SNAPSHOT_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not self.provider_namespace or not self.usage_period:
            raise ValueError("snapshot requires provider namespace and usage period")
        for field in ("limit_month", "remaining_month", "limit_min", "remaining_min"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"snapshot {field} must be a non-negative integer")
        if self.remaining_month > self.limit_month:
            raise ValueError("snapshot remaining_month exceeds limit_month")
        if self.remaining_min > self.limit_min:
            raise ValueError("snapshot remaining_min exceeds limit_min")
        object.__setattr__(self, "observed_at",
                            ensure_utc(self.observed_at, "observed_at"))

    def to_record(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "provider_namespace": self.provider_namespace,
            "usage_period": self.usage_period,
            "limit_month": self.limit_month,
            "remaining_month": self.remaining_month,
            "limit_min": self.limit_min,
            "remaining_min": self.remaining_min,
            "observed_at": self.observed_at.isoformat(),
            "endpoint": self.endpoint,
        }

    @staticmethod
    def from_record(record: dict) -> "ProviderQuotaSnapshot":
        try:
            return ProviderQuotaSnapshot(
                provider_namespace=record["provider_namespace"],
                usage_period=record["usage_period"],
                limit_month=record["limit_month"],
                remaining_month=record["remaining_month"],
                limit_min=record["limit_min"],
                remaining_min=record["remaining_min"],
                observed_at=dt.datetime.fromisoformat(record["observed_at"]),
                endpoint=record.get("endpoint", ""),
            )
        except (KeyError, ValueError, TypeError) as exc:
            raise QuotaHeaderInvalid(
                f"stored snapshot record invalid: {exc}") from exc


def parse_quota_headers(headers, *, provider_namespace: str,
                        usage_period: str, observed_at: dt.datetime,
                        endpoint: str = "") -> ProviderQuotaSnapshot:
    """Parse and strictly validate the four documented rate-limit headers.

    Lookup is case-insensitive. Any missing, non-integer, negative or
    contradictory value raises QuotaHeaderInvalid; nothing is defaulted.
    """
    if not provider_namespace or not usage_period:
        raise QuotaMisconfigured("provider namespace and usage period are required")
    lowered = {str(key).lower(): value for key, value in dict(headers).items()}
    values = {}
    for name in REQUIRED_HEADERS:
        if name not in lowered:
            raise QuotaHeaderInvalid(f"missing provider header: {name}")
        raw = lowered[name]
        if isinstance(raw, bool):
            raise QuotaHeaderInvalid(f"non-integer provider header: {name}")
        try:
            parsed = int(str(raw).strip())
        except (ValueError, TypeError) as exc:
            raise QuotaHeaderInvalid(
                f"non-integer provider header: {name}") from exc
        if parsed < 0:
            raise QuotaHeaderInvalid(f"negative provider header: {name}")
        values[name] = parsed
    try:
        return ProviderQuotaSnapshot(
            provider_namespace=provider_namespace,
            usage_period=usage_period,
            limit_month=values[HEADER_LIMIT_MONTH],
            remaining_month=values[HEADER_REMAINING_MONTH],
            limit_min=values[HEADER_LIMIT_MIN],
            remaining_min=values[HEADER_REMAINING_MIN],
            observed_at=observed_at,
            endpoint=endpoint,
        )
    except ValueError as exc:
        raise QuotaHeaderInvalid(f"contradictory provider headers: {exc}") from exc


@dataclasses.dataclass
class QuotaEpoch:
    """One observed provider quota cycle. A monthly increase starts a new
    epoch; the reset instant itself is never claimed."""

    epoch_no: int
    started_at_observed: dt.datetime
    first_remaining_month: int
    note: str = ""


class ProviderQuotaLedger:
    """Timestamped provider snapshots plus local post-snapshot accounting.

    The ledger never authorizes sending on its own: `check_before_poll`
    fails closed unless a fresh valid snapshot shows remaining balance.
    Atomic reservation still happens in the Phase 2 store for every
    attempt; this ledger only reconciles the provider's reported view
    with locally counted attempts made after the latest snapshot.
    """

    def __init__(self, *, provider_namespace: str, usage_period: str,
                 max_snapshot_age_seconds: int = DEFAULT_MAX_SNAPSHOT_AGE_SECONDS,
                 soft_stop_fraction: float = DEFAULT_SOFT_STOP_FRACTION,
                 clock: Clock | None = None):
        if not provider_namespace or not usage_period:
            raise QuotaMisconfigured("provider namespace and usage period are required")
        if max_snapshot_age_seconds < 1:
            raise QuotaMisconfigured("max snapshot age must be positive")
        if not 0.0 < soft_stop_fraction < 1.0:
            raise QuotaMisconfigured("soft stop fraction must be in (0, 1)")
        self._provider = provider_namespace
        self._period = usage_period
        self._max_age = max_snapshot_age_seconds
        self._soft_fraction = soft_stop_fraction
        self._clock = clock
        self._snapshots: list[ProviderQuotaSnapshot] = []
        self._epochs: list[QuotaEpoch] = []
        self._post_snapshot_attempts = 0

    def _now(self) -> dt.datetime:
        return self._clock.now() if self._clock is not None else utcnow()

    def _check_scope(self, snapshot: ProviderQuotaSnapshot) -> None:
        if (snapshot.provider_namespace != self._provider
                or snapshot.usage_period != self._period):
            raise QuotaHeaderInvalid("snapshot scope does not match this ledger")

    def record_snapshot(self, headers, *, observed_at: dt.datetime | None = None,
                        endpoint: str = "") -> ProviderQuotaSnapshot:
        """Validate and persist one provider snapshot.

        Rejects out-of-scope, stale (older than the latest stored) and
        contradictory snapshots. A monthly increase over the latest stored
        snapshot opens a new epoch; post-snapshot local accounting resets
        because the provider's counters have moved on.
        """
        instant = ensure_utc(observed_at, "observed_at") if observed_at is not None else self._now()
        snapshot = parse_quota_headers(
            headers, provider_namespace=self._provider,
            usage_period=self._period, observed_at=instant, endpoint=endpoint)
        if self._snapshots and snapshot.observed_at < self._snapshots[-1].observed_at:
            raise QuotaHeaderInvalid("stale snapshot: older than the latest stored")
        if self._snapshots and snapshot.remaining_month > self._snapshots[-1].remaining_month:
            self._epochs.append(QuotaEpoch(
                epoch_no=len(self._epochs) + 1,
                started_at_observed=snapshot.observed_at,
                first_remaining_month=snapshot.remaining_month,
                note=("provider-reported monthly remaining increased; possible "
                      "new billing cycle; reset instant not claimed"),
            ))
            self._post_snapshot_attempts = 0
        self._snapshots.append(snapshot)
        return snapshot

    def record_transport_outcome(self, status: int | str, headers,
                                 *, observed_at: dt.datetime | None = None,
                                 endpoint: str = "") -> str:
        """Account one completed attempt: timeout/error counts locally.

        A 429 or any response carrying valid headers refreshes the
        snapshot view. A timeout or header-less response only increments
        post-snapshot local accounting (the atomic reservation already
        counts the attempt). Returns what was recorded.
        """
        instant = self._now() if observed_at is None else ensure_utc(observed_at, "observed_at")
        try:
            self.record_snapshot(headers, observed_at=instant, endpoint=endpoint)
            return "snapshot_recorded"
        except QuotaHeaderInvalid:
            self._post_snapshot_attempts += 1
            return "counted_without_snapshot"

    def note_local_attempt(self) -> None:
        """Count one locally reserved attempt made after the latest snapshot."""
        self._post_snapshot_attempts += 1

    def latest(self) -> ProviderQuotaSnapshot | None:
        return self._snapshots[-1] if self._snapshots else None

    def epochs(self) -> tuple:
        return tuple(self._epochs)

    def post_snapshot_attempts(self) -> int:
        return self._post_snapshot_attempts

    def effective_remaining_month(self) -> int | None:
        latest = self.latest()
        if latest is None:
            return None
        return latest.remaining_month - self._post_snapshot_attempts

    def check_before_poll(self, now: dt.datetime | None = None,
                          priority: str = "imminent") -> ProviderQuotaSnapshot:
        """Fail-closed gate for unattended polling.

        Requires a fresh valid snapshot with remaining balance in both
        windows. `remaining_min` is read as the provider's timestamped
        signal for its own clock minute (zero blocks); same-minute
        consumption races are enforced by the Phase 2 atomic store, which
        every outbound attempt must still pass through. Background work
        additionally stops at the soft-stop fraction. Returns the snapshot
        the decision was based on.
        """
        instant = self._now() if now is None else ensure_utc(now, "now")
        latest = self.latest()
        if latest is None:
            raise QuotaMisconfigured("no provider quota snapshot: polling not allowed")
        age = (instant - latest.observed_at).total_seconds()
        if age < 0:
            raise QuotaHeaderInvalid("snapshot observed in the future")
        if age > self._max_age:
            raise QuotaHeaderInvalid("provider snapshot stale: refresh required")
        effective = self.effective_remaining_month()
        assert effective is not None
        if latest.remaining_min <= 0 or effective <= 0:
            raise QuotaExhausted("provider reports no remaining quota in window")
        if priority == "background":
            used_fraction = 1.0 - (effective / latest.limit_month) if latest.limit_month else 1.0
            if used_fraction >= self._soft_fraction:
                raise QuotaBlocked("soft stop: background polling paused")
        elif priority != "imminent":
            raise QuotaMisconfigured(f"unknown poll priority: {priority}")
        return latest

    def restore(self, records: list[dict], post_snapshot_attempts: int = 0) -> None:
        """Rebuild from persisted snapshot records after a restart.

        Post-snapshot local attempts are unknown after a crash unless the
        caller tracked them; pass an explicit count or fail closed by
        recording a fresh snapshot before polling.
        """
        if post_snapshot_attempts < 0:
            raise QuotaMisconfigured("post-snapshot attempt count cannot be negative")
        snapshots = [ProviderQuotaSnapshot.from_record(r) for r in records]
        for snapshot in snapshots:
            self._check_scope(snapshot)
        ordered = sorted(snapshots, key=lambda s: s.observed_at)
        self._snapshots = ordered
        self._epochs = []
        for index in range(1, len(ordered)):
            if ordered[index].remaining_month > ordered[index - 1].remaining_month:
                self._epochs.append(QuotaEpoch(
                    epoch_no=len(self._epochs) + 1,
                    started_at_observed=ordered[index].observed_at,
                    first_remaining_month=ordered[index].remaining_month,
                    note="restored epoch boundary from persisted snapshots",
                ))
        self._post_snapshot_attempts = post_snapshot_attempts

    def export_records(self) -> list[dict]:
        return [s.to_record() for s in self._snapshots]
