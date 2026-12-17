"""Lifecycle state-machine tests (offline, frozen semantics)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import lifecycle as L
from crossover.enums import LifecycleStatus, TrainState


def journey(**overrides):
    base = dict(journey_id="j1", train1_run_key="r1", train2_run_key="r2",
                transfer_station_code="KPD")
    base.update(overrides)
    return D.Journey(**base)


class TrainStateTests(unittest.TestCase):
    def test_running_with_delay_reads_delayed(self):
        out = L.apply_train_status(TrainState.RUNNING, TrainState.RUNNING, 12)
        self.assertTrue(out.changed)
        self.assertEqual(out.to_state, "DELAYED")

    def test_running_without_delay_stays_running(self):
        out = L.apply_train_status(TrainState.RUNNING, TrainState.DELAYED, 0)
        self.assertFalse(out.changed)
        self.assertEqual(out.to_state, "RUNNING")

    def test_terminal_states_sticky(self):
        for state in (TrainState.CANCELLED, TrainState.DIVERTED,
                      TrainState.SHORT_TERMINATED):
            out = L.apply_train_status(state, TrainState.RUNNING, 0)
            self.assertFalse(out.changed)
            self.assertEqual(out.reason, "terminal_state_sticky")

    def test_unknown_never_moves(self):
        out = L.apply_train_status(TrainState.RUNNING, TrainState.UNKNOWN, 30)
        self.assertFalse(out.changed)
        self.assertEqual(out.to_state, "RUNNING")

    def test_duplicate_noop(self):
        out = L.apply_train_status(TrainState.RUNNING, TrainState.RUNNING, None)
        self.assertFalse(out.changed)
        self.assertEqual(out.reason, "duplicate")

    def test_stale_evidence_leaves_hard_state(self):
        # A stale feed produces no transition call; a confirmed hard state
        # therefore survives data gaps by construction.
        out = L.apply_train_status(TrainState.DELAYED, TrainState.UNKNOWN, None)
        self.assertFalse(out.changed)
        self.assertEqual(out.to_state, "DELAYED")


class JourneyLifecycleTests(unittest.TestCase):
    def test_valid_registration_activates(self):
        item = journey()
        out = L.activate_journey(item, order_ok=True, buffer_ok=True,
                                 expected_version=0)
        self.assertTrue(out.changed)
        self.assertEqual(item.lifecycle_status, LifecycleStatus.ACTIVE)
        self.assertEqual(item.state_version, 1)

    def test_bad_route_invalidates(self):
        item = journey()
        out = L.activate_journey(item, order_ok=False, buffer_ok=False,
                                 expected_version=0)
        self.assertEqual(item.lifecycle_status, LifecycleStatus.INVALID)

    def test_version_conflict_rejected(self):
        item = journey()
        out = L.activate_journey(item, order_ok=True, buffer_ok=True,
                                 expected_version=7)
        self.assertFalse(out.changed)
        self.assertEqual(out.reason, "version_conflict")
        self.assertEqual(item.lifecycle_status, LifecycleStatus.PENDING_VALIDATION)

    def test_cancel_from_active(self):
        item = journey(lifecycle_status=LifecycleStatus.ACTIVE)
        out = L.cancel_journey(item, expected_version=0)
        self.assertTrue(out.changed)
        self.assertEqual(item.lifecycle_status, LifecycleStatus.CANCELLED)

    def test_terminal_never_reopens(self):
        for state in (LifecycleStatus.MISSED, LifecycleStatus.COMPLETED,
                      LifecycleStatus.CANCELLED, LifecycleStatus.INVALID):
            item = journey(lifecycle_status=state)
            out = L.cancel_journey(item, expected_version=0)
            self.assertFalse(out.changed)
            out = L.record_journey_outcome(item, LifecycleStatus.COMPLETED,
                                           expected_version=0)
            self.assertFalse(out.changed)

    def test_outcome_closes_active(self):
        item = journey(lifecycle_status=LifecycleStatus.ACTIVE)
        out = L.record_journey_outcome(item, LifecycleStatus.MISSED,
                                       expected_version=0)
        self.assertTrue(out.changed)
        self.assertEqual(item.lifecycle_status, LifecycleStatus.MISSED)

    def test_outcome_rejected_before_active(self):
        item = journey()
        out = L.record_journey_outcome(item, LifecycleStatus.MISSED,
                                       expected_version=0)
        self.assertFalse(out.changed)
        self.assertEqual(out.reason, "journey_not_active")


if __name__ == "__main__":
    unittest.main()
