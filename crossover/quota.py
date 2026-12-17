"""Atomic quota manager (ADR-004 physical logic).

Identity: SHA256(provider_namespace | usage_period | train_run_id |
scheduled_slot_utc | attempt_no). Reservations are created before any
outbound request could occur, are unique per attempt, enforce hard and
per-minute caps, and recover from ambiguous in-flight leases with a NEW
attempt number — never by reusing the old identity.

Phase 2 quota state is separate from the Phase 1 manual probe ledger, which
this module never reads or writes. Until the owner supplies the billing
usage-period identity and authorizes a budget, live access stays disabled
(see QuotaManager.enabled).
"""
from __future__ import annotations

import datetime as dt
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


class QuotaStore:
    """Storage port for usage counters and reservations."""

    def load_usage(self, provider_namespace: str, usage_period: str,
                   ) -> ProviderUsage | None:
        raise NotImplementedError

    def save_usage(self, usage: ProviderUsage) -> None:
        raise NotImplementedError

    def insert_reservation(self, reservation: QuotaReservation) -> bool:
        """Insert only when absent; True when this call created it."""
        raise NotImplementedError

    def get_reservation(self, reservation_id: str) -> QuotaReservation | None:
        raise NotImplementedError

    def update_reservation(self, reservation: QuotaReservation,
                           expect_state: ReservationState) -> bool:
        """Conditional write: only when current state matches."""
        raise NotImplementedError

    def reservations_in_window(self, provider_namespace: str, usage_period: str,
                               since_utc: dt.datetime) -> int:
        raise NotImplementedError

    def list_expired_in_flight(self, provider_namespace: str, usage_period: str,
                               now_utc: dt.datetime) -> list:
        """IN_FLIGHT reservations whose lease expired at now_utc."""
        raise NotImplementedError


class InMemoryQuotaStore(QuotaStore):
    """Thread-safe local store for tests and offline runs."""

    def __init__(self):
        self._lock = threading.RLock()
        self._usage: dict[tuple, ProviderUsage] = {}
        self._reservations: dict[str, QuotaReservation] = {}

    def load_usage(self, provider_namespace, usage_period):
        with self._lock:
            return self._usage.get((provider_namespace, usage_period))

    def save_usage(self, usage):
        with self._lock:
            self._usage[(usage.provider_namespace, usage.usage_period)] = usage

    def insert_reservation(self, reservation):
        with self._lock:
            if reservation.reservation_id in self._reservations:
                return False
            self._reservations[reservation.reservation_id] = reservation
            return True

    def get_reservation(self, reservation_id):
        with self._lock:
            return self._reservations.get(reservation_id)

    def update_reservation(self, reservation, expect_state):
        with self._lock:
            current = self._reservations.get(reservation.reservation_id)
            if current is None or current.request_state != expect_state:
                return False
            self._reservations[reservation.reservation_id] = reservation
            return True

    def reservations_in_window(self, provider_namespace, usage_period, since_utc):
        with self._lock:
            count = 0
            for reservation in self._reservations.values():
                if (reservation.provider_namespace == provider_namespace
                        and reservation.usage_period == usage_period
                        and reservation.reserved_at >= since_utc):
                    count += 1
            return count

    def list_expired_in_flight(self, provider_namespace, usage_period, now_utc):
        with self._lock:
            return [
                reservation
                for reservation in self._reservations.values()
                if (reservation.request_state == ReservationState.IN_FLIGHT
                    and reservation.lease_expires_at is not None
                    and reservation.lease_expires_at <= now_utc
                    and reservation.provider_namespace == provider_namespace
                    and reservation.usage_period == usage_period)
            ]


class DynamoConditionalFailed(Exception):
    """Contract stand-in for the DynamoDB conditional-check failure."""


