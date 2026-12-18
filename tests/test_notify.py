"""Notification identity, idempotent store and message tests."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import notify as N

T0 = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.timezone.utc)


def event(kind="RISK_TRANSITION", eid="e1", alert="a1"):
    return N.AlertEvent(
        event_id=N.event_id(event_kind=kind, alert_id=alert),
        event_kind=kind, journey_id="J1", evaluation_id=eid, alert_id=alert,
        risk_tier="WATCH", presented_tier="WATCH", confidence="HIGH",
        reason_code="two_consecutive_watch_confirm", created_at_utc=T0)


class IdentityTests(unittest.TestCase):
    def test_risk_transition_identity(self):
        first = N.risk_transition_id(
            journey_id="J1", from_tier="FINE", to_tier="WATCH",
            trigger_kind=N.TRIGGER_PREDICTION, trigger_id="e1")
        self.assertEqual(first, N.risk_transition_id(
            journey_id="J1", from_tier="FINE", to_tier="WATCH",
            trigger_kind=N.TRIGGER_PREDICTION, trigger_id="e1"))
        # A new triggering evaluation makes re-escalation distinct.
        self.assertNotEqual(first, N.risk_transition_id(
            journey_id="J1", from_tier="FINE", to_tier="WATCH",
            trigger_kind=N.TRIGGER_PREDICTION, trigger_id="e2"))
        # Hard-fact and prediction triggers never collide.
        self.assertNotEqual(first, N.risk_transition_id(
            journey_id="J1", from_tier="FINE", to_tier="WATCH",
            trigger_kind=N.TRIGGER_HARD_FACT, trigger_id="e1"))
        self.assertNotEqual(first, N.risk_transition_id(
            journey_id="J1", from_tier="FINE", to_tier="WATCH",
            trigger_kind=N.TRIGGER_PREDICTION, trigger_id="e1",
            policy_version="OTHER"))

    def test_frozen_formula_golden_vectors(self):
        # Byte-exact pins against the frozen §7 formulas, verified by
        # independent recomputation (length-prefixed SHA-256).
        self.assertEqual(
            N.risk_transition_id(
                journey_id="J1", from_tier="FINE", to_tier="WATCH",
                trigger_kind=N.TRIGGER_PREDICTION, trigger_id="e1"),
            "833177047ac7fe6a7d8d4fa79735c5a42e1f65dac1ab33179d92aca67d55b3c9")
        self.assertEqual(
            N.event_id(event_kind="RISK_TRANSITION", alert_id="a1"),
            "7200d3e5e62f8f05318760af1c8c17b92a26131d6d4c129cf2b2b6573b1cd4bb")
        self.assertEqual(
            N.case9_group_id(journey_id="J1", hard_fact_id="h1"),
            "50e81c3905badb535a4725f705e424477251b84c133304ef777b169b193039a5")
        self.assertEqual(
            N.lifecycle_event_id(
                journey_id="J1", from_lifecycle="ACTIVE",
                to_lifecycle="MISSED", trigger_kind=N.TRIGGER_HARD_FACT,
                trigger_id="h1"),
            "1920bb468561dd0ce4e0c13d7605a337205c5b910bb0c0fcfdab4b96d4bfa3f0")
        self.assertEqual(
            N.confidence_event_id(
                journey_id="J1", from_confidence="HIGH",
                to_confidence="STALE",
                reason_code="confidence_state_transition",
                observation_ids=("o2", "o1")),
            "e5e96af3d1ecdf158f2f68794b03bc70f8cb586df5505741bfa7f8eb10423dd5")
        self.assertEqual(
            N.reminder_event_id(
                journey_id="J1", current_risk_tier="WATCH",
                last_risk_transition_id="t1",
                reminder_due_at_utc="2026-12-17T03:00:00+00:00"),
            "4756119053f8af911e95d4055f316f07446c065140f009874d598cef92a085e5")

    def test_non_risk_identities(self):
        lifecycle = N.lifecycle_event_id(
            journey_id="J1", from_lifecycle="ACTIVE", to_lifecycle="MISSED",
            trigger_kind=N.TRIGGER_HARD_FACT, trigger_id="h1")
        confidence = N.confidence_event_id(
            journey_id="J1", from_confidence="HIGH", to_confidence="STALE",
            reason_code="confidence_state_transition",
            observation_ids=("o2", "o1"))
        reminder = N.reminder_event_id(
            journey_id="J1", current_risk_tier="WATCH",
            last_risk_transition_id="t1",
            reminder_due_at_utc="2026-12-17T03:00:00+00:00")
        self.assertEqual(confidence, N.confidence_event_id(
            journey_id="J1", from_confidence="HIGH", to_confidence="STALE",
            reason_code="confidence_state_transition",
            observation_ids=("o1", "o2")))
        audit = N.event_id(event_kind="HARD_FACT_EVIDENCE", alert_id="x")
        for distinct in (lifecycle, confidence, reminder, audit):
            self.assertNotEqual(
                distinct,
                N.event_id(event_kind="RISK_TRANSITION", alert_id="t9"))
        case9 = N.case9_group_id(journey_id="J1", hard_fact_id="h1")
        self.assertEqual(case9, N.case9_group_id(journey_id="J1",
                                                hard_fact_id="h1"))
        self.assertNotEqual(case9, N.notification_group_id(
            journey_id="J1", evaluation_id="e1", event_ids=("x",)))

    def test_group_identity(self):
        first = N.notification_group_id(
            journey_id="J1", evaluation_id="e1", event_ids=("x", "y"))
        self.assertEqual(first, N.notification_group_id(
            journey_id="J1", evaluation_id="e1", event_ids=("y", "x")))
        self.assertNotEqual(first, N.notification_group_id(
            journey_id="J1", evaluation_id="e1", event_ids=("x",)))


class StoreTests(unittest.TestCase):
    def test_put_event_idempotent(self):
        store = N.InMemoryOutbox()
        first = store.put_event_if_absent(event())
        second = store.put_event_if_absent(event())
        self.assertEqual(first, second)
        self.assertEqual(len(store.events), 1)

    def test_conflicting_event_rejected(self):
        store = N.InMemoryOutbox()
        store.put_event_if_absent(event())
        # Same kind and alert but different payload: identity collision.
        conflicting = N.AlertEvent(
            event_id=N.event_id(event_kind="RISK_TRANSITION", alert_id="a1"),
            event_kind="RISK_TRANSITION", journey_id="OTHER",
            evaluation_id="e1", alert_id="a1",
            risk_tier="WATCH", presented_tier="WATCH", confidence="HIGH",
            reason_code="two_consecutive_watch_confirm", created_at_utc=T0)
        with self.assertRaises(N.DuplicateEvent):
            store.put_event_if_absent(conflicting)

    def test_group_requires_members_and_matches(self):
        store = N.InMemoryOutbox()
        group = N.NotificationGroup(
            group_id=N.notification_group_id(
                journey_id="J1", evaluation_id="e1", event_ids=("missing",)),
            journey_id="J1", evaluation_id="e1", member_event_ids=("missing",))
        with self.assertRaises(N.PolicyError):
            store.put_group_if_absent(group)
        first = store.put_event_if_absent(event(eid="e1", alert="x"))
        second = store.put_event_if_absent(event(eid="e1", alert="y"))
        members = (first.event_id, second.event_id)
        group = N.NotificationGroup(
            group_id=N.notification_group_id(
                journey_id="J1", evaluation_id="e1", event_ids=members),
            journey_id="J1", evaluation_id="e1", member_event_ids=members)
        stored = store.put_group_if_absent(group)
        self.assertEqual(stored, group)
        with self.assertRaises(N.DuplicateEvent):
            store.put_group_if_absent(
                N.NotificationGroup(group_id=stored.group_id, journey_id="J1",
                                    evaluation_id="e1",
                                    member_event_ids=(first.event_id, "other")))

    def test_claim_ack_flow(self):
        store = N.InMemoryOutbox()
        ev = event(eid="e9", alert="x")
        store.put_event_if_absent(ev)
        group = N.NotificationGroup(
            group_id=N.notification_group_id(
                journey_id="J1", evaluation_id="e9", event_ids=(ev.event_id,)),
            journey_id="J1", evaluation_id="e9",
            member_event_ids=(ev.event_id,))
        store.put_group_if_absent(group)
        claimed = store.claim_group(group.group_id, owner="worker-1")
        self.assertEqual(claimed.status, N.GROUP_CLAIMED)
        self.assertEqual(claimed.owner, "worker-1")
        with self.assertRaises(N.VersionConflict):
            store.claim_group(group.group_id, owner="worker-2")
        acked = store.ack_group(group.group_id, owner="worker-1")
        self.assertEqual(acked.status, N.STATUS_PUBLISH_ACCEPTED)
        with self.assertRaises(N.VersionConflict):
            store.ack_group(group.group_id, owner="worker-2")


class MessageTests(unittest.TestCase):
    def test_watch_message_fields(self):
        msg = N.render_message(
            template="WATCH", journey_id="J1", transfer_station_code="KPD",
            presented_tier="WATCH", risk_tier="WATCH", p_miss_raw=0.35,
            calibration_status="NOT_CALIBRATED",
            train1_delay_minutes=9.0, train1_provenance="LIVE",
            train2_delay_minutes=12.0, train2_provenance="ESTIMATED",
            confidence="HIGH", cutoff_seconds=180)
        self.assertIn("uncalibrated", msg["fields"]["p_miss_note"])
        self.assertEqual(msg["fields"]["p_miss_raw"], 0.35)
        self.assertEqual(msg["fields"]["train1_arrival_delay_minutes"], 9.0)
        self.assertEqual(msg["fields"]["train1_evidence_provenance"], "LIVE")
        self.assertEqual(msg["fields"]["train2_evidence_provenance"],
                         "ESTIMATED")
        self.assertNotIn("alternatives", msg["fields"])
        self.assertNotIn("hard_fact_source", msg["fields"])

    def test_zero_miss_bound_only_when_relevant(self):
        with_bound = N.render_message(
            template="FINE", journey_id="J1", transfer_station_code="KPD",
            presented_tier="FINE", risk_tier="FINE", p_miss_raw=0.0,
            calibration_status="NOT_CALIBRATED", zero_miss_bound=0.0015,
            confidence="HIGH")
        self.assertEqual(with_bound["fields"]["zero_miss_upper_bound_95"], 0.0015)
        nonzero = N.render_message(
            template="WATCH", journey_id="J1", transfer_station_code="KPD",
            presented_tier="WATCH", risk_tier="WATCH", p_miss_raw=0.2,
            calibration_status="NOT_CALIBRATED", zero_miss_bound=0.0015,
            confidence="HIGH")
        self.assertNotIn("zero_miss_upper_bound_95", nonzero["fields"])

    def test_hard_fact_message(self):
        msg = N.render_message(
            template="HARD_FACT", journey_id="J1", transfer_station_code="KPD",
            presented_tier="ACT_NOW", risk_tier="ACT_NOW", p_miss_raw=None,
            calibration_status="NOT_CALIBRATED",
            hard_fact_source="MANUAL_NTES",
            hard_fact_time="2026-12-17T02:00:00+00:00",
            confidence="HIGH")
        self.assertEqual(msg["fields"]["hard_fact_source"], "MANUAL_NTES")
        self.assertNotIn("p_miss_raw", msg["fields"])

    def test_templates_cover_all_tiers(self):
        for template in ("FINE", "WATCH", "ACT_NOW", "CLEARED", "NOT_SURE",
                         "HARD_FACT", "MISSED"):
            msg = N.render_message(
                template=template, journey_id="J1",
                transfer_station_code="KPD", presented_tier=template,
                risk_tier="ACT_NOW", p_miss_raw=None,
                calibration_status="NOT_CALIBRATED", confidence="HIGH")
            self.assertTrue(msg["headline"])
            self.assertEqual(msg["fields"]["template"], template)
        with self.assertRaises(N.PolicyError):
            N.render_message(
                template="PUSHY", journey_id="J1",
                transfer_station_code="KPD", presented_tier="FINE",
                risk_tier="FINE", p_miss_raw=None,
                calibration_status="NOT_CALIBRATED", confidence="HIGH")


if __name__ == "__main__":
    unittest.main()
