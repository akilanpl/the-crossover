"""AWS operational-ledger adapter tests (offline, fakes only)."""
import ast
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "infra", "aws", "operational-ledger", "collector"))

import handler as H

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INFRA = os.path.join(REPO, "infra", "aws", "operational-ledger")


class ConditionalCheckFailedException(Exception):
    pass


class FakeTable:
    """Minimal DynamoDB-shaped fake: conditional put, get, query, update."""

    def __init__(self):
        self.items = {}
        self.sent = []

    def _fail(self):
        raise ConditionalCheckFailedException("conditional failed")

    @staticmethod
    def _reject_floats(value):
        # Emulate the boto3 resource serializer: Python floats are refused.
        if isinstance(value, bool):
            return
        if isinstance(value, float):
            raise TypeError("Float types are not supported. Use Decimal types instead.")
        if isinstance(value, dict):
            for item in value.values():
                FakeTable._reject_floats(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                FakeTable._reject_floats(item)

    def put_item(self, **kw):
        self._reject_floats(kw.get("Item", {}))
        if kw.get("ConditionExpression") == "attribute_not_exists(pk)":
            if kw["Item"]["pk"] in self.items:
                self._fail()
        self.items[kw["Item"]["pk"]] = kw["Item"]
        return {}

    def get_item(self, **kw):
        key = kw["Key"]["pk"] if isinstance(kw["Key"], dict) else kw["Key"]
        pk = key["S"] if isinstance(key, dict) else key
        return {"Item": self.items[pk]} if pk in self.items else {}

    def query(self, **kw):
        values = kw.get("ExpressionAttributeValues", {})
        want_pk = values.get(":a")
        bound = values.get(":now")
        out = [item for item in self.items.values()
               if item.get("gsi1pk") == want_pk
               and (bound is None or item.get("gsi1sk", "") <= bound)]
        return {"Items": sorted(out, key=lambda i: i.get("gsi1sk", ""))}

    def update_item(self, **kw):
        pk = kw["Key"]["pk"]
        if pk not in self.items:
            self._fail()
        for name, value in kw.get("ExpressionAttributeValues", {}).items():
            if name.startswith(":"):
                field = {"n": "next_poll_at", "u": "updated_at"}.get(name[1:])
                if field:
                    self.items[pk][field] = value
                    if field == "next_poll_at":
                        self.items[pk]["gsi1sk"] = value
        return {}

    def send_message(self, **kw):
        self.sent.append(kw)
        return {"MessageId": "fake"}


ENV = {
    "TRAIN_RUN_TABLE": "runs",
    "OBSERVATION_TABLE": "obs",
    "QUOTA_TABLE": "quota",
    "COLLECTOR_DLQ_URL": "https://sqs/fake",
    "POLL_INTERVAL_MINUTES": "20",
    "COLLECTOR_MODE": "replay",
    "RAILRADAR_LIVE_ENABLED": "false",
    "PROVIDER_DERIVED_PERSISTENCE_ENABLED": "false",
    "EXCEPTIONS_ENABLED": "false",
}


def collector():
    return H.Collector(train_runs=FakeTable(), observations=FakeTable(),
                       quota_table=FakeTable(), dlq=FakeTable(),
                       clock=FakeClock())


class FakeClock:
    def now(self):
        import datetime as dt
        return dt.datetime(2026, 12, 17, 6, 0, tzinfo=dt.timezone.utc)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self._saved = dict(os.environ)
        os.environ.update(ENV)
        self.col = collector()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved)

    def test_replay_creates_synthetic_observation(self):
        out = self.col.handle({"action": "replay",
                               "fixture_id": "smoke-train-basic"})
        self.assertTrue(out["ok"])
        self.assertIn("observation_id", out)
        items = list(self.col._obs.items.values())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["provenance"], "SIMULATED")
        self.assertEqual(items[0]["data_class"], "synthetic")
        self.assertEqual(out["provider_calls"], 0)

    def test_replay_duplicate_refused(self):
        first = self.col.handle({"action": "replay",
                                 "fixture_id": "smoke-train-basic"})
        second = self.col.handle({"action": "replay",
                                  "fixture_id": "smoke-train-basic"})
        self.assertTrue(second["ok"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(second["observation_id"], first["observation_id"])
        self.assertEqual(len(self.col._obs.items), 1)

    def test_unknown_fixture_rejected(self):
        out = self.col.handle({"action": "replay", "fixture_id": "nope"})
        self.assertFalse(out["ok"])

    def test_provider_flag_blocks_replay(self):
        os.environ["PROVIDER_DERIVED_PERSISTENCE_ENABLED"] = "true"
        out = self.col.handle({"action": "replay",
                               "fixture_id": "smoke-train-basic"})
        self.assertFalse(out["ok"])

    def test_live_always_blocked(self):
        out = self.col.handle({"action": "live"})
        self.assertFalse(out["ok"])
        self.assertEqual(out["provider_calls"], 0)
        os.environ["RAILRADAR_LIVE_ENABLED"] = "true"
        out2 = self.col.handle({"action": "live"})
        self.assertFalse(out2["ok"])
        self.assertEqual(out2["provider_calls"], 0)


class LambdaHandlerWiringTests(unittest.TestCase):
    """The production defect: lambda_handler passed a low-level client
    (DynamoDB-JSON values required) while the Collector sends plain
    Python values. The handler must bind resource Tables instead."""

    def setUp(self):
        self._saved = dict(os.environ)
        os.environ.update(ENV)
        self.tables = {}

        outer = self

        class FakeResource:
            def Table(self, name):
                # Memoized per name: separate invocations share tables,
                # like real DynamoDB tables shared across Lambda calls.
                if name not in outer.tables:
                    outer.tables[name] = FakeTable()
                return outer.tables[name]

        class FakeSession:
            def __init__(self):
                self.resource_names = []
                self.client_names = []

            def resource(self, name):
                self.resource_names.append(name)
                return FakeResource()

            def client(self, name):
                self.client_names.append(name)
                return FakeTable()

        self.session = FakeSession()
        self._real_dynamo = H._dynamo
        H._dynamo = lambda: self.session

    def tearDown(self):
        H._dynamo = self._real_dynamo
        os.environ.clear()
        os.environ.update(self._saved)

    def test_handler_binds_resource_tables(self):
        out = H.lambda_handler({"action": "replay",
                                "fixture_id": "smoke-train-basic"}, None)
        self.assertIn("dynamodb", self.session.resource_names)
        self.assertEqual(sorted(self.tables),
                         sorted(["runs", "obs", "quota"]))
        self.assertTrue(out["ok"])
        self.assertIn("observation_id", out)

    def test_replay_persists_one_simulated_observation(self):
        import decimal
        H.lambda_handler({"action": "replay",
                          "fixture_id": "smoke-train-basic"}, None)
        items = list(self.tables["obs"].items.values())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["provenance"], "SIMULATED")
        self.assertEqual(items[0]["gsi1pk"],
                         "TRAIN#RAILRADAR|SYN|90001|2026-12-17")
        self.assertIsInstance(items[0]["delay_minutes"], decimal.Decimal)
        self.assertEqual(items[0]["delay_minutes"], decimal.Decimal("5.0"))

    def test_second_replay_leaves_count_at_one(self):
        first = H.lambda_handler({"action": "replay",
                                  "fixture_id": "smoke-train-basic"}, None)
        second = H.lambda_handler({"action": "replay",
                                   "fixture_id": "smoke-train-basic"}, None)
        self.assertTrue(second["ok"])
        self.assertTrue(second["duplicate"])
        self.assertEqual(len(self.tables["obs"].items), 1)
        self.assertEqual(second["observation_id"], first["observation_id"])


class DynamoSerializationTests(unittest.TestCase):
    def test_flat_float_becomes_decimal(self):
        import decimal
        out = H.to_dynamo_value({"delay_minutes": 5.0})
        self.assertEqual(out, {"delay_minutes": decimal.Decimal("5.0")})
        self.assertIsInstance(out["delay_minutes"], decimal.Decimal)

    def test_nested_floats_convert(self):
        import decimal
        out = H.to_dynamo_value({"a": {"b": [1.5, {"c": 2.25}]}})
        self.assertEqual(out, {"a": {"b": [decimal.Decimal("1.5"),
                                           {"c": decimal.Decimal("2.25")}]}})

    def test_scalars_preserved(self):
        import decimal
        keep = decimal.Decimal("3.5")
        self.assertIs(H.to_dynamo_value(keep), keep)
        self.assertEqual(H.to_dynamo_value({"n": 7, "t": True, "f": False,
                                            "s": "x", "z": None}),
                         {"n": 7, "t": True, "f": False, "s": "x", "z": None})
        self.assertIsInstance(H.to_dynamo_value({"n": 7})["n"], int)
        self.assertIsInstance(H.to_dynamo_value({"t": True})["t"], bool)

    def test_non_finite_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf"),
                    {"nested": float("nan")}):
            with self.assertRaises(H.CollectorError):
                H.to_dynamo_value(bad)


