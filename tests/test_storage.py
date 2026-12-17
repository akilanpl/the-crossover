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


class ProviderDerivedPersistenceTests(unittest.TestCase):
    def _applied_run(self, provenance="LIVE"):
        run = D.TrainRun(run_id=support.run_id())
        raw = support.raw_obs(provenance=provenance)
        result = O.normalize_observation(raw, fetched_at=support.utc(5, 25),
                                         clock=D.FixedClock(support.utc(5, 25)))
        assert result.accepted
        applied = O.apply_observation(run, result.observation,
                                      clock=D.FixedClock(support.utc(5, 26)))
        assert applied.applied
        return run

    def test_live_observation_marks_run_provider_derived(self):
        run = self._applied_run("LIVE")
        self.assertTrue(run.provider_derived)
        self.assertEqual(run.provider_source, "RAILRADAR")

    def test_simulated_observation_leaves_run_non_provider(self):
        run = self._applied_run("SIMULATED")
        self.assertFalse(run.provider_derived)

    def test_provider_derived_flag_sticky(self):
        run = self._applied_run("LIVE")
        later = support.raw_obs(observation_id="obs-2", provenance="SIMULATED",
                                source_observed_at="2026-12-17T05:26:00+00:00")
        result = O.normalize_observation(later, fetched_at=support.utc(5, 27),
                                         clock=D.FixedClock(support.utc(5, 27)))
        assert result.accepted
        O.apply_observation(run, result.observation,
                            clock=D.FixedClock(support.utc(5, 27)))
        self.assertTrue(run.provider_derived)

    def test_ephemeral_memory_allows_provider_derived(self):
        store = S.StoreFactory.in_memory()
        run = self._applied_run("LIVE")
        store.put_run(run)
        self.assertIs(store.get_run(run.key), run)

    def test_dynamo_denies_provider_derived_by_default(self):
        class FakeTable:
            def put_item(self, **kw):
                raise AssertionError("denial must precede any client write")

        store = S.DynamoOperationalStore(FakeTable(), "t")
        with self.assertRaises(S.PolicyDenied):
            store.put_run(self._applied_run("LIVE"))

    def test_dynamo_allows_non_provider_run_by_default(self):
        calls = []

        class FakeTable:
            def put_item(self, **kw):
                calls.append(kw)
                return {}

        store = S.DynamoOperationalStore(FakeTable(), "t")
        store.put_run(self._applied_run("SIMULATED"))
        self.assertEqual(len(calls), 1)

    def test_malformed_grants_still_deny(self):
        now = support.utc(5, 30)
        for grant in (
            S.ProviderDataGrant(),
            S.ProviderDataGrant(grant_id="g-1", scope=("operational_state",)),
            S.ProviderDataGrant(grant_id="g-1", scope=("history",),
                                granted_by="owner", granted_at="2026-12-01"),
            S.ProviderDataGrant(grant_id="g-1", scope=("operational_state",),
                                granted_by="owner", granted_at="2026-12-01",
                                expires_at="2026-12-02T00:00:00+00:00"),
            S.ProviderDataGrant(grant_id="g-1", scope=("operational_state",),
                                granted_by="owner", granted_at="2026-12-01",
                                expires_at="not-an-instant"),
        ):
            policy = S.RetentionPolicy(provider_data_grant=grant)
            with self.assertRaises(S.PolicyDenied):
                policy.check_provider_persistence("operational_state", now)

    def test_missing_grant_denies(self):
        with self.assertRaises(S.PolicyDenied):
            S.RetentionPolicy().check_provider_persistence(
                "operational_state", support.utc(5, 30))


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

    def _marked_dir(self, tmp):
        path = os.path.join(tmp, "good.json")
        with open(path, "w") as handle:
            handle.write('{"provenance": "SIMULATED", "data": []}')
        return S.ReplayFixtureStore(tmp)

    def test_absolute_path_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            store = self._marked_dir(tmp)
            with self.assertRaises(S.PolicyDenied):
                store.load(os.path.join(tmp, "good.json"))

    def test_traversal_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            store = self._marked_dir(tmp)
            sub = os.path.join(tmp, "sub")
            os.mkdir(sub)
            for bad in ("../good.json", "sub/../../good.json",
                        "sub/../../../etc/hostname"):
                with self.assertRaises(S.PolicyDenied):
                    S.ReplayFixtureStore(sub).load(bad)

    def test_symlink_escape_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            outside = os.path.join(tmp, "outside.json")
            with open(outside, "w") as handle:
                handle.write('{"provenance": "SIMULATED", "data": []}')
            root = os.path.join(tmp, "root")
            os.mkdir(root)
            os.symlink(outside, os.path.join(root, "link.json"))
            with self.assertRaises(S.PolicyDenied):
                S.ReplayFixtureStore(root).load("link.json")

    def test_directory_and_missing_rejected(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            store = self._marked_dir(tmp)
            os.mkdir(os.path.join(tmp, "adir"))
            with self.assertRaises(S.PolicyDenied):
                store.load("adir")
            with self.assertRaises(S.PolicyDenied):
                store.load("absent.json")

    def test_valid_nested_fixture_loads(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sub = os.path.join(tmp, "sub")
            os.mkdir(sub)
            path = os.path.join(sub, "good.json")
            with open(path, "w") as handle:
                handle.write('{"provenance": "REPLAY", "data": [1]}')
            payload = S.ReplayFixtureStore(tmp).load("sub/good.json")
            self.assertEqual(payload["data"], [1])


if __name__ == "__main__":
    unittest.main()
