"""Evaluator loop and enriched delivery content (items 1+2)."""
import datetime as dt
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dataclasses

import tests.phase5_support as S
from crossover import dynamo as D
from crossover import evaluator as E
from crossover import notify_worker as W

T0 = S.T0


def obs(mean, sigma, obs_id, age_min=2.0):
    at = T0 + dt.timedelta(minutes=5)
    return {"delay_mean": mean, "delay_sigma": sigma,
            "observation_id": obs_id, "provenance": "LIVE",
            "confidence": "HIGH",
            "source_observed_at": (at - dt.timedelta(
                minutes=age_min)).isoformat(),
            "fetched_at": at.isoformat()}


def journey():
    return dataclasses.replace(S.journey(), owner_sub="u1")


class FakeSQS:
    def __init__(self):
        self.sent = []

    def send_message(self, QueueUrl, MessageBody):
        self.sent.append(json.loads(MessageBody))
        return {"MessageId": f"m{len(self.sent)}"}


def run(store, by_run, sqs, at=None):
    return E.run_evaluation(
        "J1", store=store, observations=E.DictObservations(by_run),
        sqs=sqs, queue_url="q", now=at or (T0 + dt.timedelta(minutes=5)))


class EvaluatorLoop(unittest.TestCase):
    def test_happy_path_then_watch_one_message(self):
        store, sqs = D.MemoryAppStore(), FakeSQS()
        store.create_journey(journey(), {"registered": True})
        by_run = {"R1": obs(55.0, 10.0, "o1"), "R2": obs(12.0, 5.0, "o2")}
        first = run(store, by_run, sqs)
        self.assertTrue(first["ok"])
        self.assertEqual(first["new_groups"], 0)  # single hit: FINE
        at2 = T0 + dt.timedelta(minutes=10)
        by_run2 = {"R1": obs(55.0, 10.0, "o3"), "R2": obs(12.0, 5.0, "o4")}
        for key in by_run2:
            src = dt.datetime.fromisoformat(by_run2[key]["source_observed_at"])
            by_run2[key]["source_observed_at"] = (
                src + dt.timedelta(minutes=5)).isoformat()
            by_run2[key]["fetched_at"] = at2.isoformat()
        second = E.run_evaluation(
            "J1", store=store, observations=E.DictObservations(by_run2),
            sqs=sqs, queue_url="q", now=at2)
        self.assertTrue(second["ok"])
        self.assertEqual(second["new_groups"], 1)
        self.assertEqual(len(sqs.sent), 1)
        self.assertIn("summary", sqs.sent[0])

    def test_distinct_observations_advance_streak(self):
        est1 = E.estimate_from_stored(
            obs(55.0, 10.0, "o1"), role="TRAIN1", event="ARRIVAL",
            reason="TRAIN1_ARRIVAL_DELAY_UNAVAILABLE")
        est2 = E.estimate_from_stored(
            obs(55.0, 10.0, "o2"), role="TRAIN1", event="ARRIVAL",
            reason="TRAIN1_ARRIVAL_DELAY_UNAVAILABLE")
        self.assertTrue(est1.usable and est2.usable)
        self.assertNotEqual(est1.observation_id, est2.observation_id)
        # Two successive confirming evaluations advance the streak and
        # the second is not a dedup duplicate.
        store, sqs = D.MemoryAppStore(), FakeSQS()
        store.create_journey(journey(), {"registered": True})
        first = run(store, {"R1": obs(55.0, 10.0, "o1"),
                            "R2": obs(12.0, 5.0, "o2")}, sqs)
        at2 = T0 + dt.timedelta(minutes=10)
        by_run2 = {"R1": obs(55.0, 10.0, "o3"),
                   "R2": obs(12.0, 5.0, "o4")}
        for key in by_run2:
            src = dt.datetime.fromisoformat(
                by_run2[key]["source_observed_at"])
            by_run2[key]["source_observed_at"] = (
                src + dt.timedelta(minutes=5)).isoformat()
            by_run2[key]["fetched_at"] = at2.isoformat()
        second = E.run_evaluation(
            "J1", store=store, observations=E.DictObservations(by_run2),
            sqs=sqs, queue_url="q", now=at2)
        self.assertTrue(first["ok"] and second["ok"])
        self.assertFalse(second.get("duplicate", False))
        self.assertEqual(second["new_groups"], 1)

    def test_empty_observation_id_rejected(self):
        bad = dict(obs(55.0, 10.0, "o1"))
        bad["observation_id"] = ""
        est = E.estimate_from_stored(
            bad, role="TRAIN1", event="ARRIVAL",
            reason="TRAIN1_ARRIVAL_DELAY_UNAVAILABLE")
        self.assertFalse(est.usable)
        self.assertIn("empty_observation_id", est.reasons)
        missing = dict(obs(55.0, 10.0, "o1"))
        del missing["observation_id"]
        est2 = E.estimate_from_stored(
            missing, role="TRAIN1", event="ARRIVAL",
            reason="TRAIN1_ARRIVAL_DELAY_UNAVAILABLE")
        self.assertFalse(est2.usable)

    def test_unusable_without_observations(self):
        store, sqs = D.MemoryAppStore(), FakeSQS()
        store.create_journey(journey(), {"registered": True})
        out = run(store, {}, sqs)
        self.assertTrue(out["ok"])
        self.assertFalse(out["usable"])
        # A confidence-only group is queryable, but nobody is paged.
        self.assertEqual(out["messages_sent"], 0)
        self.assertEqual(sqs.sent, [])

    def test_idempotent_rerun_sends_nothing(self):
        store, sqs = D.MemoryAppStore(), FakeSQS()
        store.create_journey(journey(), {"registered": True})
        by_run = {"R1": obs(55.0, 10.0, "o1"), "R2": obs(12.0, 5.0, "o2")}
        run(store, by_run, sqs)
        again = run(store, by_run, sqs)
        self.assertTrue(again.get("duplicate"))
        self.assertEqual(sqs.sent, [])

    def test_version_conflict_sends_nothing(self):
        store, sqs = D.MemoryAppStore(), FakeSQS()
        store.create_journey(journey(), {"registered": True})
        from crossover.api import ConflictError
        real_update = store.update_journey

        def clash(journey, expected_version, last_status):
            raise ConflictError("x")
        store.update_journey = clash
        out = run(store, {"R1": obs(9.0, 8.0, "o1"),
                          "R2": obs(12.0, 5.0, "o2")}, sqs)
        self.assertEqual(out["reason"], "version_conflict")
        self.assertEqual(sqs.sent, [])
        store.update_journey = real_update

    def test_unknown_journey(self):
        out = run(D.MemoryAppStore(), {}, FakeSQS())
        self.assertEqual(out["reason"], "unknown_journey")