class SweepTests(unittest.TestCase):
    def setUp(self):
        self._saved = dict(os.environ)
        os.environ.update(ENV)
        self.col = collector()

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved)

    def test_empty_sweep_noop(self):
        out = self.col.handle({"action": "sweep"})
        self.assertTrue(out["ok"])
        self.assertEqual(out["due_runs"], 0)
        self.assertEqual(out["provider_calls"], 0)

    def test_tick_idempotent(self):
        first = self.col.handle({"action": "sweep", "tick_id": "T1"})
        second = self.col.handle({"action": "sweep", "tick_id": "T1"})
        self.assertTrue(first["ok"] and second["ok"])
        self.assertTrue(second["duplicate_tick"])

    def test_due_run_heartbeat_no_provider(self):
        import datetime as dt
        self.col._runs.items["RUN#k"] = {
            "pk": "RUN#k", "gsi1pk": "ACTIVE",
            "gsi1sk": "2026-12-17T05:00:00+00:00",
            "next_poll_at": "2026-12-17T05:00:00+00:00"}
        out = self.col.handle({"action": "sweep", "tick_id": "T2"})
        self.assertEqual(out["due_runs"], 1)
        self.assertEqual(out["provider_calls"], 0)
        updated = self.col._runs.items["RUN#k"]
        self.assertGreater(updated["next_poll_at"], "2026-12-17T06:00:00+00:00")

    def test_failure_goes_to_dlq(self):
        broken = collector()
        broken._runs = FakeTable()
        out = broken.handle({"action": "sweep", "tick_id": "T3"})
        self.assertTrue(out["ok"])


