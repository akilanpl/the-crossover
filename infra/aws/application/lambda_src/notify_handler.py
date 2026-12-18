"""SQS notification queue -> crossover.notify_worker (Lambda entrypoint).

Each SQS message body carries `group_id` and `journey_id`. Results
are per-record: success deletes the message (returned batch
failures drive only failed records to retry/DLQ). Publishes through
the SNS topic in `NOTIFY_TOPIC_ARN`.
"""
import json
import os

from crossover import dynamo as dynamo_mod
from crossover import notify_worker as worker_mod

TABLE_NAMES = {
    "journeys": os.environ.get("JOURNEYS_TABLE", ""),
    "outbox_events": os.environ.get("EVENTS_TABLE", ""),
    "outbox_groups": os.environ.get("GROUPS_TABLE", ""),
    "outcomes": os.environ.get("OUTCOMES_TABLE", ""),
}
TOPIC_ARN = os.environ.get("NOTIFY_TOPIC_ARN", "")
WORKER_ID = os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "notify-worker")


def lambda_handler(event, context):
    """Process one SQS batch; report only failed records."""
    del context
    import boto3
    resource = boto3.resource("dynamodb")
    tables = {key: resource.Table(name)
              for key, name in TABLE_NAMES.items()}
    store = dynamo_mod.DynamoAppStore(tables)
    sns = boto3.client("sns")
    failures = []
    for record in event.get("Records", []):
        try:
            payload = json.loads(record.get("body", "{}"))
        except ValueError:
            payload = {}
        result = worker_mod.process_record(
            payload, store=store, sns=sns, worker_id=WORKER_ID,
            topic_arn=TOPIC_ARN)
        if result.action == "retry":
            failures.append({"itemIdentifier": record.get("messageId")})
    return {"batchItemFailures": failures}