class DynamoQuotaStore(QuotaStore):
    """DynamoDB-oriented contract over an injected table client.

    The client is duck-typed ({get_item, put_item, update_item, query}
    with DynamoDB-shaped arguments); no AWS SDK import lives in the
    domain. Conditional expressions carry the atomicity — never connect
    a real client in tests. The window query assumes a
    provider-period-time index (Phase 6 table design).
    """

    def __init__(self, table, table_name: str):
        self._table = table
        self._table_name = table_name

    @staticmethod
    def _usage_key(provider_namespace: str, usage_period: str) -> dict:
        return {"pk": f"USAGE#{provider_namespace}#{usage_period}"}

    @staticmethod
    def _reservation_item(reservation: QuotaReservation) -> dict:
        return {
            "pk": f"RES#{reservation.reservation_id}",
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
                if reservation.lease_expires_at else ""
            ),
        }

    def load_usage(self, provider_namespace, usage_period):
        response = self._table.get_item(
            TableName=self._table_name,
            Key=self._usage_key(provider_namespace, usage_period),
        )
        item = response.get("Item")
        if not item:
            return None
        return ProviderUsage(
            provider_namespace=item["provider_namespace"],
            usage_period=item["usage_period"],
            configured_hard_cap=int(item["configured_hard_cap"]),
            soft_cap=int(item["soft_cap"]),
            per_minute_cap=int(item["per_minute_cap"]),
            reserved_calls=int(item.get("reserved_calls", 0)),
            successful_calls=int(item.get("successful_calls", 0)),
            failed_calls=int(item.get("failed_calls", 0)),
        )

    def save_usage(self, usage):
        self._table.put_item(
            TableName=self._table_name,
            Item={
                "pk": f"USAGE#{usage.provider_namespace}#{usage.usage_period}",
                "provider_namespace": usage.provider_namespace,
                "usage_period": usage.usage_period,
                "configured_hard_cap": usage.configured_hard_cap,
                "soft_cap": usage.soft_cap,
                "per_minute_cap": usage.per_minute_cap,
                "reserved_calls": usage.reserved_calls,
                "successful_calls": usage.successful_calls,
                "failed_calls": usage.failed_calls,
            },
        )

    def insert_reservation(self, reservation):
        try:
            self._table.put_item(
                TableName=self._table_name,
                Item=self._reservation_item(reservation),
                ConditionExpression="attribute_not_exists(pk)",
            )
            return True
        except DynamoConditionalFailed:
            return False

    def get_reservation(self, reservation_id):
        response = self._table.get_item(
            TableName=self._table_name,
            Key={"pk": f"RES#{reservation_id}"},
        )
        item = response.get("Item")
        if not item:
            return None
        return QuotaReservation(
            reservation_id=item["reservation_id"],
            provider_namespace=item["provider_namespace"],
            usage_period=item["usage_period"],
            train_run_id=item["train_run_id"],
            scheduled_slot_utc=dt.datetime.fromisoformat(item["scheduled_slot_utc"]),
            attempt_no=int(item["attempt_no"]),
            reserved_at=dt.datetime.fromisoformat(item["reserved_at"]),
            request_state=ReservationState(item["state"]),
        )

    def update_reservation(self, reservation, expect_state):
        try:
            self._table.update_item(
                TableName=self._table_name,
                Key={"pk": f"RES#{reservation.reservation_id}"},
                UpdateExpression="SET #s = :new",
                ConditionExpression="#s = :expected",
                ExpressionAttributeNames={"#s": "state"},
                ExpressionAttributeValues={
                    ":new": reservation.request_state.value,
                    ":expected": expect_state.value,
                },
            )
            return True
        except DynamoConditionalFailed:
            return False

    def reservations_in_window(self, provider_namespace, usage_period, since_utc):
        response = self._table.query(
            TableName=self._table_name,
            IndexName="provider-period-time-index",
            KeyConditionExpression="provider_period = :pp AND reserved_at >= :since",
            ExpressionAttributeValues={
                ":pp": f"{provider_namespace}#{usage_period}",
                ":since": ensure_utc(since_utc, "since_utc").isoformat(),
            },
            Select="COUNT",
        )
        if "Count" in response:
            return int(response["Count"])
        return len(response.get("Items", []))


