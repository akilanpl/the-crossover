"""Retention-policy storage tests: default-deny enforced (offline)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import observations as O
from crossover import storage as S
from crossover.enums import ReservationState


def accepted_obs(obs_id="obs-1"):
    raw = support.raw_obs(observation_id=obs_id)
    result = O.normalize_observation(raw, fetched_at=support.utc(5, 25),
                                     clock=D.FixedClock(support.utc(5, 25)))
    assert result.accepted
    return result.observation


class DefaultDenyTests(unittest.TestCase):
    def setUp(self):
        self.store = S.StoreFactory.in_memory()

    def test_operational_state_allowed(self):
        run = D.TrainRun(run_id=support.run_id())
        self.store.put_run(run)
        self.assertIs(self.store.get_run(run.key), run)
        self.store.put_observation(accepted_obs())
        self.assertIsNotNone(self.store.get_observation("obs-1"))

    def test_operational_cache_denied_by_default(self):
        with self.assertRaises(S.PolicyDenied):
            self.store.put_cached_payload("k", {"delay": 5})

    def test_history_denied_by_default(self):
        with self.assertRaises(S.PolicyDenied):
            self.store.archive_history("k", {"delay": 5})

    def test_ml_datasets_denied_by_default(self):
        with self.assertRaises(S.PolicyDenied):
            self.store.put_ml_dataset("k", {"x": 1})

    def test_exception_facts_denied_by_default(self):
        with self.assertRaises(S.PolicyDenied):
            self.store.record_exception_fact({"train_role": "TRAIN1"})

    def test_deny_all_blocks_everything(self):
        store = S.StoreFactory.in_memory(S.DENY_ALL)
        with self.assertRaises(S.PolicyDenied):
            store.put_run(D.TrainRun(run_id=support.run_id()))

    def test_raw_body_refused_even_when_allowed(self):
        policy = S.RetentionPolicy(allow_operational_cache=True)
        store = S.StoreFactory.in_memory(policy)
        with self.assertRaises(S.PolicyDenied):
            store.put_cached_payload("k", {"raw_payload": {"a": 1}})
        with self.assertRaises(S.PolicyDenied):
            store.put_cached_payload("k", {"nested": [{"raw_body": "x"}]})
        store.put_cached_payload("k", {"delay": 5})

    def test_facade_immutable(self):
        with self.assertRaises(S.PolicyDenied):
            self.store.runs = {}

    def test_explicit_permission_enables_cache(self):
        policy = S.RetentionPolicy(allow_operational_cache=True)
        store = S.StoreFactory.in_memory(policy)
        store.put_cached_payload("k", {"delay": 5})


class DynamoOperationalTests(unittest.TestCase):
    def test_put_uses_policy_and_records(self):
        calls = []

        class FakeTable:
            def put_item(self, **kw):
                calls.append(kw)
                return {}

            def get_item(self, **kw):
                return {"Item": {"pk": "RUN#x"}}

        store = S.DynamoOperationalStore(FakeTable(), "t")
        run = D.TrainRun(run_id=support.run_id())
        store.put_run(run)
        self.assertTrue(calls[0]["Item"]["pk"].startswith("RUN#"))
        self.assertNotIn("raw_payload", str(calls[0]))
        self.assertEqual(store.get_run("x"), {"pk": "RUN#x"})

    def test_deny_all_blocks_dynamo_writes(self):
        class FakeTable:
            def put_item(self, **kw):
                raise AssertionError("must not reach the client")

        store = S.DynamoOperationalStore(FakeTable(), "t", S.DENY_ALL)
        with self.assertRaises(S.PolicyDenied):
            store.put_run(D.TrainRun(run_id=support.run_id()))


class ReplayStoreTests(unittest.TestCase):
    def test_synthetic_fixture_loads(self):
        store = S.ReplayFixtureStore(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "fixtures", "synthetic"))
        payload = store.load("schedule-corridor.synthetic.json")
        self.assertEqual(len(payload["schedules"]), 3)

    def test_unmarked_fixture_refused(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "evil.json")
            with open(path, "w") as handle:
                handle.write('{"provenance": "LIVE", "data": []}')
            with self.assertRaises(S.PolicyDenied):
                S.ReplayFixtureStore(tmp).load("evil.json")


if __name__ == "__main__":
    unittest.main()
