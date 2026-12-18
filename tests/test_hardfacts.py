"""Hard-fact acceptance tests (frozen §5 vocabulary and proof rules)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import hardfacts as H
from crossover.identity import PolicyError

T0 = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.timezone.utc)
DAY = dt.date(2026, 12, 17)
T1_RUN = "RAILRADAR|SYN|12243|2026-12-17"
T2_RUN = "RAILRADAR|SYN|12639|2026-12-17"


def fact(**kw):
    params = {"train_role": "TRAIN1",
              "operational_event_type": "CANCELLED",
              "train_run_id": T1_RUN,
              "journey_id": "J1",
              "transfer_station_code": "KPD",
              "source_namespace": "MANUAL_NTES",
              "source_fact_key": "NTES-12243-cancel-20261217",
              "source_observed_at_utc": T0,
              "event_station_code": "KPD",
              "corroborated": True,
              "verification_provenance": "ops-desk-double-check"}
    params.update(kw)
    if "train_run_id" not in kw:
        params["train_run_id"] = (T2_RUN if params["train_role"] == "TRAIN2"
                                  else T1_RUN)
    return H.HardFactEvidence(**params)


def accept_scoped(evidence, **kw):
    params = {"transfer_station_code": "KPD",
              "expected_train1_run_id": T1_RUN,
              "expected_train2_run_id": T2_RUN,
              "expected_service_date": DAY}
    params.update(kw)
    return H.accept(evidence, **params)


class AcceptanceTests(unittest.TestCase):
    def test_cancel_accepts_with_stable_identity(self):
        first = accept_scoped(fact())
        second = accept_scoped(fact())
        self.assertEqual(first.normalized_reason_code,
                         "TRAIN1_CANNOT_REACH_TRANSFER")
        self.assertEqual(first.hard_fact_id, second.hard_fact_id)
        other = accept_scoped(fact(journey_id="J2"))
        self.assertNotEqual(first.hard_fact_id, other.hard_fact_id)

    def test_all_valid_pairs_accept(self):
        cases = [
            ("TRAIN1", "DIVERTED", {"route_serves_transfer": False}),
            ("TRAIN1", "SHORT_TERMINATED_BEFORE_TRANSFER",
             {"termination_station_sequence": 1, "transfer_stop_sequence": 2}),
            ("TRAIN1", "TRANSFER_STOP_SKIPPED", {"event_station_code": "KPD"}),
            ("TRAIN2", "CANCELLED", {}),
            ("TRAIN2", "DIVERTED", {"route_serves_transfer": False}),
            ("TRAIN2", "SHORT_TERMINATED_BEFORE_TRANSFER",
             {"termination_station_sequence": 4, "transfer_stop_sequence": 5}),
            ("TRAIN2", "TRANSFER_STOP_SKIPPED", {"event_station_code": "KPD"}),
            ("TRAIN2", "TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE",
             {"termination_station_sequence": 5, "transfer_stop_sequence": 5,
              "booked_leg_requires_downstream": True}),
            ("TRAIN2", "DEPARTED_TRANSFER_STATION",
             {"actual_departure_at_utc": T0}),
        ]
        for role, event, extra in cases:
            accepted = accept_scoped(
                fact(train_role=role, operational_event_type=event, **extra),
                transfer_stop_sequence=(extra.get("transfer_stop_sequence")
                                        if event != "TRANSFER_STOP_SKIPPED" else 2))
            self.assertTrue(accepted.hard_fact_id, (role, event))

    def test_evidence_id_stable(self):
        accepted = accept_scoped(fact())
        first = H.hard_fact_evidence_id(
            journey_id="J1", fact_id=accepted.hard_fact_id,
            normalized_reason=accepted.normalized_reason_code,
            policy_version="POLICY_V1")
        second = H.hard_fact_evidence_id(
            journey_id="J1", fact_id=accepted.hard_fact_id,
            normalized_reason=accepted.normalized_reason_code,
            policy_version="POLICY_V1")
        self.assertEqual(first, second)


class RejectionTests(unittest.TestCase):
    def test_invalid_pair_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(operational_event_type="TRANSFER_PLATFORM_CHANGED"))

    def test_platform_change_is_never_a_hard_fact(self):
        with self.assertRaises(PolicyError):
            H.validate_pair("TRAIN1", "TRANSFER_PLATFORM_CHANGED")

    def test_unapproved_source_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(source_namespace="RAILRADAR_EXCEPTIONS"))

    def test_uncorroborated_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(corroborated=False))

    def test_missing_key_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(source_fact_key=""))

    def test_wrong_identity_station_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(), transfer_station_code="AJJ")

    def test_diversion_needs_route_proof(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(operational_event_type="DIVERTED"))
        with self.assertRaises(PolicyError):
            accept_scoped(fact(operational_event_type="DIVERTED",
                               route_serves_transfer=True))

    def test_skip_needs_transfer_mark(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(operational_event_type="TRANSFER_STOP_SKIPPED",
                               event_station_code="AJJ"))

    def test_short_termination_must_be_strictly_upstream(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(operational_event_type="SHORT_TERMINATED_BEFORE_TRANSFER",
                               termination_station_sequence=2,
                               transfer_stop_sequence=2),
                          transfer_stop_sequence=2)
        with self.assertRaises(PolicyError):
            accept_scoped(fact(operational_event_type="SHORT_TERMINATED_BEFORE_TRANSFER"))

    def test_terminal_requires_downstream_proof(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(train_role="TRAIN2",
                               operational_event_type="TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE",
                               termination_station_sequence=5,
                               transfer_stop_sequence=5),
                          transfer_stop_sequence=5)

    def test_terminal_wrong_role_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(train_role="TRAIN1",
                               operational_event_type="TERMINATED_AT_TRANSFER_NO_ONWARD_SERVICE",
                               termination_station_sequence=2,
                               transfer_stop_sequence=2,
                               booked_leg_requires_downstream=True),
                          transfer_stop_sequence=2)

    def test_departed_needs_instant(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(operational_event_type="DEPARTED_TRANSFER_STATION",
                               train_role="TRAIN2"))

    def test_departed_wrong_station_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(train_role="TRAIN2",
                               operational_event_type="DEPARTED_TRANSFER_STATION",
                               actual_departure_at_utc=T0,
                               event_station_code="AJJ"))


class ScopeTests(unittest.TestCase):
    """M-1: train-run and service-date scope is fail-closed."""

    def test_wrong_train1_run_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(train_run_id="OTHER-RUN"))

    def test_wrong_train2_run_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(train_role="TRAIN2", train_run_id="OTHER-RUN"))

    def test_missing_expected_run_scope_rejected(self):
        with self.assertRaises(PolicyError):
            H.accept(fact(), transfer_station_code="KPD")

    def test_missing_actual_run_scope_rejected(self):
        with self.assertRaises(PolicyError):
            accept_scoped(fact(train_run_id=""))

    def test_fact_postdating_service_date_rejected(self):
        late = T0 + dt.timedelta(days=2)
        with self.assertRaises(PolicyError):
            accept_scoped(fact(source_observed_at_utc=late))

    def test_advance_notice_same_run_accepted(self):
        early = dt.datetime(2026, 12, 15, 9, 0, tzinfo=dt.timezone.utc)
        accepted = accept_scoped(fact(source_observed_at_utc=early))
        self.assertTrue(accepted.hard_fact_id)

    def test_date_check_skipped_without_journey_service_date(self):
        accepted = H.accept(
            fact(), transfer_station_code="KPD",
            expected_train1_run_id=T1_RUN,
            expected_train2_run_id=T2_RUN)
        self.assertTrue(accepted.hard_fact_id)


if __name__ == "__main__":
    unittest.main()
