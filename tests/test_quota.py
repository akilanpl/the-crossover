"""Quota manager tests: atomicity, caps, races, recovery (offline)."""
import datetime as dt
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import quota as Q
from crossover.enums import ReservationState


def manager(clock=None, hard_cap=10, per_minute_cap=30, **kw):
    store = Q.InMemoryQuotaStore()
    return Q.QuotaManager(store, provider_namespace="RAILRADAR",
                          usage_period="2026-12", hard_cap=hard_cap,
                          per_minute_cap=per_minute_cap,
                          clock=clock or D.FixedClock(support.utc(5)), **kw), store


class IdentityTests(unittest.TestCase):
    def test_identity_deterministic(self):
        slot = support.utc(5, 30)
        first = Q.reservation_identity("R", "P", "run", slot, 1)
        self.assertEqual(first, Q.reservation_identity("R", "P", "run", slot, 1))
        self.assertEqual(len(first), 64)

    def test_attempt_distinguishes_identity(self):
        slot = support.utc(5, 30)
        self.assertNotEqual(Q.reservation_identity("R", "P", "run", slot, 1),
                            Q.reservation_identity("R", "P", "run", slot, 2))


class ReservationTests(unittest.TestCase):
    def test_reserve_before_request(self):
        mgr, _ = manager()
        reservation = mgr.reserve("run-1", support.utc(5, 30), 1)
        self.assertEqual(reservation.request_state, ReservationState.RESERVED)
        self.assertTrue(reservation.reservation_id)

    def test_duplicate_reservation_noop(self):
        mgr, store = manager()
        first = mgr.reserve("run-1", support.utc(5, 30), 1)
        second = mgr.reserve("run-1", support.utc(5, 30), 1)
        self.assertEqual(first.reservation_id, second.reservation_id)
        self.assertEqual(store.load_usage("RAILRADAR", "2026-12").reserved_calls, 1)

    def test_hard_cap_enforced(self):
        mgr, _ = manager(hard_cap=2)
        mgr.reserve("run-1", support.utc(5, 30), 1)
        mgr.reserve("run-2", support.utc(5, 30), 1)
        with self.assertRaises(Q.QuotaExhausted):
            mgr.reserve("run-3", support.utc(5, 30), 1)

    def test_per_minute_cap_enforced(self):
        clock = D.FixedClock(support.utc(5, 0))
        mgr, _ = manager(clock=clock, hard_cap=100, per_minute_cap=2)
        mgr.reserve("run-1", support.utc(5, 0), 1)
        mgr.reserve("run-2", support.utc(5, 0), 1)
        with self.assertRaises(Q.QuotaBlocked):
            mgr.reserve("run-3", support.utc(5, 0), 1)
        clock.advance(dt.timedelta(seconds=61))
        mgr.reserve("run-3", support.utc(5, 1), 1)

    def test_missing_config_fails_closed(self):
        with self.assertRaises(Q.QuotaMisconfigured):
            Q.QuotaManager(Q.InMemoryQuotaStore(), provider_namespace="",
                           usage_period="2026-12", hard_cap=5, per_minute_cap=5)
        with self.assertRaises(Q.QuotaMisconfigured):
            Q.QuotaManager(Q.InMemoryQuotaStore(), provider_namespace="R",
                           usage_period="", hard_cap=5, per_minute_cap=5)
        mgr, _ = manager()
        with self.assertRaises(Q.QuotaMisconfigured):
            mgr.reserve("", support.utc(5), 1)

    def test_lifecycle_and_tally(self):
        mgr, store = manager()
        reservation = mgr.reserve("run-1", support.utc(5, 30), 1)
        inflight = mgr.begin_request(reservation.reservation_id)
        self.assertEqual(inflight.request_state, ReservationState.IN_FLIGHT)
        done = mgr.complete(reservation.reservation_id, True)
        self.assertEqual(done.request_state, ReservationState.SUCCEEDED)
        usage = store.load_usage("RAILRADAR", "2026-12")
        self.assertEqual((usage.reserved_calls, usage.successful_calls,
                          usage.failed_calls), (1, 1, 0))

    def test_failed_attempt_still_counted(self):
        mgr, store = manager()
        reservation = mgr.reserve("run-1", support.utc(5, 30), 1)
        mgr.begin_request(reservation.reservation_id)
        mgr.complete(reservation.reservation_id, False)
        usage = store.load_usage("RAILRADAR", "2026-12")
        self.assertEqual((usage.reserved_calls, usage.failed_calls), (1, 1))

    def test_retry_uses_new_identity(self):
        mgr, _ = manager()
        first = mgr.reserve("run-1", support.utc(5, 30), 1)
        mgr.begin_request(first.reservation_id)
        mgr.complete(first.reservation_id, False)
        second = mgr.reserve("run-1", support.utc(5, 30), 2)
        self.assertNotEqual(first.reservation_id, second.reservation_id)

    def test_in_flight_recovery_mints_fresh_attempt(self):
        clock = D.FixedClock(support.utc(5, 0))
        mgr, store = manager(clock=clock)
        reservation = mgr.reserve("run-1", support.utc(5, 0), 1)
        mgr.begin_request(reservation.reservation_id)
        clock.advance(dt.timedelta(seconds=Q.LEASE_SECONDS + 1))
        fresh = mgr.recover_expired()
        self.assertEqual(fresh, [2])
        stuck = store.get_reservation(reservation.reservation_id)
        self.assertEqual(stuck.request_state, ReservationState.FAILED)
        retry = mgr.reserve("run-1", support.utc(5, 0), 2)
        self.assertNotEqual(retry.reservation_id, reservation.reservation_id)

    def test_concurrent_reserve_single_winner(self):
        mgr, store = manager(hard_cap=100, per_minute_cap=1000)
        winners, errors = [], []

        def worker():
            try:
                winners.append(mgr.reserve("run-1", support.utc(5, 30), 1))
            except Exception as exc:  # noqa: BLE001 - collected
                errors.append(exc)

        threads = [threading.Thread(target=worker) for _ in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len({r.reservation_id for r in winners}), 1)
        self.assertEqual(store.load_usage("RAILRADAR", "2026-12").reserved_calls, 1)

    def test_concurrent_distinct_attempts_all_counted(self):
        mgr, store = manager(hard_cap=100, per_minute_cap=1000)
        seen, errors = [], []

        def worker(n):
            try:
                seen.append(mgr.reserve(f"run-{n}", support.utc(5, 30), 1))
            except Exception as exc:  # noqa: BLE001 - collected
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(errors, [])
        self.assertEqual(len({r.reservation_id for r in seen}), 8)

    def test_live_disabled_by_default(self):
        mgr, _ = manager()
        self.assertFalse(mgr.enabled)


