"""Shared monitoring tests: one run, many journeys, exact-once fan-out."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import registry as R


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = R.TrainRunRegistry(clock=D.FixedClock(support.utc(5)))

    def test_same_run_reused_across_journeys(self):
        run_id = support.run_id("90001")
        first = self.registry.get_or_create(run_id)
        second = self.registry.get_or_create(run_id)
        self.assertIs(first, second)
        self.assertTrue(self.registry.attach_journey(run_id.key, "j1"))
        self.assertTrue(self.registry.attach_journey(run_id.key, "j2"))
        self.assertEqual(self.registry.journeys_for(run_id.key), ("j1", "j2"))

    def test_new_run_gets_own_target(self):
        self.registry.get_or_create(support.run_id("90001"))
        self.registry.get_or_create(support.run_id("90002"))
        self.assertEqual(len(self.registry.runs_snapshot()), 2)

    def test_duplicate_registration_idempotent(self):
        run_id = support.run_id("90001")
        self.registry.get_or_create(run_id)
        self.assertTrue(self.registry.attach_journey(run_id.key, "j1"))
        self.assertFalse(self.registry.attach_journey(run_id.key, "j1"))
        self.assertEqual(self.registry.journeys_for(run_id.key), ("j1",))

    def test_unknown_run_rejected(self):
        with self.assertRaises(R.RegistryError):
            self.registry.attach_journey("nope", "j1")

    def test_deactivate_only_when_unused(self):
        run_id = support.run_id("90001")
        self.registry.get_or_create(run_id)
        self.registry.attach_journey(run_id.key, "j1")
        self.assertFalse(self.registry.deactivate_if_unused(run_id.key))
        self.registry.detach_journey(run_id.key, "j1")
        self.assertTrue(self.registry.deactivate_if_unused(run_id.key))

    def test_fanout_evaluates_each_journey_once(self):
        run_id = support.run_id("90001")
        self.registry.get_or_create(run_id)
        self.registry.attach_journey(run_id.key, "j1")
        self.registry.attach_journey(run_id.key, "j2")
        seen = []
        record = lambda j, o: seen.append((j, o))  # noqa: E731
        first = self.registry.notify_observation(run_id.key, "obs-1", record)
        self.assertEqual(first, ("j1", "j2"))
        second = self.registry.notify_observation(run_id.key, "obs-1", record)
        self.assertEqual(second, ())
        self.assertEqual(len(seen), 2)
        third = self.registry.notify_observation(run_id.key, "obs-2", record)
        self.assertEqual(third, ("j1", "j2"))

    def test_deterministic_slots(self):
        key = support.run_id("90001").key
        slot = R.slot_for(key, support.utc(5, 37), 10)
        self.assertEqual(slot, support.utc(5, 30))
        self.assertEqual(R.slot_for(key, support.utc(5, 30), 10), support.utc(5, 30))

    def test_sweeper_reports_due_runs_only(self):
        registry = self.registry
        run_id = support.run_id("90001")
        run = registry.get_or_create(run_id)
        run.next_poll_at = support.utc(5, 0)
        sweeper = R.DueRunSweeper(registry)
        self.assertEqual(sweeper.due_runs(support.utc(5, 0)), (run_id.key,))
        self.assertEqual(sweeper.due_runs(support.utc(4, 59)), ())
        run.active = False
        self.assertEqual(sweeper.due_runs(support.utc(6, 0)), ())


if __name__ == "__main__":
    unittest.main()
