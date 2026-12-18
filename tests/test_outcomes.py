"""Outcome recording tests (frozen Case 16 LOGGED path)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import outcomes as O
from crossover.enums import Provenance
from crossover.identity import PolicyError

T0 = dt.datetime(2026, 12, 17, 2, 0, tzinfo=dt.timezone.utc)
A1 = dt.datetime(2026, 12, 17, 3, 30, tzinfo=dt.timezone.utc)
D2 = dt.datetime(2026, 12, 17, 4, 5, tzinfo=dt.timezone.utc)


def record(**kw):
    params = {"journey_id": "J1", "outcome": O.ConnectionOutcome.CONNECTION_MADE,
              "actual_train1_arrival_utc": A1,
              "actual_train2_departure_utc": D2,
              "evidence_source": "MANUAL_STATION_ANNOUNCEMENT",
              "provenance": Provenance.REPLAY, "recorded_at": T0}
    params.update(kw)
    return O.record_outcome(**params)


class OutcomeRecording(unittest.TestCase):
    def test_made_records_with_actuals(self):
        out = record()
        self.assertEqual(out.outcome, O.ConnectionOutcome.CONNECTION_MADE)
        self.assertEqual(out.actual_train1_arrival_utc, A1)
        self.assertTrue(out.outcome_id)

    def test_missed_records_with_actuals(self):
        out = record(outcome=O.ConnectionOutcome.CONNECTION_MISSED)
        self.assertEqual(out.outcome, O.ConnectionOutcome.CONNECTION_MISSED)

    def test_failure_outcomes_need_no_actuals(self):
        for outcome in (O.ConnectionOutcome.TRAIN1_FAILED,
                        O.ConnectionOutcome.TRAIN2_UNAVAILABLE,
                        O.ConnectionOutcome.UNKNOWN):
            out = record(outcome=outcome,
                         actual_train1_arrival_utc=None,
                         actual_train2_departure_utc=None)
            self.assertEqual(out.outcome, outcome)

    def test_made_without_actuals_rejected(self):
        with self.assertRaises(PolicyError):
            record(actual_train2_departure_utc=None)

    def test_missing_source_rejected(self):
        with self.assertRaises(PolicyError):
            record(evidence_source="")

    def test_naive_actual_rejected(self):
        with self.assertRaises(PolicyError):
            record(actual_train1_arrival_utc=dt.datetime(2026, 12, 17, 3, 30))

    def test_same_inputs_same_id(self):
        self.assertEqual(record().outcome_id, record().outcome_id)

    def test_different_outcome_different_id(self):
        self.assertNotEqual(
            record().outcome_id,
            record(outcome=O.ConnectionOutcome.CONNECTION_MISSED).outcome_id)

    def test_prediction_hashes_join_predictions(self):
        out = record(prediction_hashes=("h1", "h2"))
        self.assertEqual(out.prediction_hashes, ("h1", "h2"))


if __name__ == "__main__":
    unittest.main()
