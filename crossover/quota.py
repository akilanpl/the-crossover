"""Atomic quota manager (ADR-004 physical logic).

Reservation identity: SHA256(provider_namespace | usage_period |
train_run_id | scheduled_slot_utc | attempt_no).

Atomicity rule: cap-check, duplicate-check, insert and every counter
update happen inside ONE storage-level atomic operation —
`reserve_atomically`. The manager never sequences reads and writes itself,
so independent managers sharing a store cannot overspend.

Minute model (reconciled): the provider documents a per-clock-minute limit
(Phase 1 research §3); frozen ADR-004 additionally requires conservative
rolling 60-second tracking. Every reservation therefore carries BOTH:
- `reserved_at` (UTC instant) for the rolling-60s enforcement, and
- `minute_bucket` "YYYY-MM-DDTHH:MMZ" (UTC clock minute) with a
  transactionally incremented bucket counter (the provider boundary).
Bucket counts never exceed rolling counts over the same minute (the bucket
is contained in any 60 s window covering it), so enforcing both is coherent
and the rolling check is the strictly conservative one.

Phase 2 quota state is separate from the Phase 1 manual probe ledger, which
this module never reads or writes. Until the owner supplies the billing
usage-period identity and authorizes a budget, live access stays disabled.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import enum
import hashlib
import threading

from crossover.domain import (
    Clock,
    ProviderUsage,
    QuotaReservation,
    ensure_utc,
    utcnow,
)
from crossover.enums import ReservationState

LEASE_SECONDS = 120
MINUTE_WINDOW_SECONDS = 60


class QuotaError(Exception):
    pass


class QuotaMisconfigured(QuotaError):
    pass


class QuotaExhausted(QuotaError):
    pass


class QuotaBlocked(QuotaError):
    pass


class ReserveOutcome(str, enum.Enum):
    CREATED = "CREATED"
    DUPLICATE = "DUPLICATE"
    HARD_CAP_EXCEEDED = "HARD_CAP_EXCEEDED"
    PER_MINUTE_EXCEEDED = "PER_MINUTE_EXCEEDED"


class CompleteOutcome(str, enum.Enum):
    COMPLETED = "COMPLETED"
    ALREADY_FINAL = "ALREADY_FINAL"
    CONFLICT = "CONFLICT"
    UNKNOWN = "UNKNOWN"


def reservation_identity(provider_namespace: str, usage_period: str,
                         train_run_id: str, scheduled_slot_utc: dt.datetime,
                         attempt_no: int) -> str:
    material = "|".join([
        provider_namespace,
        usage_period,
        train_run_id,
        ensure_utc(scheduled_slot_utc, "scheduled_slot_utc").isoformat(),
        str(attempt_no),
    ])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def minute_bucket_id(instant: dt.datetime) -> str:
    """UTC clock-minute bucket: the provider's documented rate boundary."""
    floored = ensure_utc(instant, "instant").replace(second=0, microsecond=0)
    return floored.strftime("%Y-%m-%dT%H:%MZ")


@dataclasses.dataclass(frozen=True)
class ReserveRequest:
    provider_namespace: str
    usage_period: str
    train_run_id: str
    scheduled_slot_utc: dt.datetime
    attempt_no: int
    reserved_at: dt.datetime
    hard_cap: int
    per_minute_cap: int


@dataclasses.dataclass(frozen=True)
class ReserveResult:
    outcome: ReserveOutcome
    reservation: QuotaReservation | None = None


class QuotaStore:
    """Storage port. Only the *_atomically methods may mutate quota."""

    def reserve_atomically(self, request: ReserveRequest) -> ReserveResult:
        """One atomic unit: duplicate/hard-cap/minute checks, insert,
        reserved-call increment and minute-bucket increment. Either all
        changes apply or none do."""
        raise NotImplementedError

    def begin_atomically(self, reservation_id: str,
                         lease_expires_at: dt.datetime,
                         ) -> QuotaReservation | None:
        """Conditional RESERVED -> IN_FLIGHT (+ lease). None when not held."""
        raise NotImplementedError

    def complete_atomically(self, reservation_id: str,
                            succeeded: bool) -> tuple:
        """Conditional IN_FLIGHT -> SUCCEEDED/FAILED plus exactly one tally
        increment, atomically. Returns (CompleteOutcome, reservation|None)."""
        raise NotImplementedError

    def fail_lease_atomically(self, reservation_id: str,
                              now_utc: dt.datetime,
                              ) -> QuotaReservation | None:
        """Conditional IN_FLIGHT+expired -> FAILED plus one failure tally,
        atomically. None when the lease was not claimable."""
        raise NotImplementedError

    def get_reservation(self, reservation_id: str) -> QuotaReservation | None:
        raise NotImplementedError

    def get_usage(self, provider_namespace: str,
                  usage_period: str) -> ProviderUsage | None:
        raise NotImplementedError

    def list_expired_in_flight(self, provider_namespace: str, usage_period: str,
                               now_utc: dt.datetime) -> list:
        raise NotImplementedError


