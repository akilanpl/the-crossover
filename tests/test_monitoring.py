"""Shared monitoring tests: one run, many journeys, retryable fan-out."""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import registry as R
from crossover.enums import TrainState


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
        self.assertEqual(first.completed, ("j1", "j2"))
        self.assertEqual(first.failed, ())
        second = self.registry.notify_observation(run_id.key, "obs-1", record)
        self.assertEqual(second.completed, ())
        self.assertEqual(second.skipped, ("j1", "j2"))
        self.assertEqual(len(seen), 2)
        third = self.registry.notify_observation(run_id.key, "obs-2", record)
        self.assertEqual(third.completed, ("j1", "j2"))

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


class FanoutRetryTests(unittest.TestCase):
    def setUp(self):
        self.registry = R.TrainRunRegistry(clock=D.FixedClock(support.utc(5)))

    def _run(self, number="90001"):
        run_id = support.run_id(number)
        self.registry.get_or_create(run_id)
        return run_id

    def test_first_failure_still_attempts_second_journey(self):
        run_id = self._run()
        self.registry.attach_journey(run_id.key, "j1")
        self.registry.attach_journey(run_id.key, "j2")

        def evaluator(journey, obs):
            if journey == "j1":
                raise RuntimeError("boom")
        result = self.registry.notify_observation(run_id.key, "obs-1", evaluator)
        self.assertEqual(result.completed, ("j2",))
        self.assertEqual(result.failed, ("j1",))

    def test_failed_journey_retried_not_suppressed(self):
        run_id = self._run()
        self.registry.attach_journey(run_id.key, "j1")
        calls = []

        def flaky(journey, obs):
            calls.append((journey, obs))
            if len(calls) == 1:
                raise RuntimeError("boom")
        first = self.registry.notify_observation(run_id.key, "obs-1", flaky)
        self.assertEqual(first.failed, ("j1",))
        second = self.registry.notify_observation(run_id.key, "obs-1", flaky)
        self.assertEqual(second.completed, ("j1",))
        self.assertEqual(second.failed, ())
        self.assertEqual(calls, [("j1", "obs-1"), ("j1", "obs-1")])

    def test_partial_work_retried_with_same_identity(self):
        run_id = self._run()
        self.registry.attach_journey(run_id.key, "j1")
        identities = []
        effects = []

        def evaluator(journey, obs):
            identities.append((journey, obs))
            effects.append(journey)  # partial effect before the throw
            if len(identities) == 1:
                raise RuntimeError("crashed after partial work")
        self.registry.notify_observation(run_id.key, "obs-1", evaluator)
        result = self.registry.notify_observation(run_id.key, "obs-1", evaluator)
        self.assertEqual(result.completed, ("j1",))
        self.assertEqual(identities, [("j1", "obs-1"), ("j1", "obs-1")])
        self.assertEqual(effects, ["j1", "j1"])

    def test_completed_journey_never_reevaluated(self):
        run_id = self._run()
        self.registry.attach_journey(run_id.key, "j1")
        seen = []
        self.registry.notify_observation(run_id.key, "obs-1", lambda j, o: seen.append(j))
        again = self.registry.notify_observation(run_id.key, "obs-1", lambda j, o: seen.append(j))
        self.assertEqual(again.completed, ())
        self.assertEqual(again.skipped, ("j1",))
        self.assertEqual(seen, ["j1"])

    def test_concurrent_duplicate_delivery_runs_callback_once(self):
        run_id = self._run()
        self.registry.attach_journey(run_id.key, "j1")
        entered = threading.Barrier(2)
        release = threading.Event()
        calls = []

        def evaluator(journey, obs):
            calls.append(journey)
            entered.wait(timeout=10)
            release.wait(timeout=10)
        results = []
        threads = [threading.Thread(target=lambda: results.append(
            self.registry.notify_observation(run_id.key, "obs-1", evaluator)))
            for _ in range(2)]
        for thread in threads:
            thread.start()
        entered.wait(timeout=10)
        # While the first claim is in flight, a third pass must report pending.
        probe = self.registry.notify_observation(run_id.key, "obs-1", lambda j, o: calls.append("late"))
        self.assertEqual(probe.pending, ("j1",))
        self.assertEqual(probe.completed, ())
        release.set()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(calls, ["j1"])
        self.assertEqual(sorted(r.completed for r in results), [(), ("j1",)])

    def test_concurrent_distinct_journeys_all_complete(self):
        run_id = self._run()
        for index in range(6):
            self.registry.attach_journey(run_id.key, f"j{index}")
        barrier = threading.Barrier(6)
        seen = []
        seen_lock = threading.Lock()

        def evaluator(journey, obs):
            with seen_lock:
                seen.append(journey)
            barrier.wait(timeout=10)
        threads = [threading.Thread(target=self.registry.notify_observation,
                                    args=(run_id.key, f"obs-{index}", evaluator))
                   for index in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        # Six passes (one per observation) each evaluate all six journeys.
        self.assertEqual(len(seen), 36)
        for index in range(6):
            self.assertEqual(seen.count(f"j{index}"), 6)


class ReactivationTests(unittest.TestCase):
    def setUp(self):
        self.registry = R.TrainRunRegistry(clock=D.FixedClock(support.utc(5)))

    def test_reattach_reactivates_and_sweeper_returns_run(self):
        run_id = support.run_id("90001")
        run = self.registry.get_or_create(run_id)
        run.next_poll_at = support.utc(5, 0)
        self.registry.attach_journey(run_id.key, "j1")
        self.registry.detach_journey(run_id.key, "j1")
        self.assertTrue(self.registry.deactivate_if_unused(run_id.key))
        sweeper = R.DueRunSweeper(self.registry)
        self.assertEqual(sweeper.due_runs(support.utc(6, 0)), ())
        self.assertTrue(self.registry.attach_journey(run_id.key, "j2"))
        self.assertTrue(run.active)
        self.assertEqual(sweeper.due_runs(support.utc(6, 0)), (run_id.key,))

    def test_reattach_is_idempotent(self):
        run_id = support.run_id("90001")
        self.registry.get_or_create(run_id)
        self.assertTrue(self.registry.attach_journey(run_id.key, "j1"))
        self.assertFalse(self.registry.attach_journey(run_id.key, "j1"))
        self.assertEqual(self.registry.journeys_for(run_id.key), ("j1",))

    def test_terminal_run_stays_inactive_on_reattach(self):
        run_id = support.run_id("90001")
        run = self.registry.get_or_create(run_id)
        run.train_state = TrainState.CANCELLED
        run.active = False
        self.registry.attach_journey(run_id.key, "j1")
        self.assertFalse(run.active)
        sweeper = R.DueRunSweeper(self.registry)
        self.assertEqual(sweeper.due_runs(support.utc(6, 0)), ())

    def test_detach_last_journey_allows_deactivation(self):
        run_id = support.run_id("90001")
        run = self.registry.get_or_create(run_id)
        run.next_poll_at = support.utc(5, 0)
        self.registry.attach_journey(run_id.key, "j1")
        self.registry.attach_journey(run_id.key, "j2")
        self.registry.detach_journey(run_id.key, "j1")
        self.assertFalse(self.registry.deactivate_if_unused(run_id.key))
        self.registry.detach_journey(run_id.key, "j2")
        self.assertTrue(self.registry.deactivate_if_unused(run_id.key))

    def test_reactivation_keeps_single_monitoring_target(self):
        run_id = support.run_id("90001")
        first = self.registry.get_or_create(run_id)
        self.registry.attach_journey(run_id.key, "j1")
        self.registry.detach_journey(run_id.key, "j1")
        self.registry.deactivate_if_unused(run_id.key)
        self.registry.attach_journey(run_id.key, "j2")
        self.assertIs(self.registry.get_or_create(run_id), first)
        self.assertEqual(len(self.registry.runs_snapshot()), 1)


if __name__ == "__main__":
    unittest.main()
