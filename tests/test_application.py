"""API handler, DynamoDB conditions, worker, corrections, calibration."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import api as API
from crossover import dynamo as D
from crossover import notify_worker as W
from crossover import corrections as C
from crossover import calibration as CAL
from crossover.dynamo import ConditionalCheckFailed
from crossover.identity import PolicyError

T0 = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.timezone.utc)
A1 = dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
D2 = dt.datetime(2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc)


def journey_body(**kw):
    body = {
        "journey_id": "J1", "train1_run_key": "R1", "train2_run_key": "R2",
        "transfer_station_code": "KPD",
        "train1_number": "12243", "train2_number": "12639",
        "train1_scheduled_arrival": A1.isoformat(),
        "train2_scheduled_departure": D2.isoformat(),
        "train1_schedule": {
            "service_date": "2026-12-17", "entries": [
                {"station_code": "MAS", "sequence": 1},
                {"station_code": "KPD", "sequence": 2}]},
        "train2_schedule": {
            "service_date": "2026-12-17", "entries": [
                {"station_code": "KPD", "sequence": 1},
                {"station_code": "SBC", "sequence": 2}]},
    }
    body.update(kw)
    return body


def req(method="GET", path="/", params=None, body=None, sub="user-1"):
    return API.Request(method=method, path=path, path_params=params or {},
                       query={}, body=body or {}, requester_sub=sub,
                       request_id="r1")


class FakeTable:
    """Enforces the exact condition expressions DynamoAppStore sends."""

    def __init__(self, key):
        self.key = key
        self.items = {}

    def _id(self, item):
        return item[self.key]

    def put_item(self, Item, ConditionExpression=None,
                 ExpressionAttributeValues=None):
        ident = self._id(Item)
        current = self.items.get(ident)
        values = ExpressionAttributeValues or {}
        if ConditionExpression == "attribute_not_exists(journey_id)" \
                or ConditionExpression == "attribute_not_exists(event_id)" \
                or ConditionExpression == "attribute_not_exists(group_id)" \
                or ConditionExpression == "attribute_not_exists(outcome_id)":
            if current is not None:
                raise ConditionalCheckFailed("exists")
        elif ConditionExpression == "state_version = :expected":
            if current is None or current.get("state_version") != values[
                    ":expected"]:
                raise ConditionalCheckFailed("version")
        self.items[ident] = dict(Item)
        return {}

    def get_item(self, Key):
        ident = Key[self.key]
        return {"Item": dict(self.items[ident])} if ident in self.items \
            else {}

    def update_item(self, Key, UpdateExpression="", ConditionExpression=None,
                    ExpressionAttributeValues=None, ReturnValues=None):
        ident = Key[self.key]
        current = self.items.get(ident)
        values = ExpressionAttributeValues or {}
        if ConditionExpression == "claim_status = :pending":
            if current is None or current.get("claim_status") != values[
                    ":pending"]:
                raise ConditionalCheckFailed("not-pending")
            current = {**current, "claim_status": values[":claimed"],
                       "claim_owner": values[":owner"]}
        elif ConditionExpression == \
                "claim_status = :claimed AND claim_owner = :owner":
            if current is None or current.get("claim_status") != values[
                    ":claimed"] or current.get("claim_owner") != values[
                    ":owner"]:
                raise ConditionalCheckFailed("not-owner")
            current = {**current, "claim_status": values[":status"]}
        self.items[ident] = current
        return {"Attributes": dict(current)}

    def query(self, KeyConditionExpression="", ExpressionAttributeValues=None):
        want = (ExpressionAttributeValues or {}).get(":j")
        return {"Items": [dict(v) for v in self.items.values()
                          if v.get("journey_id") == want]}


def dynamo_store():
    return D.DynamoAppStore({
        "journeys": FakeTable("journey_id"),
        "outbox_events": FakeTable("event_id"),
        "outbox_groups": FakeTable("group_id"),
        "outcomes": FakeTable("outcome_id")})


class ApiContract(unittest.TestCase):
    def test_register_get_cancel_flow(self):
        store = D.MemoryAppStore()
        created = API.register_journey(
            req("POST", "/v1/journeys", body=journey_body()), store)
        self.assertEqual(created.status, 201)
        got = API.get_journey(req(params={"journey_id": "J1"}), store)
        self.assertEqual(got.body["journey"]["lifecycle_status"], "ACTIVE")
        cancelled = API.cancel_journey(
            req("DELETE", params={"journey_id": "J1"}), store)
        self.assertEqual(
            cancelled.body["journey"]["lifecycle_status"], "CANCELLED")

    def test_ownership_boundary_returns_404(self):
        store = D.MemoryAppStore()
        API.register_journey(
            req("POST", "/v1/journeys", body=journey_body()), store)
        with self.assertRaises(API.ApiError) as ctx:
            API.get_journey(req(params={"journey_id": "J1"}, sub="user-2"),
                            store)
        self.assertEqual(ctx.exception.status, 404)

    def test_unauthenticated_rejected(self):
        with self.assertRaises(API.ApiError) as ctx:
            API.get_journey(
                req(params={"journey_id": "J1"}, sub=""),
                D.MemoryAppStore())
        self.assertEqual(ctx.exception.status, 401)

    def test_duplicate_register_conflicts(self):
        store = D.MemoryAppStore()
        API.register_journey(
            req("POST", "/v1/journeys", body=journey_body()), store)
        with self.assertRaises(API.ApiError) as ctx:
            API.register_journey(
                req("POST", "/v1/journeys", body=journey_body()), store)
        self.assertEqual(ctx.exception.status, 409)

    def test_invalid_route_rejected(self):
        store = D.MemoryAppStore()
        body = journey_body()
        body["train2_schedule"]["entries"] = [
            {"station_code": "SBC", "sequence": 1}]
        res = API.register_journey(req("POST", "/v1/journeys", body=body),
                                   store)
        self.assertEqual(res.status, 422)
        self.assertFalse(res.body["registered"])

    def test_outcome_round_trip(self):
        store = D.MemoryAppStore()
        API.register_journey(
            req("POST", "/v1/journeys", body=journey_body()), store)
        res = API.submit_outcome(req(
            "POST", params={"journey_id": "J1"},
            body={"outcome": "CONNECTION_MISSED",
                  "actual_train1_arrival_utc": A1.isoformat(),
                  "actual_train2_departure_utc": D2.isoformat(),
                  "evidence_source": "MANUAL_STATION_ANNOUNCEMENT",
                  "provenance": "REPLAY"}), store)
        self.assertEqual(res.status, 201)

    def test_health_reports_dependency(self):
        res = API.health(req(), {"store": lambda: None,
                                 "quota": lambda: 1 / 0})
        self.assertEqual(res.status, 503)
        self.assertEqual(res.body["dependencies"]["store"], "ok")


class DynamoConditions(unittest.TestCase):
    def test_create_conflict_update_flow(self):
        store = dynamo_store()
        API.register_journey(
            req("POST", "/v1/journeys", body=journey_body()), store)
        with self.assertRaises(API.ApiError) as ctx:
            API.register_journey(
                req("POST", "/v1/journeys", body=journey_body()), store)
        self.assertEqual(ctx.exception.status, 409)
        record = store.get_journey("J1")
        self.assertEqual(record.journey.owner_sub, "user-1")
        from crossover.api import ConflictError
        with self.assertRaises(ConflictError):
            store.update_journey(record.journey, 99, {})
        updated = store.update_journey(record.journey, 0, {"ok": True})
        self.assertEqual(updated.version, 1)

    def test_group_claim_single_winner(self):
        store = dynamo_store()
        store.put_group_if_absent("J1", {"group_id": "G1",
                                         "member_event_ids": ["E1"]})
        claimed = store.claim_group("J1", "G1", "w1")
        self.assertEqual(claimed["claim_status"], "CLAIMED")
        from crossover.api import ConflictError
        with self.assertRaises(ConflictError):
            store.claim_group("J1", "G1", "w2")
        acked = store.ack_group("J1", "G1", "w1", "PUBLISHED")
        self.assertEqual(acked["claim_status"], "PUBLISHED")

    def test_event_put_idempotent(self):
        store = dynamo_store()
        event = {"event_id": "E1", "kind": "RISK_TRANSITION"}
        store.put_event_if_absent("J1", event)
        store.put_event_if_absent("J1", event)
        events, _ = store.list_events("J1")
        self.assertEqual(len(events), 1)


class NotifyWorker(unittest.TestCase):
    def _group(self, store):
        store.put_event_if_absent("J1", {"event_id": "E1",
                                         "journey_id": "J1",
                                         "event_kind": "RISK_TRANSITION",
                                         "presented_tier": "WATCH",
                                         "risk_tier": "WATCH",
                                         "reason_code": "two_consecutive",
                                         "confidence": "HIGH"})
        store.put_group_if_absent("J1", {"group_id": "G1",
                                         "journey_id": "J1",
                                         "member_event_ids": ["E1"]})

    def test_publish_and_ack(self):
        store = D.MemoryAppStore()
        self._group(store)
        published = {}

        class SNS:
            def publish(self, TopicArn, Message, Subject):
                published["msg"] = Message
                return {"MessageId": "m1"}

        res = W.process_record({"group_id": "G1", "journey_id": "J1"},
                               store=store, sns=SNS(), worker_id="w1",
                               topic_arn="arn:t")
        self.assertEqual(res.action, "published")
        self.assertEqual(res.message_id, "m1")
        self.assertIn("WATCH", published["msg"])

    def test_lost_claim_race_is_duplicate(self):
        store = D.MemoryAppStore()
        self._group(store)
        store.claim_group("J1", "G1", "w-other")

        class SNS:
            def publish(self, **kw):
                raise AssertionError("must not publish")

        res = W.process_record({"group_id": "G1", "journey_id": "J1"},
                               store=store, sns=SNS(), worker_id="w1",
                               topic_arn="arn:t")
        self.assertEqual(res.action, "duplicate")

    def test_incomplete_membership_retries(self):
        store = D.MemoryAppStore()
        store.put_group_if_absent("J1", {"group_id": "G1",
                                         "journey_id": "J1",
                                         "member_event_ids": ["E1", "E2"]})
        store.put_event_if_absent("J1", {"event_id": "E1",
                                         "journey_id": "J1",
                                         "event_kind": "RISK_TRANSITION",
                                         "presented_tier": "WATCH",
                                         "risk_tier": "WATCH",
                                         "reason_code": "x",
                                         "confidence": "HIGH"})

        class SNS:
            def publish(self, **kw):
                raise AssertionError("must not publish")

        res = W.process_record({"group_id": "G1", "journey_id": "J1"},
                               store=store, sns=SNS(), worker_id="w1",
                               topic_arn="arn:t")
        self.assertEqual(res.action, "retry")


class Corrections(unittest.TestCase):
    def test_retraction_excludes_fact(self):
        from test_usecase import cancel_fact
        ledger = C.CorrectionLedger()
        fact = cancel_fact(key="NTES-x")
        accepted = type("A", (), {"hard_fact_id": "F1"})()
        ledger.corrections["F1"] = C.FactCorrection(
            correction_id="C1", hard_fact_id="F1", journey_id="J1",
            action="RETRACT", operator_id="ops-1", reason="wrong run",
            recorded_at=T0)
        remaining = ledger.active_facts([accepted, fact])
        self.assertEqual(remaining, [fact])

    def test_operator_and_reason_required(self):
        ledger = C.CorrectionLedger()
        with self.assertRaises(PolicyError):
            C.submit_correction(ledger=ledger, hard_fact_id="F1",
                                journey_id="J1", action="RETRACT",
                                operator_id="", reason="x")
        with self.assertRaises(PolicyError):
            C.submit_correction(ledger=ledger, hard_fact_id="F1",
                                journey_id="J1", action="RETRACT",
                                operator_id="ops", reason="")

    def test_duplicate_correction_rejected(self):
        ledger = C.CorrectionLedger()
        C.submit_correction(ledger=ledger, hard_fact_id="F1",
                            journey_id="J1", action="RETRACT",
                            operator_id="ops", reason="wrong",
                            recorded_at=T0)
        with self.assertRaises(PolicyError):
            C.submit_correction(ledger=ledger, hard_fact_id="F1",
                                journey_id="J1", action="RETRACT",
                                operator_id="ops", reason="again",
                                recorded_at=T0)

    def test_supersede_requires_valid_replacement(self):
        from test_usecase import cancel_fact
        ledger = C.CorrectionLedger()
        with self.assertRaises(Exception):
            C.submit_correction(
                ledger=ledger, hard_fact_id="F1", journey_id="J1",
                action="SUPERSEDE", operator_id="ops", reason="update",
                replacement=cancel_fact(key="NTES-bad", run="OTHER-RUN"),
                expected_journey=type("J", (), {
                    "train1_run_key": "R1", "train2_run_key": "R2",
                    "service_date": dt.date(2026, 12, 17)})(),
                recorded_at=T0)


class CalibrationTests(unittest.TestCase):
    def test_brier_and_logloss(self):
        self.assertAlmostEqual(
            CAL.brier_score([0.0, 1.0], [0, 1]), 0.0)
        self.assertGreater(CAL.log_loss([0.9], [0]), 2.0)

    def test_ece_zero_for_matched(self):
        probs = [0.1] * 10 + [0.9] * 10
        labels = [0] * 9 + [1] + [1] * 9 + [0]
        ece = CAL.expected_calibration_error(probs, labels, bins=2)
        self.assertAlmostEqual(ece, 0.0, places=6)

    def test_platt_gate_and_monotonic(self):
        with self.assertRaises(ValueError):
            CAL.fit_platt([0.5] * 10, [0] * 10, [])
        probs = [0.1, 0.2, 0.3, 0.4, 0.6, 0.7, 0.8, 0.9] * 5
        labels = [0, 0, 0, 0, 1, 1, 1, 1] * 5
        fit = CAL.fit_platt(probs, labels, [{"run": "syn"}])
        self.assertLess(CAL.apply_platt(fit, 0.2),
                        CAL.apply_platt(fit, 0.8))
        held = CAL.evaluate_calibrator(
            fit, [0.4, 0.6], [0, 1], CAL.apply_platt)
        self.assertIsNotNone(held.heldout_brier_baseline)

    def test_pinball_and_coverage(self):
        self.assertAlmostEqual(CAL.pinball_loss(0.5, 10.0, 12.0), 1.0)
        self.assertAlmostEqual(
            CAL.quantile_coverage([5.0, 7.0], [4.0, 9.0], 0.5), 0.5)


def fact_body(**kw):
    body = {"train_role": "TRAIN1", "operational_event_type": "CANCELLED",
            "train_run_id": "R1", "source_namespace": "MANUAL_NTES",
            "source_fact_key": "NTES-1",
            "source_observed_at_utc": T0.isoformat(),
            "event_station_code": "KPD", "corroborated": True,
            "verification_provenance": "ops-double-check"}
    body.update(kw)
    return body


def registered_store():
    import tests.phase5_support as S
    import dataclasses
    from crossover.enums import LifecycleStatus
    store = D.MemoryAppStore()
    journey = dataclasses.replace(
        S.journey(), owner_sub="user-1",
        lifecycle_status=LifecycleStatus.ACTIVE)
    store.create_journey(journey, {"registered": True})
    return store


class HardFactRoutes(unittest.TestCase):
    def test_fact_accepted_then_applied_on_cycle(self):
        from crossover import evaluator as E
        store = registered_store()
        res = API.submit_hard_fact(
            req("POST", params={"journey_id": "J1"}, body=fact_body()),
            store)
        self.assertEqual(res.status, 201)
        self.assertIn("hard_fact_id", res.body)

        class SQS:
            def __init__(self):
                self.sent = []

            def send_message(self, QueueUrl, MessageBody):
                self.sent.append(MessageBody)

        sqs = SQS()
        by_run = {
            "R1": {"delay_mean": 9.0, "delay_sigma": 8.0,
                   "observation_id": "o1", "provenance": "LIVE",
                   "confidence": "HIGH",
                   "source_observed_at": T0.isoformat(),
                   "fetched_at": T0.isoformat()},
            "R2": {"delay_mean": 12.0, "delay_sigma": 5.0,
                   "observation_id": "o2", "provenance": "LIVE",
                   "confidence": "HIGH",
                   "source_observed_at": T0.isoformat(),
                   "fetched_at": T0.isoformat()},
        }
        out = E.run_evaluation(
            "J1", store=store, observations=E.DictObservations(by_run),
            sqs=sqs, queue_url="q", now=T0)
        self.assertTrue(out["ok"])
        record = store.get_journey("J1")
        self.assertEqual(record.journey.risk_tier.value, "ACT_NOW")
        self.assertEqual(
            record.last_status.get("pending_facts", []), [])

    def test_delay_alone_rejected(self):
        store = registered_store()
        with self.assertRaises(API.ApiError) as ctx:
            API.submit_hard_fact(
                req("POST", params={"journey_id": "J1"},
                    body={"delay_minutes": 90}), store)
        self.assertEqual(ctx.exception.status, 400)

    def test_wrong_source_and_run_rejected(self):
        store = registered_store()
        with self.assertRaises(API.ApiError) as ctx:
            API.submit_hard_fact(
                req("POST", params={"journey_id": "J1"},
                    body=fact_body(source_namespace="LIVE_OBSERVATION")),
                store)
        self.assertEqual(ctx.exception.code, "invalid_fact_source")
        with self.assertRaises(API.ApiError) as ctx:
            API.submit_hard_fact(
                req("POST", params={"journey_id": "J1"},
                    body=fact_body(train_run_id="OTHER")), store)
        self.assertEqual(ctx.exception.code, "fact_rejected")

    def test_foreign_owner_cannot_file(self):
        store = registered_store()
        with self.assertRaises(API.ApiError) as ctx:
            API.submit_hard_fact(
                req("POST", params={"journey_id": "J1"},
                    body=fact_body(), sub="user-2"), store)
        self.assertEqual(ctx.exception.status, 404)

    def test_correction_requires_admin(self):
        store = registered_store()
        body = {"hard_fact_id": "F1", "action": "RETRACT",
                "reason": "wrong run"}
        with self.assertRaises(API.ApiError) as ctx:
            API.submit_correction(
                req("POST", params={"journey_id": "J1"}, body=body),
                store)
        self.assertEqual(ctx.exception.status, 403)
        admin = req("POST", params={"journey_id": "J1"}, body=body)
        admin = API.Request(method=admin.method, path=admin.path,
                            path_params=admin.path_params, query={},
                            body=body, requester_sub="user-1",
                            request_id="r1",
                            claims={"cognito:groups": ["admin"]})
        res = API.submit_correction(admin, store)
        self.assertEqual(res.status, 201)
        self.assertEqual(res.body["action"], "RETRACT")

    def test_live_departure_creates_fact(self):
        from crossover import evaluator as E
        store = registered_store()

        class SQS:
            def send_message(self, QueueUrl, MessageBody):
                pass

        by_run = {
            "R1": {"delay_mean": 60.0, "delay_sigma": 8.0,
                   "observation_id": "o1", "provenance": "LIVE",
                   "confidence": "HIGH",
                   "source_observed_at": T0.isoformat(),
                   "fetched_at": T0.isoformat()},
            "R2": {"delay_mean": 12.0, "delay_sigma": 5.0,
                   "observation_id": "o2", "provenance": "LIVE",
                   "confidence": "HIGH",
                   "source_observed_at": T0.isoformat(),
                   "fetched_at": T0.isoformat(),
                   "actual_departure_at_utc":
                       "2026-12-17T04:05:00+00:00",
                   "corroborated": True},
        }
        out = E.run_evaluation(
            "J1", store=store, observations=E.DictObservations(by_run),
            sqs=SQS(), queue_url="q", now=T0)
        self.assertTrue(out["ok"])
        record = store.get_journey("J1")
        self.assertEqual(record.journey.lifecycle_status.value, "MISSED")

    def test_uncorroborated_departure_creates_no_fact(self):
        from crossover import evaluator as E
        store = registered_store()

        class SQS:
            def send_message(self, QueueUrl, MessageBody):
                pass

        by_run = {
            "R1": {"delay_mean": 9.0, "delay_sigma": 8.0,
                   "observation_id": "o1", "provenance": "LIVE",
                   "confidence": "HIGH",
                   "source_observed_at": T0.isoformat(),
                   "fetched_at": T0.isoformat()},
            "R2": {"delay_mean": 12.0, "delay_sigma": 5.0,
                   "observation_id": "o2", "provenance": "LIVE",
                   "confidence": "HIGH",
                   "source_observed_at": T0.isoformat(),
                   "fetched_at": T0.isoformat(),
                   "actual_departure_at_utc":
                       "2026-12-17T04:05:00+00:00"},
        }
        out = E.run_evaluation(
            "J1", store=store, observations=E.DictObservations(by_run),
            sqs=SQS(), queue_url="q", now=T0)
        self.assertTrue(out["ok"])
        record = store.get_journey("J1")
        self.assertNotEqual(record.journey.lifecycle_status.value,
                            "MISSED")


class SweepReliability(unittest.TestCase):
    def test_reliability_counts_reconcile(self):
        from crossover import alert_backtest as AB
        import datetime as _dt
        base = _dt.datetime(2026, 11, 1, 3, 13,
                            tzinfo=_dt.timezone.utc)
        days = [AB.HistoryDay(
            service_date=_dt.date(2026, 11, d), d1_sched_arrival=base,
            d1_actual_arrival=base + _dt.timedelta(minutes=m),
            d1_delay_minutes=m,
            d2_sched_departure=base + _dt.timedelta(minutes=52),
            d2_actual_departure=base + _dt.timedelta(minutes=52),
            d2_delay_minutes=0.0)
            for d, m in [(1, 60.0), (2, 5.0), (3, 15.0), (4, 40.0)]]
        report = AB.reliability(days, transfer_minutes=20.0,
                                cutoff_seconds=180)
        self.assertEqual(report["status"], "REPLAY-COUNTERFACTUAL")
        total = sum(row["count"] for row in report["table"])
        self.assertEqual(total, report["n"])
        self.assertGreaterEqual(report["ece"], 0.0)
        self.assertLessEqual(report["ece"], 1.0)


if __name__ == "__main__":
    unittest.main()