class DeliveryContent(unittest.TestCase):
    def _member(self):
        return {"event_id": "E1", "journey_id": "J1",
                "event_kind": "RISK_TRANSITION",
                "presented_tier": "WATCH", "risk_tier": "WATCH",
                "reason_code": "two_consecutive_watch_confirm",
                "confidence": "HIGH"}

    def test_full_summary_message(self):
        summary = {"presented_tier": "WATCH", "p_miss": 0.49,
                   "p_miss_sampling_range": [0.47, 0.51],
                   "calibration": "NOT_CALIBRATED",
                   "train1": {"delay_minutes": 55.0, "provenance": "REPLAY",
                              "age_minutes": 4.0, "usable": True},
                   "train2": {"delay_minutes": 12.0, "provenance": "LIVE",
                              "age_minutes": 4.0, "usable": True},
                   "next_service": {
                       "train_number": "06577",
                       "scheduled_departure_utc":
                           "2026-12-17T04:50:00+00:00"}}
        msg = W.render_group_message({"group_id": "G1"}, [self._member()],
                                     summary)
        body = msg["body"]
        self.assertTrue(body.startswith("Status: WATCH"))
        self.assertIn("0.49", body)
        self.assertIn("0.47-0.51", body)
        self.assertIn("REPLAY, 4 min old", body)
        self.assertIn("Train 2", body)
        self.assertIn("06577", body)
        lowered = body.lower()
        self.assertEqual(lowered.count("calibrat"),
                         lowered.count("not_calibrated"))

    def test_missing_parts_degrade(self):
        msg = W.render_group_message({"group_id": "G1"}, [self._member()],
                                     None)
        self.assertIn("unavailable right now", msg["body"])
        self.assertIn("Next services unavailable", msg["body"])


class TemplateStructure(unittest.TestCase):
    def test_application_template(self):
        # Plain-text structural check: stock yaml cannot parse
        # CloudFormation tags, and SAM may be absent offline.
        with open("infra/aws/application/template.yaml",
                  encoding="utf-8") as handle:
            text = handle.read()
        for name in ("EvaluatorFunction:", "SweepSchedule:",
                     "AlertEmailSubscription:", "ObservationsTable:",
                     "ScheduleState", "RetryPolicy:", "DeadLetterConfig:",
                     "HasAlertEmail", "ap-south-1"):
            self.assertIn(name, text)


if __name__ == "__main__":
    unittest.main()
