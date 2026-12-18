"""Operational-ledger collector Lambda (replay-safe, live-blocked).

Uses the existing crossover contracts; adds no new domain. All AWS
access goes through injected resource Tables / clients (boto3 imported
lazily so unit tests run offline with fakes). No provider network calls
exist on any path: the live action is refused unless explicitly enabled
AND a fresh provider quota snapshot gates it, and the deployed defaults
disable it.

Environment (safe defaults):
  COLLECTOR_MODE=replay
  RAILRADAR_LIVE_ENABLED=false
  PROVIDER_DERIVED_PERSISTENCE_ENABLED=false
  EXCEPTIONS_ENABLED=false
  POLL_INTERVAL_MINUTES=20
  TRAIN_RUN_TABLE / OBSERVATION_TABLE / QUOTA_TABLE / COLLECTOR_DLQ_URL
"""
from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import json
import math
import os
import time

from crossover import observations as OBS
from crossover.domain import Clock

HANDLER_VERSION = "OPERATIONAL_LEDGER_COLLECTOR_V1"

SYNTHETIC_FIXTURES = {
    "smoke-train-basic": {
        "train_number": "90001",
        "operator_namespace": "SYN",
        "provider_namespace": "RAILRADAR",
        "service_date": "2026-12-17",
        "station_code": "KPD",
        "station_sequence": 42,
        "status_raw": "running",
        "delay_minutes": 5,
        "source_observed_at": "2026-12-17T05:20:00+00:00",
    },
}


class CollectorError(Exception):
    pass


