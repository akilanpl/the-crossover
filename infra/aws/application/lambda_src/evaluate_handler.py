"""EventBridge Scheduler -> crossover.evaluator (Lambda entrypoint).

Payload: {"journey_id": "..."}. Returns the evaluator result dict;
a repeat payload with unchanged inputs creates no new group and no
second SQS message (see crossover.evaluator for the contract).
"""
import datetime as dt
import json
import os

from crossover import dynamo as dynamo_mod
from crossover import evaluator as evaluator_mod

TABLE_NAMES = {
    "journeys": os.environ.get("JOURNEYS_TABLE", ""),
    "outbox_events": os.environ.get("EVENTS_TABLE", ""),
    "outbox_groups": os.environ.get("GROUPS_TABLE", ""),
    "outcomes": os.environ.get("OUTCOMES_TABLE", ""),
}
OBSERVATIONS_TABLE = os.environ.get("OBSERVATIONS_TABLE", "")
NOTIFY_QUEUE_URL = os.environ.get("NOTIFY_QUEUE_URL", "")


def lambda_handler(event, context):
    """Evaluate one journey on a scheduler tick."""
    del context
    import boto3
    resource = boto3.resource("dynamodb")
    tables = {key: resource.Table(name)
              for key, name in TABLE_NAMES.items()}
    store = dynamo_mod.DynamoAppStore(tables)
    observations = evaluator_mod.TableObservations(
        resource.Table(OBSERVATIONS_TABLE))
    sqs = boto3.client("sqs")
    journey_id = (event.get("journey_id", "")
                  if isinstance(event, dict) else "")
    if not journey_id:
        return {"ok": False, "reason": "payload_missing_journey_id"}
    result = evaluator_mod.run_evaluation(
        journey_id, store=store, observations=observations, sqs=sqs,
        queue_url=NOTIFY_QUEUE_URL,
        now=dt.datetime.now(dt.timezone.utc))
    return json.loads(json.dumps(result, default=str))