@dataclasses.dataclass
class _UsageCounters:
    hard_cap: int
    per_minute_cap: int
    reserved_calls: int = 0
    successful_calls: int = 0
    failed_calls: int = 0


class InMemoryQuotaStore(QuotaStore):
    """Thread-safe local store. ONE lock guards the whole check-act unit,
    so any number of manager instances sharing this store stay atomic."""

    def __init__(self):
        self._lock = threading.RLock()
        self._reservations: dict[str, QuotaReservation] = {}
        self._usage: dict[tuple, _UsageCounters] = {}
        self._buckets: dict[tuple, int] = {}

    def _window_count(self, provider_namespace: str, usage_period: str,
                      since_utc: dt.datetime) -> int:
        return sum(
            1 for reservation in self._reservations.values()
            if (reservation.provider_namespace == provider_namespace
                and reservation.usage_period == usage_period
                and reservation.reserved_at >= since_utc))

    def reserve_atomically(self, request: ReserveRequest) -> ReserveResult:
        slot = ensure_utc(request.scheduled_slot_utc, "scheduled_slot_utc")
        now = ensure_utc(request.reserved_at, "reserved_at")
        identity = reservation_identity(
            request.provider_namespace, request.usage_period,
            request.train_run_id, slot, request.attempt_no)
        bucket = minute_bucket_id(now)
        with self._lock:
            existing = self._reservations.get(identity)
            if existing is not None:
                return ReserveResult(ReserveOutcome.DUPLICATE, existing)
            counters = self._usage.setdefault(
                (request.provider_namespace, request.usage_period),
                _UsageCounters(request.hard_cap, request.per_minute_cap))
            if counters.reserved_calls >= request.hard_cap:
                return ReserveResult(ReserveOutcome.HARD_CAP_EXCEEDED)
            window_start = now - dt.timedelta(seconds=MINUTE_WINDOW_SECONDS)
            if self._window_count(request.provider_namespace,
                                  request.usage_period, window_start) \
                    >= request.per_minute_cap:
                return ReserveResult(ReserveOutcome.PER_MINUTE_EXCEEDED)
            bucket_key = (request.provider_namespace, request.usage_period, bucket)
            if self._buckets.get(bucket_key, 0) >= request.per_minute_cap:
                return ReserveResult(ReserveOutcome.PER_MINUTE_EXCEEDED)
            reservation = QuotaReservation(
                reservation_id=identity,
                provider_namespace=request.provider_namespace,
                usage_period=request.usage_period,
                train_run_id=request.train_run_id,
                scheduled_slot_utc=slot,
                attempt_no=request.attempt_no,
                reserved_at=now,
                request_state=ReservationState.RESERVED,
                lease_expires_at=now + dt.timedelta(seconds=LEASE_SECONDS),
            )
            self._reservations[identity] = reservation
            counters.reserved_calls += 1
            self._buckets[bucket_key] = self._buckets.get(bucket_key, 0) + 1
            return ReserveResult(ReserveOutcome.CREATED, reservation)

    def begin_atomically(self, reservation_id, lease_expires_at):
        with self._lock:
            current = self._reservations.get(reservation_id)
            if current is None or current.request_state != ReservationState.RESERVED:
                return None
            updated = dataclasses.replace(
                current, request_state=ReservationState.IN_FLIGHT,
                lease_expires_at=ensure_utc(lease_expires_at, "lease_expires_at"))
            self._reservations[reservation_id] = updated
            return updated

    def complete_atomically(self, reservation_id, succeeded):
        target = (ReservationState.SUCCEEDED if succeeded
                  else ReservationState.FAILED)
        with self._lock:
            current = self._reservations.get(reservation_id)
            if current is None:
                return CompleteOutcome.UNKNOWN, None
            if current.request_state == target:
                return CompleteOutcome.ALREADY_FINAL, current
            if current.request_state != ReservationState.IN_FLIGHT:
                return CompleteOutcome.CONFLICT, current
            updated = dataclasses.replace(current, request_state=target)
            self._reservations[reservation_id] = updated
            counters = self._usage.get((updated.provider_namespace,
                                        updated.usage_period))
            if counters is not None:
                if succeeded:
                    counters.successful_calls += 1
                else:
                    counters.failed_calls += 1
            return CompleteOutcome.COMPLETED, updated

    def fail_lease_atomically(self, reservation_id, now_utc):
        instant = ensure_utc(now_utc, "now_utc")
        with self._lock:
            current = self._reservations.get(reservation_id)
            if current is None or current.request_state != ReservationState.IN_FLIGHT:
                return None
            if current.lease_expires_at is None or current.lease_expires_at > instant:
                return None
            updated = dataclasses.replace(current, request_state=ReservationState.FAILED)
            self._reservations[reservation_id] = updated
            counters = self._usage.get((updated.provider_namespace,
                                        updated.usage_period))
            if counters is not None:
                counters.failed_calls += 1
            return updated

    def get_reservation(self, reservation_id):
        with self._lock:
            return self._reservations.get(reservation_id)

    def get_usage(self, provider_namespace, usage_period):
        with self._lock:
            counters = self._usage.get((provider_namespace, usage_period))
            if counters is None:
                return None
            return ProviderUsage(
                provider_namespace=provider_namespace, usage_period=usage_period,
                configured_hard_cap=counters.hard_cap, soft_cap=counters.hard_cap,
                per_minute_cap=counters.per_minute_cap,
                reserved_calls=counters.reserved_calls,
                successful_calls=counters.successful_calls,
                failed_calls=counters.failed_calls)

    def list_expired_in_flight(self, provider_namespace, usage_period, now_utc):
        instant = ensure_utc(now_utc, "now_utc")
        with self._lock:
            return [
                reservation
                for reservation in self._reservations.values()
                if (reservation.request_state == ReservationState.IN_FLIGHT
                    and reservation.lease_expires_at is not None
                    and reservation.lease_expires_at <= instant
                    and reservation.provider_namespace == provider_namespace
                    and reservation.usage_period == usage_period)]