def to_dynamo_value(value):
    """Convert plain Python values for the DynamoDB resource serializer.

    Applied at the persistence boundary only (never to domain models or
    response bodies). Finite floats become Decimal; NaN/inf are rejected;
    ints, bools, strings, None and existing Decimals pass through;
    mappings and sequences convert recursively.
    """
    if value is None or isinstance(value, (bool, int, str, decimal.Decimal)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CollectorError(f"non-finite float cannot be persisted: {value!r}")
        return decimal.Decimal(str(value))
    if isinstance(value, dict):
        return {key: to_dynamo_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_dynamo_value(item) for item in value]
    raise CollectorError(f"unsupported DynamoDB value type: {type(value).__name__}")


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _floor_tick(instant: dt.datetime) -> str:
    floored = instant.replace(second=0, microsecond=0)
    floored -= dt.timedelta(minutes=floored.minute % 5)
    return floored.strftime("%Y%m%dT%H%MZ")


def _run_key(provider: str, operator: str, number: str, service_date: str) -> str:
    return "|".join([provider, operator, str(number), str(service_date)])


def _obs_id(run_key: str, station: str, seq: int, observed_at: str) -> str:
    seed = "|".join([run_key, station, str(seq), observed_at])
    return "obs-" + hashlib.sha256(seed.encode()).hexdigest()[:16]


def _dynamo():
    try:
        import boto3  # type: ignore
    except ImportError as exc:
        raise CollectorError("boto3 is required in the Lambda runtime") from exc
    return boto3


class Collector:
    """Thin adapter over crossover contracts; clients are injectable fakes."""

    def __init__(self, *, train_runs, observations, quota_table,
                 dlq=None, clock: Clock | None = None):
        self._runs = train_runs
        self._obs = observations
        self._quota_table = quota_table
        self._dlq = dlq
        self._clock = clock
        self._provider_calls = 0

    def _now(self) -> dt.datetime:
        return self._clock.now() if self._clock is not None else _utcnow()

    @staticmethod
    def _flag(name: str, default: str = "false") -> bool:
        return os.environ.get(name, default).strip().lower() == "true"

    def _poll_interval(self) -> int:
        try:
            return max(1, int(os.environ.get("POLL_INTERVAL_MINUTES", "20")))
        except ValueError:
            return 20

    def handle(self, event: dict) -> dict:
        started = time.monotonic()
        action = (event or {}).get("action", "sweep")
        metrics: dict = {"handler_version": HANDLER_VERSION, "action": action,
                         "live_calls": 0}
        try:
            if action == "sweep":
                result = self.sweep(event or {}, metrics)
            elif action == "replay":
                result = self.replay(event or {}, metrics)
            elif action == "live":
                result = self.live(event or {}, metrics)
            else:
                raise CollectorError(f"unknown action: {action}")
            metrics.update(result)
            metrics["ok"] = True
        except CollectorError as exc:
            metrics.update({"ok": False, "error": str(exc)})
        metrics["duration_ms"] = int((time.monotonic() - started) * 1000)
        metrics["provider_calls"] = self._provider_calls
        print(json.dumps(metrics))
        return metrics

    # -- sweep ---------------------------------------------------------
    def sweep(self, event: dict, metrics: dict) -> dict:
        now = self._now()
        tick_id = event.get("tick_id") or _floor_tick(now)
        try:
            self._quota_table.put_item(
                Item=to_dynamo_value({"pk": f"TICK#{tick_id}",
                                      "tick_id": tick_id,
                                      "at": now.isoformat()}),
                ConditionExpression="attribute_not_exists(pk)",
            )
        except Exception as exc:
            if type(exc).__name__ in ("ConditionalCheckFailedException",
                                      "ConditionalCheckFailed"):
                return {"tick_id": tick_id, "duplicate_tick": True,
                        "due_runs": 0, "processed": 0}
            raise CollectorError(f"tick marker write failed: {exc}") from exc
        due = self._due_runs(now)
        processed = 0
        skipped_live_blocked = 0
        failures = 0
        for run in due:
            try:
                processed += self._process_due_run(run, now)
            except CollectorError as exc:
                failures += 1
                skipped_live_blocked += 1 if "live" in str(exc).lower() else 0
                self._send_to_dlq(run, str(exc))
        metrics.update({"tick_id": tick_id, "due_runs": len(due),
                        "processed": processed,
                        "skipped_live_blocked": skipped_live_blocked,
                        "failures": failures})
        return {"tick_id": tick_id, "due_runs": len(due)}

    def _due_runs(self, now: dt.datetime) -> list[dict]:
        response = self._runs.query(
            IndexName="DueRunsIndex",
            KeyConditionExpression="gsi1pk = :a AND gsi1sk <= :now",
            ExpressionAttributeValues={":a": "ACTIVE",
                                       ":now": now.isoformat()},
        )
        return response.get("Items", [])

    def _process_due_run(self, run: dict, now: dt.datetime) -> int:
        if self._flag("RAILRADAR_LIVE_ENABLED"):
            raise CollectorError("live poll requested but no verified "
                                 "quota snapshot exists for this session")
        next_poll = (now + dt.timedelta(minutes=self._poll_interval())).isoformat()
        self._runs.update_item(
            Key={"pk": run["pk"]},
            UpdateExpression="SET next_poll_at = :n, gsi1sk = :n, updated_at = :u",
            ExpressionAttributeValues={":n": next_poll, ":u": now.isoformat()},
        )
        return 0

    def _send_to_dlq(self, run: dict, error: str) -> None:
        if self._dlq is None:
            return
        self._dlq.send_message(
            QueueUrl=os.environ.get("COLLECTOR_DLQ_URL", ""),
            MessageBody=json.dumps({"pk": run.get("pk"), "error": error,
                                    "at": self._now().isoformat()}),
        )

    # -- replay --------------------------------------------------------
    def replay(self, event: dict, metrics: dict) -> dict:
        if self._flag("PROVIDER_DERIVED_PERSISTENCE_ENABLED"):
            raise CollectorError("provider persistence flag must stay false "
                                 "in this deployment")
        fixture_id = event.get("fixture_id", "")
        fixture = SYNTHETIC_FIXTURES.get(fixture_id)
        if fixture is None:
            raise CollectorError(f"unknown synthetic fixture: {fixture_id}")
        run_key = _run_key(fixture["provider_namespace"],
                           fixture["operator_namespace"],
                           fixture["train_number"], fixture["service_date"])
        raw = {
            "observation_id": "",
            "train_run_id": run_key,
            "source": fixture["provider_namespace"],
            "provenance": "SIMULATED",
            "status_raw": fixture["status_raw"],
            "source_observed_at": fixture["source_observed_at"],
            "delay_minutes": fixture["delay_minutes"],
            "station_code": fixture["station_code"],
            "station_sequence": fixture["station_sequence"],
        }
        accepted = OBS.normalize_observation(raw, fetched_at=self._now())
        if not accepted.accepted or accepted.observation is None:
            raise CollectorError(f"synthetic fixture rejected: {accepted.reasons}")
        observation = accepted.observation
        if observation.provenance.value != "SIMULATED":
            raise CollectorError("only SIMULATED provenance may be replayed")
        observation_id = _obs_id(run_key, observation.station_code,
                                 observation.station_sequence,
                                 fixture["source_observed_at"])
        now = self._now()
        run_item = {
            "pk": f"RUN#{run_key}",
            "gsi1pk": "ACTIVE",
            "gsi1sk": now.isoformat(),
            "run_key": run_key,
            "active": True,
            "next_poll_at": now.isoformat(),
            "train_state": observation.status_normalized.value,
            "data_class": "synthetic",
            "updated_at": now.isoformat(),
        }
        # Create the run record without overwriting an existing lifecycle.
        try:
            self._runs.put_item(
                Item=to_dynamo_value(run_item),
                ConditionExpression="attribute_not_exists(pk)",
            )
            run_created = True
        except Exception as exc:
            if type(exc).__name__ not in ("ConditionalCheckFailedException",
                                          "ConditionalCheckFailed"):
                raise CollectorError(f"run write failed: {exc}") from exc
            run_created = False
        item = {
            "pk": f"OBS#{observation_id}",
            "gsi1pk": f"TRAIN#{run_key}",
            "gsi1sk": (observation.source_observed_at or observation.fetched_at).isoformat(),
            "observation_id": observation_id,
            "train_run_key": run_key,
            "source_observed_at": (observation.source_observed_at.isoformat()
                                   if observation.source_observed_at else None),
            "fetched_at": observation.fetched_at.isoformat(),
            "station_code": observation.station_code,
            "station_sequence": observation.station_sequence,
            "event": "ARRIVAL",
            "provenance": observation.provenance.value,
            "quality": observation.quality.value,
            "delay_minutes": observation.delay_minutes,
            "payload_hash": observation.payload_hash,
            "data_class": "synthetic",
        }
        try:
            self._obs.put_item(
                Item=to_dynamo_value(item),
                ConditionExpression="attribute_not_exists(pk)",
            )
        except Exception as exc:
            if type(exc).__name__ in ("ConditionalCheckFailedException",
                                      "ConditionalCheckFailed"):
                return {"fixture_id": fixture_id, "duplicate": True,
                        "observation_id": observation_id,
                        "run_created": run_created}
            raise CollectorError(f"observation write failed: {exc}") from exc
        metrics.update({"fixture_id": fixture_id, "observation_id": observation_id,
                        "run_created": run_created})
        return {"fixture_id": fixture_id, "observation_id": observation_id}

    # -- live (blocked) --------------------------------------------------
    def live(self, event: dict, metrics: dict) -> dict:
        if not self._flag("RAILRADAR_LIVE_ENABLED"):
            raise CollectorError("live provider calls are disabled in this "
                                 "deployment (RAILRADAR_LIVE_ENABLED=false)")
        raise CollectorError("no verified provider quota snapshot exists "
                             "for this session; live calls stay blocked")


def lambda_handler(event: dict, context) -> dict:
    session = _dynamo()
    tables = session.resource("dynamodb")
    sqs = session.client("sqs")
    collector = Collector(
        train_runs=tables.Table(os.environ.get("TRAIN_RUN_TABLE", "")),
        observations=tables.Table(os.environ.get("OBSERVATION_TABLE", "")),
        quota_table=tables.Table(os.environ.get("QUOTA_TABLE", "")),
        dlq=sqs)
    return collector.handle(event or {})
