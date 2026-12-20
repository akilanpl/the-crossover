"""API Gateway HTTP API -> crossover.api handlers (Lambda entrypoint).

The JWT authorizer supplies `sub` in the request context; this
adapter never verifies tokens itself and never logs bodies, tokens
or notification addresses. Returns API Gateway proxy responses.
"""
import json
import os

from crossover import api as api_mod
from crossover import dynamo as dynamo_mod

TABLE_NAMES = {
    "journeys": os.environ.get("JOURNEYS_TABLE", ""),
    "outbox_events": os.environ.get("EVENTS_TABLE", ""),
    "outbox_groups": os.environ.get("GROUPS_TABLE", ""),
    "outcomes": os.environ.get("OUTCOMES_TABLE", ""),
}


def _tables():
    import boto3
    resource = boto3.resource("dynamodb")
    return {key: resource.Table(name)
            for key, name in TABLE_NAMES.items()}


def _request(event):
    ctx = event.get("requestContext", {}).get("authorizer", {}).get(
        "jwt", {}).get("claims", {})
    body = event.get("body") or "{}"
    try:
        parsed = json.loads(body) if isinstance(body, str) else body
    except ValueError:
        parsed = {}
    claims = ctx if isinstance(ctx, dict) else {}
    return api_mod.Request(
        method=event.get("httpMethod", event.get("requestContext", {}).get(
            "http", {}).get("method", "GET")),
        path=event.get("path", event.get("rawPath", "/")),
        path_params=event.get("pathParameters") or {},
        query=event.get("queryStringParameters") or {},
        body=parsed if isinstance(parsed, dict) else {},
        requester_sub=str(ctx.get("sub", "")),
        request_id=event.get("requestContext", {}).get("requestId", ""),
        claims=claims)


def _response(result):
    return {"statusCode": result.status,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps(result.body, default=str)}


def lambda_handler(event, context):
    """Route one API Gateway request to the matching use case."""
    del context
    store = dynamo_mod.DynamoAppStore(_tables())
    request = _request(event)
    method = request.method.upper()
    journey_id = request.path_params.get("journey_id", "")
    try:
        if method == "POST" and request.path == "/v1/journeys":
            result = api_mod.register_journey(request, store)
        elif method == "GET" and journey_id and request.path.endswith(
                "/events"):
            result = api_mod.journey_events(request, store)
        elif method == "GET" and journey_id:
            result = api_mod.get_journey(request, store)
        elif method == "DELETE" and journey_id:
            result = api_mod.cancel_journey(request, store)
        elif method == "POST" and journey_id and request.path.endswith(
                "/outcome"):
            result = api_mod.submit_outcome(request, store)
        elif method == "POST" and journey_id and request.path.endswith(
                "/hard-facts"):
            result = api_mod.submit_hard_fact(request, store)
        elif method == "POST" and journey_id and request.path.endswith(
                "/corrections"):
            result = api_mod.submit_correction(request, store)
        elif method == "GET" and request.path == "/health":
            result = api_mod.health(
                request, {"dynamodb": lambda: _tables()})
        else:
            result = api_mod.Response(
                404, {"error": {"code": "not_found",
                                "message": "unknown route"}})
    except api_mod.ApiError as exc:
        result = api_mod.Response(
            exc.status, {"error": {"code": exc.code,
                                   "message": exc.message}})
    return _response(result)