class DynamoConditionalFailed(Exception):
    """Contract stand-in for ConditionalCheckFailedException on single-item
    conditional writes (update_item with a ConditionExpression)."""


class DynamoTransactionCanceled(Exception):
    """Contract stand-in for TransactionCanceledException.

    Carries per-item `reasons` (each `{"Code": ...}`); only
    `"ConditionalCheckFailed"` is interpreted, anything else is fatal.
    """

    def __init__(self, reasons):
        super().__init__("transaction canceled")
        self.reasons = list(reasons)


class DynamoQuotaStore(QuotaStore):
    """Transactional DynamoDB contract over an injected table client.

    Item schema (every attribute the transaction relies on is written by
    the write path — no query depends on an unpopulated key):
    - RESERVATION `pk=RES#<id>`: provider_period, bucket_minute,
      reserved_at, state, lease_expires_at, train_run_id,
      scheduled_slot_utc, attempt_no.
    - USAGE `pk=USAGE#<ns>#<period>`: provider_period, reserved_calls,
      successful_calls, failed_calls, hard_cap.
    - BUCKET `pk=BUCKET#<ns>#<period>#<bucket>`: provider_period,
      bucket_minute, count, cap.
    No AWS SDK import lives in the domain; never connect a real client in
    tests. Rolling-60s counting is enforced on the local path; the Dynamo
    path enforces the provider's clock-minute bucket boundary (documented
    in docs/phase-2/quota-lifecycle.md).
    """

    def __init__(self, table, table_name: str):
        self._table = table
        self._table_name = table_name

    @staticmethod
    def _reservation_item(reservation: QuotaReservation,
                          bucket: str) -> dict:
        return {
            "pk": f"RES#{reservation.reservation_id}",
            "provider_period": (
                f"{reservation.provider_namespace}#{reservation.usage_period}"),
            "bucket_minute": bucket,
            "reservation_id": reservation.reservation_id,
            "provider_namespace": reservation.provider_namespace,
            "usage_period": reservation.usage_period,
            "train_run_id": reservation.train_run_id,
            "scheduled_slot_utc": reservation.scheduled_slot_utc.isoformat(),
            "attempt_no": reservation.attempt_no,
            "reserved_at": reservation.reserved_at.isoformat(),
            "state": reservation.request_state.value,
            "lease_expires_at": (
                reservation.lease_expires_at.isoformat()
                if reservation.lease_expires_at else ""),
        }

    def _reservation_from(self, item: dict) -> QuotaReservation:
        lease = item.get("lease_expires_at", "")
        return QuotaReservation(
            reservation_id=item["reservation_id"],
            provider_namespace=item["provider_namespace"],
            usage_period=item["usage_period"],
            train_run_id=item["train_run_id"],
            scheduled_slot_utc=dt.datetime.fromisoformat(
                item["scheduled_slot_utc"]),
            attempt_no=int(item["attempt_no"]),
            reserved_at=dt.datetime.fromisoformat(item["reserved_at"]),
            request_state=ReservationState(item["state"]),
            lease_expires_at=(dt.datetime.fromisoformat(lease) if lease else None),
        )

    def reserve_atomically(self, request: ReserveRequest) -> ReserveResult:
        slot = ensure_utc(request.scheduled_slot_utc, "scheduled_slot_utc")
        now = ensure_utc(request.reserved_at, "reserved_at")
        identity = reservation_identity(
            request.provider_namespace, request.usage_period,
            request.train_run_id, slot, request.attempt_no)
        bucket = minute_bucket_id(now)
        period = f"{request.provider_namespace}#{request.usage_period}"
        reservation = QuotaReservation(
            reservation_id=identity, provider_namespace=request.provider_namespace,
            usage_period=request.usage_period, train_run_id=request.train_run_id,
            scheduled_slot_utc=slot, attempt_no=request.attempt_no,
            reserved_at=now, request_state=ReservationState.RESERVED,
            lease_expires_at=now + dt.timedelta(seconds=LEASE_SECONDS))
        try:
            self._table.transact_write_items(TransactItems=[
                {"Put": {
                    "TableName": self._table_name,
                    "Item": self._reservation_item(reservation, bucket),
                    "ConditionExpression": "attribute_not_exists(pk)",
                }},
                {"Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"USAGE#{period}"},
                    "UpdateExpression": (
                        "SET reserved_calls = if_not_exists(reserved_calls, :zero) + :one, "
                        "hard_cap = if_not_exists(hard_cap, :cap), "
                        "per_minute_cap = if_not_exists(per_minute_cap, :pcap)"),
                    "ConditionExpression": (
                        "attribute_not_exists(pk) OR reserved_calls < :cap"),
                    "ExpressionAttributeValues": {
                        ":zero": 0, ":one": 1, ":cap": request.hard_cap,
                        ":pcap": request.per_minute_cap},
                }},
                {"Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"BUCKET#{period}#{bucket}"},
                    "UpdateExpression": (
                        "SET #c = if_not_exists(#c, :zero) + :one, "
                        "cap = if_not_exists(cap, :cap), "
                        "bucket_minute = if_not_exists(bucket_minute, :bucket), "
                        "provider_period = if_not_exists(provider_period, :pp)"),
                    "ConditionExpression": (
                        "attribute_not_exists(pk) OR #c < :cap"),
                    "ExpressionAttributeNames": {"#c": "count"},
                    "ExpressionAttributeValues": {
                        ":zero": 0, ":one": 1, ":cap": request.per_minute_cap,
                        ":bucket": bucket, ":pp": period},
                }},
            ])
        except DynamoTransactionCanceled as canceled:
            return self._map_reserve_cancel(canceled, identity)
        return ReserveResult(ReserveOutcome.CREATED, reservation)

    def _map_reserve_cancel(self, canceled: DynamoTransactionCanceled,
                            identity: str) -> ReserveResult:
        reasons = list(canceled.reasons) + [{}, {}, {}]
        if reasons[0].get("Code") == "ConditionalCheckFailed":
            existing = self.get_reservation(identity)
            if existing is not None:
                return ReserveResult(ReserveOutcome.DUPLICATE, existing)
            raise QuotaError("reservation identity contested concurrently")
        if reasons[1].get("Code") == "ConditionalCheckFailed":
            return ReserveResult(ReserveOutcome.HARD_CAP_EXCEEDED)
        if reasons[2].get("Code") == "ConditionalCheckFailed":
            return ReserveResult(ReserveOutcome.PER_MINUTE_EXCEEDED)
        raise QuotaError("reservation transaction canceled unexpectedly")

    def begin_atomically(self, reservation_id, lease_expires_at):
        try:
            self._table.update_item(
                TableName=self._table_name,
                Key={"pk": f"RES#{reservation_id}"},
                UpdateExpression="SET #s = :new, lease_expires_at = :lease",
                ConditionExpression="#s = :expected",
                ExpressionAttributeNames={"#s": "state"},
                ExpressionAttributeValues={
                    ":new": ReservationState.IN_FLIGHT.value,
                    ":expected": ReservationState.RESERVED.value,
                    ":lease": ensure_utc(lease_expires_at,
                                         "lease_expires_at").isoformat()},
            )
        except DynamoConditionalFailed:
            return None
        return self.get_reservation(reservation_id)

    def complete_atomically(self, reservation_id, succeeded):
        target = (ReservationState.SUCCEEDED if succeeded
                  else ReservationState.FAILED)
        counter = "successful_calls" if succeeded else "failed_calls"
        try:
            self._table.transact_write_items(TransactItems=[
                {"Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"RES#{reservation_id}"},
                    "UpdateExpression": "SET #s = :new",
                    "ConditionExpression": "#s = :expected",
                    "ExpressionAttributeNames": {"#s": "state"},
                    "ExpressionAttributeValues": {
                        ":new": target.value,
                        ":expected": ReservationState.IN_FLIGHT.value},
                }},
                {"Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": self._usage_pk_for(reservation_id)},
                    "UpdateExpression": (
                        f"SET {counter} = if_not_exists({counter}, :zero) + :one"),
                    "ConditionExpression": "attribute_exists(pk)",
                    "ExpressionAttributeValues": {":zero": 0, ":one": 1},
                }},
            ])
        except DynamoTransactionCanceled:
            current = self.get_reservation(reservation_id)
            if current is None:
                return CompleteOutcome.UNKNOWN, None
            if current.request_state == target:
                return CompleteOutcome.ALREADY_FINAL, current
            return CompleteOutcome.CONFLICT, current
        return CompleteOutcome.COMPLETED, self.get_reservation(reservation_id)

    def _usage_pk_for(self, reservation_id: str) -> str:
        current = self.get_reservation(reservation_id)
        if current is None:
            return "USAGE#missing"
        return f"USAGE#{current.provider_namespace}#{current.usage_period}"

    def fail_lease_atomically(self, reservation_id, now_utc):
        instant = ensure_utc(now_utc, "now_utc")
        try:
            self._table.transact_write_items(TransactItems=[
                {"Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": f"RES#{reservation_id}"},
                    "UpdateExpression": "SET #s = :new",
                    "ConditionExpression": (
                        "#s = :expected AND lease_expires_at <= :now"),
                    "ExpressionAttributeNames": {"#s": "state"},
                    "ExpressionAttributeValues": {
                        ":new": ReservationState.FAILED.value,
                        ":expected": ReservationState.IN_FLIGHT.value,
                        ":now": instant.isoformat()},
                }},
                {"Update": {
                    "TableName": self._table_name,
                    "Key": {"pk": self._usage_pk_for(reservation_id)},
                    "UpdateExpression": (
                        "SET failed_calls = if_not_exists(failed_calls, :zero) + :one"),
                    "ConditionExpression": "attribute_exists(pk)",
                    "ExpressionAttributeValues": {":zero": 0, ":one": 1},
                }},
            ])
        except DynamoTransactionCanceled:
            return None
        return self.get_reservation(reservation_id)

    def get_reservation(self, reservation_id):
        response = self._table.get_item(
            TableName=self._table_name, Key={"pk": f"RES#{reservation_id}"})
        item = response.get("Item")
        return self._reservation_from(item) if item else None

    def get_usage(self, provider_namespace, usage_period):
        response = self._table.get_item(
            TableName=self._table_name,
            Key={"pk": f"USAGE#{provider_namespace}#{usage_period}"})
        item = response.get("Item")
        if not item:
            return None
        return ProviderUsage(
            provider_namespace=provider_namespace, usage_period=usage_period,
            configured_hard_cap=int(item.get("hard_cap", 0)),
            soft_cap=int(item.get("hard_cap", 0)),
            per_minute_cap=int(item.get("per_minute_cap", 0)),
            reserved_calls=int(item.get("reserved_calls", 0)),
            successful_calls=int(item.get("successful_calls", 0)),
            failed_calls=int(item.get("failed_calls", 0)))

    def list_expired_in_flight(self, provider_namespace, usage_period, now_utc):
        raise QuotaError("expiry discovery needs a Phase 6 lease index")