class QuotaManager:
    """Guarded reservation lifecycle over any QuotaStore."""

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
        self._lock = threading.RLock()

    @property
    def enabled(self) -> bool:
        """Live provider access switch; False until the owner authorizes."""
        return self._live_enabled

    def _now(self) -> dt.datetime:
        return self._clock.now() if self._clock is not None else utcnow()

    def _usage(self) -> ProviderUsage:
        usage = self._store.load_usage(self._provider, self._period)
        if usage is None:
            usage = ProviderUsage(
                provider_namespace=self._provider,
                usage_period=self._period,
                configured_hard_cap=self._hard_cap,
                soft_cap=self._soft_cap,
                per_minute_cap=self._per_minute_cap,
            )
            self._store.save_usage(usage)
        return usage

    def reserve(self, train_run_id: str, scheduled_slot_utc: dt.datetime,
                attempt_no: int) -> QuotaReservation:
        """Atomically reserve one attempt; duplicates return the original."""
        if not train_run_id:
            raise QuotaMisconfigured("train_run_id is required")
        if attempt_no < 1:
            raise QuotaMisconfigured("attempt_no must be positive")
        slot = ensure_utc(scheduled_slot_utc, "scheduled_slot_utc")
        now = self._now()
        identity = reservation_identity(self._provider, self._period,
                                        train_run_id, slot, attempt_no)
        with self._lock:
            existing = self._store.get_reservation(identity)
            if existing is not None:
                return existing
            usage = self._usage()
            if usage.reserved_calls >= usage.configured_hard_cap:
                raise QuotaExhausted("hard cap reached")
            window_start = now - dt.timedelta(seconds=MINUTE_WINDOW_SECONDS)
            if self._store.reservations_in_window(self._provider, self._period,
                                                  window_start) >= usage.per_minute_cap:
                raise QuotaBlocked("per-minute cap reached")
            reservation = QuotaReservation(
                reservation_id=identity,
                provider_namespace=self._provider,
                usage_period=self._period,
                train_run_id=train_run_id,
                scheduled_slot_utc=slot,
                attempt_no=attempt_no,
                reserved_at=now,
                request_state=ReservationState.RESERVED,
                lease_expires_at=now + dt.timedelta(seconds=LEASE_SECONDS),
            )
            if not self._store.insert_reservation(reservation):
                return self._store.get_reservation(identity)
            usage.reserved_calls += 1
            usage.updated_at = now
            self._store.save_usage(usage)
            return reservation

    def begin_request(self, reservation_id: str) -> QuotaReservation:
        """Move RESERVED to IN_FLIGHT under a fresh lease."""
        with self._lock:
            return self._transition(reservation_id, ReservationState.RESERVED,
                                    ReservationState.IN_FLIGHT, lease=True)

    def complete(self, reservation_id: str, succeeded: bool) -> QuotaReservation:
        """Close IN_FLIGHT as SUCCEEDED or FAILED and tally usage."""
        with self._lock:
            target = (ReservationState.SUCCEEDED if succeeded
                      else ReservationState.FAILED)
            reservation = self._transition(reservation_id,
                                           ReservationState.IN_FLIGHT, target)
            usage = self._usage()
            if succeeded:
                usage.successful_calls += 1
            else:
                usage.failed_calls += 1
            usage.updated_at = self._now()
            self._store.save_usage(usage)
            return reservation

    def _transition(self, reservation_id: str, expect: ReservationState,
                    target: ReservationState, lease: bool = False) -> QuotaReservation:
        current = self._store.get_reservation(reservation_id)
        if current is None:
            raise QuotaError(f"unknown reservation {reservation_id}")
        now = self._now()
        updated = QuotaReservation(
            reservation_id=current.reservation_id,
            provider_namespace=current.provider_namespace,
            usage_period=current.usage_period,
            train_run_id=current.train_run_id,
            scheduled_slot_utc=current.scheduled_slot_utc,
            attempt_no=current.attempt_no,
            reserved_at=current.reserved_at,
            request_state=target,
            lease_expires_at=(now + dt.timedelta(seconds=LEASE_SECONDS)
                              if lease else current.lease_expires_at),
            provider_request_id=current.provider_request_id,
        )
        if not self._store.update_reservation(updated, expect):
            raise QuotaError(f"reservation {reservation_id} changed concurrently")
        return updated

    def recover_expired(self, now: dt.datetime | None = None) -> list[int]:
        """Fail expired IN_FLIGHT leases; return fresh attempt numbers.

        Recovery never reuses the old reservation identity: callers reserve
        a new attempt number for any retry.
        """
        instant = ensure_utc(now, "now") if now is not None else self._now()
        fresh_attempts: list[int] = []
        with self._lock:
            store = self._store
            try:
                expired = store.list_expired_in_flight(self._provider, self._period,
                                                       instant)
            except NotImplementedError:
                raise QuotaError("expiry scan needs a local store in Phase 2")
            for reservation in expired:
                failed = QuotaReservation(
                    reservation_id=reservation.reservation_id,
                    provider_namespace=reservation.provider_namespace,
                    usage_period=reservation.usage_period,
                    train_run_id=reservation.train_run_id,
                    scheduled_slot_utc=reservation.scheduled_slot_utc,
                    attempt_no=reservation.attempt_no,
                    reserved_at=reservation.reserved_at,
                    request_state=ReservationState.FAILED,
                    lease_expires_at=reservation.lease_expires_at,
                    provider_request_id=reservation.provider_request_id,
                )
                if store.update_reservation(failed, ReservationState.IN_FLIGHT):
                    usage = self._usage()
                    usage.failed_calls += 1
                    usage.updated_at = instant
                    store.save_usage(usage)
                    fresh_attempts.append(reservation.attempt_no + 1)
        return fresh_attempts