class DynamoContractTests(unittest.TestCase):
    def _fake_table(self):
        return _FakeTable()

    def test_conditional_insert_and_update(self):
        store = Q.DynamoQuotaStore(self._fake_table(), "t")
        reservation = Q.QuotaReservation(
            reservation_id="r1", provider_namespace="R", usage_period="P",
            train_run_id="run", scheduled_slot_utc=support.utc(5, 30),
            attempt_no=1, reserved_at=support.utc(5, 30))
        self.assertTrue(store.insert_reservation(reservation))
        self.assertFalse(store.insert_reservation(reservation))
        back = store.get_reservation("r1")
        self.assertEqual(back.train_run_id, "run")
        moved = Q.QuotaReservation(
            reservation_id="r1", provider_namespace="R", usage_period="P",
            train_run_id="run", scheduled_slot_utc=support.utc(5, 30),
            attempt_no=1, reserved_at=support.utc(5, 30),
            request_state=ReservationState.IN_FLIGHT)
        self.assertTrue(store.update_reservation(moved, ReservationState.RESERVED))
        self.assertFalse(store.update_reservation(moved, ReservationState.RESERVED))

    def test_manager_roundtrip_over_dynamo_contract(self):
        store = Q.DynamoQuotaStore(self._fake_table(), "t")
        mgr = Q.QuotaManager(store, provider_namespace="R", usage_period="P",
                             hard_cap=5, per_minute_cap=5,
                             clock=D.FixedClock(support.utc(5)))
        reservation = mgr.reserve("run-1", support.utc(5, 30), 1)
        mgr.begin_request(reservation.reservation_id)
        mgr.complete(reservation.reservation_id, True)
        usage = store.load_usage("R", "P")
        self.assertEqual((usage.reserved_calls, usage.successful_calls), (1, 1))


class _FakeTable:
    """In-memory stand-in honoring the conditional expressions used."""

    def __init__(self):
        self.items = {}

    def get_item(self, TableName, Key):
        item = self.items.get(Key["pk"])
        return {"Item": dict(item)} if item else {}

    def put_item(self, TableName, Item, ConditionExpression=None):
        if ConditionExpression == "attribute_not_exists(pk)":
            if Item["pk"] in self.items:
                raise Q.DynamoConditionalFailed("exists")
        self.items[Item["pk"]] = dict(Item)
        return {}

    def update_item(self, TableName, Key, UpdateExpression,
                    ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None):
        item = self.items.get(Key["pk"])
        if item is None:
            raise Q.DynamoConditionalFailed("missing")
        if (ConditionExpression == "#s = :expected" and
                item.get("state") != ExpressionAttributeValues[":expected"]):
            raise Q.DynamoConditionalFailed("state mismatch")
        item["state"] = ExpressionAttributeValues[":new"]
        return {}

    def query(self, TableName, IndexName, KeyConditionExpression,
              ExpressionAttributeValues, Select=None):
        since = ExpressionAttributeValues[":since"]
        count = sum(
            1 for item in self.items.values()
            if item.get("pk", "").startswith("RES#")
            and item.get("reserved_at", "") >= since)
        return {"Count": count}


if __name__ == "__main__":
    unittest.main()