class QuotaManager:
    """Thin guard over the store's atomic operations.

    The manager validates configuration, builds reservation calls and maps outcomes;
    it performs no check-then-act sequencing of its own, so any number of
    manager instances sharing one store stay within caps.
    """

    def __init__(self, store: QuotaStore, *, provider_namespace: str,
                 usage_period: str, hard_cap: int, per_minute_cap: int,
                 soft_cap: int | None = None, live_enabled: bool = False,
                 clock: Clock | None = None):
        if not provider_namespace or not usage_period:
            raise QuotaMisconfigured("provider namespace and usage period are required")
        if hard_cap < 1 or per_minute_cap < 1:
            raise QuotaMisconfigured("caps must be positive")
        self._store = store
        self._provider = provider_namespace
        self._period = usage_period
        self._hard_cap = hard_cap
        self._per_minute_cap = per_minute_cap
        self._soft_cap = soft_cap if soft_cap is not None else max(1, int(hard_cap * 0.8))
        self._live_enabled = live_enabled
        self._clock = clock

    @property
    def enabled(self) -> bool:
        """Live provider access switch; False until the owner authorizes."""
        return self._live_enabled

    def _now(self) -> dt.datetime:
        return self._clock.now() if self._clock is not None else utcnow()

    def _request(self, train_run_id: str, scheduled_slot_utc: dt.datetime,
                 attempt_no: int) -> ReserveRequest:
        if not train_run_id:
            raise QuotaMisconfigured("train_run_id is required")
        if attempt_no < 1:
            raise QuotaMisconfigured("attempt_no must be positive")
        return ReserveRequest(
            provider_namespace=self._provider, usage_period=self._period,
            train_run_id=train_run_id,
            scheduled_slot_utc=ensure_utc(scheduled_slot_utc, "scheduled_slot_utc"),
            attempt_no=attempt_no, reserved_at=self._now(),
            hard_cap=self._hard_cap, per_minute_cap=self._per_minute_cap)

    def reserve(self, train_run_id: str, scheduled_slot_utc: dt.datetime,
                attempt_no: int) -> QuotaReservation:
        """Reserve one attempt atomically; duplicates return the original."""
        result = self._store.reserve_atomically(
            self._request(train_run_id, scheduled_slot_utc, attempt_no))
        if result.outcome == ReserveOutcome.CREATED:
            return result.reservation
        if result.outcome == ReserveOutcome.DUPLICATE:
            return result.reservation
        if result.outcome == ReserveOutcome.HARD_CAP_EXCEEDED:
            raise QuotaExhausted("hard cap reached")
        raise QuotaBlocked("per-minute cap reached")

    def begin_request(self, reservation_id: str) -> QuotaReservation:
        """Move RESERVED to IN_FLIGHT under a fresh lease, conditionally."""
        updated = self._store.begin_atomically(
            reservation_id, self._now() + dt.timedelta(seconds=LEASE_SECONDS))
        if updated is None:
            raise QuotaError(f"reservation {reservation_id} changed concurrently")
        return updated

    def complete(self, reservation_id: str, succeeded: bool) -> QuotaReservation:
        """Close IN_FLIGHT atomically with its tally; repeats are no-ops."""
        outcome, reservation = self._store.complete_atomically(
            reservation_id, succeeded)
        if outcome == CompleteOutcome.COMPLETED:
            return reservation
        if outcome == CompleteOutcome.ALREADY_FINAL:
            return reservation
        if outcome == CompleteOutcome.UNKNOWN:
            raise QuotaError(f"unknown reservation {reservation_id}")
        raise QuotaError(f"reservation {reservation_id} changed concurrently")

    def recover_expired(self, now: dt.datetime | None = None) -> list[int]:
        """Fail expired IN_FLIGHT leases; return fresh attempt numbers.

        Recovery never reuses an old identity: callers reserve a new
        attempt number for any retry. Stores without lease discovery fail
        closed here instead.
        """
        instant = ensure_utc(now, "now") if now is not None else self._now()
        try:
            expired = self._store.list_expired_in_flight(
                self._provider, self._period, instant)
        except NotImplementedError:
            raise QuotaError("expiry scan needs a local store in Phase 2")
        fresh_attempts: list[int] = []
        for reservation in expired:
            claimed = self._store.fail_lease_atomically(
                reservation.reservation_id, instant)
            if claimed is not None:
                fresh_attempts.append(reservation.attempt_no + 1)
        return fresh_attempts
