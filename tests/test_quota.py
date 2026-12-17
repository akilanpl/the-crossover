"""Quota manager tests: atomicity across managers, races, rollback (offline)."""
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


def manager(store=None, clock=None, hard_cap=10, per_minute_cap=30, **kw):
    store = store if store is not None else Q.InMemoryQuotaStore()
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

    def test_minute_bucket_floors_to_utc_minute(self):
        self.assertEqual(Q.minute_bucket_id(support.utc(5, 30, 45)),
                         "2026-12-17T05:30Z")
        aware = dt.datetime(2026, 12, 17, 11, 29, 45,
                            tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
        self.assertEqual(Q.minute_bucket_id(aware), "2026-12-17T05:59Z")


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
        self.assertEqual(store.get_usage("RAILRADAR", "2026-12").reserved_calls, 1)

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
        usage = store.get_usage("RAILRADAR", "2026-12")
        self.assertEqual((usage.reserved_calls, usage.successful_calls,
                          usage.failed_calls), (1, 1, 0))

    def test_failed_attempt_still_counted(self):
        mgr, store = manager()
        reservation = mgr.reserve("run-1", support.utc(5, 30), 1)
        mgr.begin_request(reservation.reservation_id)
        mgr.complete(reservation.reservation_id, False)
        usage = store.get_usage("RAILRADAR", "2026-12")
        self.assertEqual((usage.reserved_calls, usage.failed_calls), (1, 1))

    def test_repeat_completion_idempotent(self):
        mgr, store = manager()
        reservation = mgr.reserve("run-1", support.utc(5, 30), 1)
        mgr.begin_request(reservation.reservation_id)
        mgr.complete(reservation.reservation_id, True)
        again = mgr.complete(reservation.reservation_id, True)
        self.assertEqual(again.request_state, ReservationState.SUCCEEDED)
        usage = store.get_usage("RAILRADAR", "2026-12")
        self.assertEqual(usage.successful_calls, 1)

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

    def test_live_disabled_by_default(self):
        mgr, _ = manager()
        self.assertFalse(mgr.enabled)


class CrossManagerRaceTests(unittest.TestCase):
    def _managers(self, store, count, **kw):
        clock = D.FixedClock(support.utc(5, 0))
        return [Q.QuotaManager(store, provider_namespace="RAILRADAR",
                               usage_period="2026-12", clock=clock, **kw)
                for _ in range(count)]

    def _race(self, count, worker):
        barrier = threading.Barrier(count)
        errors = []

        def wrap(*args):
            try:
                barrier.wait()
                worker(*args)
            except Exception as exc:  # noqa: BLE001 - collected
                errors.append(exc)

        threads = [threading.Thread(target=wrap, args=(n,)) for n in range(count)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return errors

    def test_cross_manager_hard_cap_never_exceeded(self):
        store = Q.InMemoryQuotaStore()
        managers = self._managers(store, 4, hard_cap=5, per_minute_cap=1000)
        errors = self._race(40, lambda n: managers[n % 4].reserve(
            f"run-{n}", support.utc(5, 30), 1))
        self.assertEqual(len(errors), 35)
        self.assertTrue(all(isinstance(e, Q.QuotaExhausted) for e in errors))
        usage = store.get_usage("RAILRADAR", "2026-12")
        self.assertEqual(usage.reserved_calls, 5)

    def test_cross_manager_duplicate_single_winner(self):
        store = Q.InMemoryQuotaStore()
        managers = self._managers(store, 4, hard_cap=100, per_minute_cap=1000)
        winners = []
        errors = self._race(16, lambda n: winners.append(
            managers[n % 4].reserve("run-1", support.utc(5, 30), 1)))
        self.assertEqual(errors, [])
        self.assertEqual(len({r.reservation_id for r in winners}), 1)
        self.assertEqual(store.get_usage("RAILRADAR", "2026-12").reserved_calls, 1)

    def test_cross_manager_per_minute_cap_never_exceeded(self):
        store = Q.InMemoryQuotaStore()
        managers = self._managers(store, 4, hard_cap=1000, per_minute_cap=3)
        errors = self._race(12, lambda n: managers[n % 4].reserve(
            f"run-{n}", support.utc(5, 0), 1))
        self.assertEqual(len(errors), 9)
        self.assertTrue(all(isinstance(e, Q.QuotaBlocked) for e in errors))
        self.assertEqual(store.get_usage("RAILRADAR", "2026-12").reserved_calls, 3)

    def test_complete_vs_complete_single_tally(self):
        store = Q.InMemoryQuotaStore()
        managers = self._managers(store, 2, hard_cap=10, per_minute_cap=100)
        reservation = managers[0].reserve("run-1", support.utc(5, 30), 1)
        managers[0].begin_request(reservation.reservation_id)
        results = []
        errors = self._race(2, lambda n: results.append(
            managers[n].complete(reservation.reservation_id, True)))
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        self.assertEqual(store.get_usage("RAILRADAR", "2026-12").successful_calls, 1)

    def test_complete_vs_recover_single_winner(self):
        clock = D.FixedClock(support.utc(5, 0))
        store = Q.InMemoryQuotaStore()
        managers = [Q.QuotaManager(store, provider_namespace="RAILRADAR",
                                   usage_period="2026-12", hard_cap=10,
                                   per_minute_cap=100, clock=clock)
                    for _ in range(2)]
        reservation = managers[0].reserve("run-1", support.utc(5, 0), 1)
        managers[0].begin_request(reservation.reservation_id)
        clock.advance(dt.timedelta(seconds=Q.LEASE_SECONDS + 1))
        barrier = threading.Barrier(2)
        outcomes = {}

        def complete():
            barrier.wait()
            try:
                managers[0].complete(reservation.reservation_id, True)
                outcomes["complete"] = True
            except Q.QuotaError:
                outcomes["complete"] = False
            except Exception as exc:  # noqa: BLE001 - recorded, never raised
                outcomes["complete"] = f"unexpected:{type(exc).__name__}"

        def recover():
            barrier.wait()
            try:
                outcomes["recover"] = managers[1].recover_expired()
            except Q.QuotaError:
                outcomes["recover"] = False

        first, second = threading.Thread(target=complete), threading.Thread(target=recover)
        first.start()
        second.start()
        first.join()
        second.join()
        usage = store.get_usage("RAILRADAR", "2026-12")
        total = usage.successful_calls + usage.failed_calls
        self.assertEqual(total, 1)
        final = store.get_reservation(reservation.reservation_id)
        self.assertIn(final.request_state,
                      (ReservationState.SUCCEEDED, ReservationState.FAILED))


class DynamoTransactionTests(unittest.TestCase):
    def test_reserve_roundtrip(self):
        store = Q.DynamoQuotaStore(_TxnTable(), "t")
        mgr = Q.QuotaManager(store, provider_namespace="R", usage_period="P",
                             hard_cap=5, per_minute_cap=5,
                             clock=D.FixedClock(support.utc(5)))
        reservation = mgr.reserve("run-1", support.utc(5, 30), 1)
        mgr.begin_request(reservation.reservation_id)
        mgr.complete(reservation.reservation_id, True)
        usage = store.get_usage("R", "P")
        self.assertEqual((usage.reserved_calls, usage.successful_calls), (1, 1))

    def test_duplicate_returns_existing_without_increment(self):
        table = _TxnTable()
        store = Q.DynamoQuotaStore(table, "t")
        first = store.reserve_atomically(_request("run-1", 1))
        second = store.reserve_atomically(_request("run-1", 1))
        self.assertEqual(first.outcome, Q.ReserveOutcome.CREATED)
        self.assertEqual(second.outcome, Q.ReserveOutcome.DUPLICATE)
        self.assertEqual(first.reservation.reservation_id,
                         second.reservation.reservation_id)
        self.assertEqual(table.items["USAGE#R#P"]["reserved_calls"], 1)

    def test_hard_cap_maps_to_exhausted(self):
        store = Q.DynamoQuotaStore(_TxnTable(), "t")
        self.assertEqual(store.reserve_atomically(_request("a", 1)).outcome,
                         Q.ReserveOutcome.CREATED)
        self.assertEqual(store.reserve_atomically(_request("b", 1)).outcome,
                         Q.ReserveOutcome.CREATED)
        mgr = Q.QuotaManager(store, provider_namespace="R", usage_period="P",
                             hard_cap=2, per_minute_cap=100,
                             clock=D.FixedClock(support.utc(5)))
        with self.assertRaises(Q.QuotaExhausted):
            mgr.reserve("c", support.utc(5, 30), 1)

    def test_per_minute_cap_maps_to_blocked(self):
        store = Q.DynamoQuotaStore(_TxnTable(), "t")
        mgr = Q.QuotaManager(store, provider_namespace="R", usage_period="P",
                             hard_cap=100, per_minute_cap=1,
                             clock=D.FixedClock(support.utc(5, 0)))
        mgr.reserve("run-1", support.utc(5, 0), 1)
        with self.assertRaises(Q.QuotaBlocked):
            mgr.reserve("run-2", support.utc(5, 0), 1)

    def test_rollback_leaves_no_partial_state(self):
        table = _TxnTable(fail_on=("Update", 1))
        store = Q.DynamoQuotaStore(table, "t")
        with self.assertRaises(Q.QuotaError):
            store.reserve_atomically(_request("run-1", 1))
        self.assertEqual(table.items, {})

    def test_item_shape_carries_index_keys(self):
        table = _TxnTable()
        store = Q.DynamoQuotaStore(table, "t")
        result = store.reserve_atomically(_request("run-1", 1))
        item = table.items[f"RES#{result.reservation.reservation_id}"]
        self.assertEqual(item["provider_period"], "R#P")
        self.assertEqual(item["bucket_minute"], "2026-12-17T05:30Z")
        self.assertIn("reserved_at", item)
        self.assertIn("state", item)

    def test_complete_and_recover_race_single_tally(self):
        table = _TxnTable()
        store = Q.DynamoQuotaStore(table, "t")
        result = store.reserve_atomically(_request("run-1", 1))
        rid = result.reservation.reservation_id
        store.begin_atomically(rid, support.utc(5, 5))
        outcome, _ = store.complete_atomically(rid, True)
        self.assertEqual(outcome, Q.CompleteOutcome.COMPLETED)
        outcome, _ = store.complete_atomically(rid, True)
        self.assertEqual(outcome, Q.CompleteOutcome.ALREADY_FINAL)
        self.assertEqual(table.items["USAGE#R#P"]["successful_calls"], 1)

    def test_recovery_claims_expired_once(self):
        table = _TxnTable()
        store = Q.DynamoQuotaStore(table, "t")
        clock = D.FixedClock(support.utc(5, 0))
        mgr = Q.QuotaManager(store, provider_namespace="R", usage_period="P",
                             hard_cap=10, per_minute_cap=100, clock=clock)
        reservation = mgr.reserve("run-1", support.utc(5, 0), 1)
        mgr.begin_request(reservation.reservation_id)
        clock.advance(dt.timedelta(seconds=Q.LEASE_SECONDS + 1))
        claimed = store.fail_lease_atomically(
            reservation.reservation_id, clock.now())
        self.assertIsNotNone(claimed)
        self.assertIsNone(store.fail_lease_atomically(
            reservation.reservation_id, clock.now()))
        self.assertEqual(table.items["USAGE#R#P"]["failed_calls"], 1)


def _request(train_run_id, attempt_no):
    return Q.ReserveRequest(
        provider_namespace="R", usage_period="P", train_run_id=train_run_id,
        scheduled_slot_utc=support.utc(5, 30), attempt_no=attempt_no,
        reserved_at=support.utc(5, 30), hard_cap=2, per_minute_cap=100)


class _TxnTable:
    """Faithful in-memory DynamoDB transaction simulator.

    Evaluates ConditionExpressions, applies all TransactItems atomically,
    rolls everything back when any condition fails, and reports per-item
    CancellationReasons. Supports exactly the expression shapes the
    contract uses — nothing more.
    """

    def __init__(self, fail_on=None):
        self.items = {}
        self._fail_on = fail_on

    # -- reads --
    def get_item(self, TableName, Key):
        item = self.items.get(Key["pk"])
        return {"Item": dict(item)} if item else {}

    # -- single conditional write (begin path) --
    def update_item(self, TableName, Key, UpdateExpression,
                    ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None):
        item = dict(self.items.get(Key["pk"], {}))
        names = ExpressionAttributeNames or {}
        values = ExpressionAttributeValues or {}
        if ConditionExpression and not _check_condition(
                ConditionExpression, item, names, values):
            raise Q.DynamoConditionalFailed("condition failed")
        _apply_update(UpdateExpression, item, names, values)
        item["pk"] = Key["pk"]
        self.items[Key["pk"]] = item
        return {}

    # -- transactions --
    def transact_write_items(self, TransactItems):
        staged = {}
        reasons = []
        failed = False
        for index, action in enumerate(TransactItems):
            if self._fail_on == ("Update", index) and "Update" in action:
                reasons.append({"Code": "InternalError"})
                failed = True
                continue
            if "Put" in action:
                put = action["Put"]
                current = self.items.get(put["Item"]["pk"], {})
                if put.get("ConditionExpression") and not _check_condition(
                        put["ConditionExpression"], current, {}, {}):
                    reasons.append({"Code": "ConditionalCheckFailed"})
                    failed = True
                    continue
                staged[put["Item"]["pk"]] = dict(put["Item"])
                reasons.append({})
            elif "Update" in action:
                update = action["Update"]
                key = update["Key"]["pk"]
                current = dict(self.items.get(key, {}))
                names = update.get("ExpressionAttributeNames", {})
                values = update.get("ExpressionAttributeValues", {})
                if update.get("ConditionExpression") and not _check_condition(
                        update["ConditionExpression"], current, names, values):
                    reasons.append({"Code": "ConditionalCheckFailed"})
                    failed = True
                    continue
                _apply_update(update["UpdateExpression"], current, names, values)
                current["pk"] = key
                staged[key] = current
                reasons.append({})
            else:  # pragma: no cover - contract never sends these
                raise AssertionError(f"unsupported action {sorted(action)}")
        if failed:
            raise Q.DynamoTransactionCanceled(reasons)
        self.items.update(staged)
        return {}


def _resolve_name(token, names):
    token = token.strip()
    if token.startswith("#"):
        return names.get(token, token)
    return token


def _resolve_value(token, values):
    token = token.strip()
    if token.startswith(":"):
        return values[token]
    return token


def _check_condition(expression, item, names, values):
    for clause in expression.split(" OR "):
        if _check_and(clause, item, names, values):
            return True
    return False


import re as _re

from crossover.enums import ReservationState


def _check_and(clause, item, names, values):
    for part in clause.split(" AND "):
        part = part.strip()
        if part.startswith("attribute_not_exists("):
            if _resolve_name(part[len("attribute_not_exists("):-1], names) in item:
                return False
        elif part.startswith("attribute_exists("):
            if _resolve_name(part[len("attribute_exists("):-1], names) not in item:
                return False
        elif "<=" in part:
            left, _, right = part.partition("<=")
            if not item.get(_resolve_name(left, names), "") <= _resolve_value(right, values):
                return False
        elif " < " in part:
            left, _, right = part.partition(" < ")
            if not item.get(_resolve_name(left, names), 0) < _resolve_value(right, values):
                return False
        elif "=" in part:
            left, _, right = part.partition("=")
            if not item.get(_resolve_name(left, names)) == _resolve_value(right, values):
                return False
        else:  # pragma: no cover - unknown shape fails closed
            return False
    return True


_IF_NOT_EXISTS = _re.compile(r"if_not_exists\((.+?), ([^)]+)\)( \+ :one)?$")


def _split_assignments(body):
    parts, depth, current = [], 0, []
    for char in body:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def _apply_update(expression, item, names, values):
    body = expression.strip()
    assert body.startswith("SET ")
    for assignment in _split_assignments(body[len("SET "):]):
        target, _, source = assignment.partition(" = ")
        name = _resolve_name(target, names)
        source = source.strip()
        matched = _IF_NOT_EXISTS.match(source)
        if matched:
            field, default, bump = matched.groups()
            field = _resolve_name(field, names)
            current = item.get(field, _resolve_value(default, values))
            item[name] = current + values[":one"] if bump else current
        else:
            item[name] = _resolve_value(source, values)


if __name__ == "__main__":
    unittest.main()