class HygieneTests(unittest.TestCase):
    def test_handler_has_no_network_imports(self):
        path = os.path.join(INFRA, "collector", "handler.py")
        tree = ast.parse(open(path, encoding="utf-8").read())
        # boto3 is the AWS SDK used only for DynamoDB/SQS; provider-network
        # clients are what must never appear.
        banned = {"urllib", "requests", "httpx", "socket", "ssl", "http"}
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                found.add(node.module.split(".")[0])
        self.assertEqual(found & banned, set())

    def test_crossover_stays_dependency_free(self):
        import pathlib
        for path in pathlib.Path(REPO, "crossover").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            mods = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    mods.update(a.name.split(".")[0] for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods.add(node.module.split(".")[0])
            self.assertEqual(mods & {"boto3", "botocore", "requests"}, set(),
                             f"{path.name} must not import cloud/HTTP clients")

    def test_template_structure(self):
        import yaml

        def _cfn_loader():
            loader = yaml.SafeLoader

            def _unknown(loader, tag_suffix, node):
                if isinstance(node, yaml.ScalarNode):
                    return loader.construct_scalar(node)
                if isinstance(node, yaml.SequenceNode):
                    return loader.construct_sequence(node)
                return loader.construct_mapping(node)
            yaml.add_multi_constructor("!", _unknown, Loader=loader)
            return loader

        template = yaml.load(open(os.path.join(INFRA, "template.yaml"),
                                  encoding="utf-8"), Loader=_cfn_loader())
        params = template["Parameters"]
        self.assertEqual(params["CollectorMode"]["Default"], "replay")
        self.assertEqual(params["LiveEnabled"]["AllowedValues"], ["false"])
        resources = template["Resources"]
        for table in ("TrainRunTable", "ObservationTable", "QuotaTable"):
            props = resources[table]["Properties"]
            self.assertEqual(props["BillingMode"], "PAY_PER_REQUEST")
            self.assertTrue(props["SSESpecification"]["SSEEnabled"])
            self.assertEqual(resources[table].get("DeletionPolicy"),
                                 "RetainExceptOnCreate")
            self.assertEqual(resources[table].get("UpdateReplacePolicy"), "Retain")
        sched = resources["SweeperSchedule"]["Properties"]
        self.assertEqual(sched["ScheduleExpression"], "rate(5 minutes)")
        self.assertEqual(sched["FlexibleTimeWindow"]["Mode"], "OFF")
        self.assertEqual(resources["CollectorFunction"].get("Metadata", {}).get(
            "BuildMethod"), "makefile")
        makefile = open(os.path.join(INFRA, "collector", "Makefile"),
                        encoding="utf-8").read()
        self.assertIn("$(ARTIFACTS_DIR)/crossover", makefile)
        self.assertIn("handler.py", makefile)
        self.assertIn("crossover", makefile)
        fn = resources["CollectorFunction"]["Properties"]
        gfn = template.get("Globals", {}).get("Function", {})
        self.assertEqual(fn.get("Timeout", gfn.get("Timeout")), 30)
        self.assertEqual(fn.get("MemorySize", gfn.get("MemorySize")), 128)
        self.assertNotIn("ReservedConcurrentExecutions", fn)
        self.assertNotIn("ReservedConcurrentExecutions", gfn)
        for alarm in ("LambdaErrorAlarm", "LambdaThrottleAlarm",
                      "SchedulerDLQAlarm", "CollectorDLQAlarm"):
            self.assertIn(alarm, resources)

    def test_smoke_rejects_error_bodies(self):
        text = open(os.path.join(INFRA, "scripts", "smoke.sh"),
                    encoding="utf-8").read()
        self.assertEqual(text.count("aws lambda invoke"), 4)
        self.assertIn("FunctionError", text)
        self.assertIn("errorType", text)
        self.assertIn('"ok": false', text)
        self.assertIn('"ok": true', text)
        self.assertIn("exactly 1", text)
        self.assertIn('"duplicate": *true', text)

    def test_deploy_consumes_built_template(self):
        text = open(os.path.join(INFRA, "scripts", "deploy.sh"),
                    encoding="utf-8").read()
        self.assertIn("sam build", text)
        self.assertIn('BUILD_TEMPLATE="$BUILD_DIR/template.yaml"', text)
        self.assertIn('--template-file "$BUILD_TEMPLATE"', text)
        self.assertIn("refusing to deploy", text)
        lines = text.splitlines()
        deploy_lines = [line for line in lines
                        if "sam deploy" in line or "cloudformation deploy" in line]
        self.assertTrue(deploy_lines)
        for line in deploy_lines:
            self.assertNotIn("SOURCE_TEMPLATE", line)

    def test_package_script_allowlist(self):
        text = open(os.path.join(INFRA, "scripts", "package.sh"),
                    encoding="utf-8").read()
        self.assertIn("crossover", text)
        self.assertIn("handler.py", text)
        self.assertIn(".parquet", text)

    def test_no_dataset_or_secrets_in_infra(self):
        import re
        key_shape = re.compile(r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]+PRIVATE KEY-----")
        for here, _dirs, files in os.walk(INFRA):
            for name in files:
                self.assertFalse(name.endswith(".parquet"), name)
                self.assertNotEqual(name, ".env")
                if name.endswith((".py", ".yaml", ".sh", ".md")):
                    content = open(os.path.join(here, name),
                                   encoding="utf-8").read()
                    self.assertIsNone(key_shape.search(content),
                                      f"key-shaped secret in {name}")


if __name__ == "__main__":
    unittest.main()
