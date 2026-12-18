#!/usr/bin/env python3
"""Validate the operational-ledger template structure offline.

Checks safe defaults, retention, billing, DLQs, alarms, IAM scope,
scheduler shape and required tags. Not a substitute for `sam validate`
or CloudFormation dry-run once AWS access exists.
"""
import os
import sys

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


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_PATH = (sys.argv[1] if len(sys.argv) > 1
                 else os.path.join(ROOT, "template.yaml"))
with open(TEMPLATE_PATH, encoding="utf-8") as fh:
    template = yaml.load(fh, Loader=_cfn_loader())

failures = []


def check(condition, message):
    if not condition:
        failures.append(message)


params = template["Parameters"]
for name, default in (("CollectorMode", "replay"),
                      ("LiveEnabled", "false"),
                      ("ProviderPersistenceEnabled", "false"),
                      ("ExceptionsEnabled", "false")):
    check(params[name]["Default"] == default, f"{name} default must be {default}")
    check(params[name].get("AllowedValues") == [default],
          f"{name} must not allow other values")

resources = template["Resources"]
for table in ("TrainRunTable", "ObservationTable", "QuotaTable"):
    props = resources[table]["Properties"]
    check(props["BillingMode"] == "PAY_PER_REQUEST", f"{table} must be on-demand")
    check(props["SSESpecification"]["SSEEnabled"] is True, f"{table} encryption")
    check(resources[table].get("DeletionPolicy") == "RetainExceptOnCreate",
          f"{table} RetainExceptOnCreate")
    check(resources[table].get("UpdateReplacePolicy") == "Retain",
          f"{table} UpdateReplacePolicy Retain")
    check(any(t["Key"] == "Project" for t in props["Tags"]), f"{table} tags")

sched = resources["SweeperSchedule"]["Properties"]
check(sched["ScheduleExpression"] == "rate(5 minutes)", "5-minute schedule")
check(sched["ScheduleExpressionTimezone"] == "UTC", "UTC schedule")
check(sched["FlexibleTimeWindow"]["Mode"] == "OFF", "flexible window off")
check("RetryPolicy" not in sched and "DeadLetterConfig" not in sched,
      "no top-level retry/DLQ on schedule")
check(sched["State"] == "ENABLED", "schedule enabled")
target = sched["Target"]
check(target["RetryPolicy"]["MaximumRetryAttempts"] <= 2, "bounded retry")
check(target["RetryPolicy"].get("MaximumEventAgeInSeconds") == 300,
      "bounded event age")
check("DeadLetterConfig" in target, "scheduler DLQ on target")

check(resources["CollectorFunction"].get("Metadata", {}).get("BuildMethod")
      == "makefile", "makefile build stages crossover at import root")
fn = resources["CollectorFunction"]["Properties"]
fn_globals = template.get("Globals", {}).get("Function", {})
memory = fn.get("MemorySize", fn_globals.get("MemorySize"))
timeout = fn.get("Timeout", fn_globals.get("Timeout"))
check(memory is not None and memory <= 128, "small memory")
check(timeout is not None and timeout <= 30, "30s timeout")
check("ReservedConcurrentExecutions" not in fn
      and "ReservedConcurrentExecutions" not in fn_globals,
      "no reserved concurrency (account quota is 10 unreserved)")
runtime = fn.get("Runtime", fn_globals.get("Runtime", ""))
check(isinstance(runtime, str) and runtime.startswith("python3."),
      "python runtime")
env = fn["Environment"]["Variables"]
for key in ("COLLECTOR_MODE", "RAILRADAR_LIVE_ENABLED",
            "PROVIDER_DERIVED_PERSISTENCE_ENABLED", "EXCEPTIONS_ENABLED"):
    check(key in env, f"flag {key} present")

for role in ("SchedulerRole", "CollectorRole"):
    doc = resources[role]["Properties"]["Policies"][0]["PolicyDocument"]
    for stmt in doc["Statement"]:
        actions = stmt["Action"] if isinstance(stmt["Action"], list) else [stmt["Action"]]
        check(not any(a in ("*", "iam:*", "s3:*", "dynamodb:*") for a in actions),
              f"{role} has no wildcard admin actions")
        resource = stmt.get("Resource", "")
        scoped = resource if isinstance(resource, list) else [resource]
        check(all(r != "*" and not str(r).endswith("*")
                  or str(r).endswith("/index/*") for r in scoped),
              f"{role} scoped resources")

for alarm in ("LambdaErrorAlarm", "LambdaThrottleAlarm",
              "SchedulerDLQAlarm", "CollectorDLQAlarm"):
    check(alarm in resources, f"alarm {alarm} present")

logs = resources["CollectorLogGroup"]["Properties"]
check(logs["RetentionInDays"] == 7, "7-day log retention")

text = open(os.path.join(ROOT, "template.yaml"), encoding="utf-8").read()
for banned in ("AdministratorAccess", "PowerUserAccess", "NATGateway",
               "AWS::S3::Bucket", "0.0.0.0/0"):
    check(banned not in text, f"template must not contain {banned}")

if failures:
    print("TEMPLATE VALIDATION FAILED:")
    for failure in failures:
        print(" -", failure)
    sys.exit(1)
print(f"TEMPLATE OK ({len(resources)} resources checked)")
