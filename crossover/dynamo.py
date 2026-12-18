"""Durable application persistence for the deployed path.

`MemoryAppStore` is the offline test double with identical
conditional semantics. `DynamoAppStore` speaks to DynamoDB through
injected table clients (duck-typed `get_item`/`put_item`/
`update_item`/`query`, compatible with DynamoDB table resources) and
encodes every invariant as a DynamoDB condition expression:

- journey create fails when the id already exists;
- journey updates require the exact expected `state_version`;
- outbox events/groups are put-if-absent (idempotent replay);
- group claim requires status PENDING (single claimant wins);
- group ack requires CLAIMED by the same owner;
- outcomes are put-if-absent by `outcome_id`.

Injected clients must surface failed conditions as
`ConditionalCheckFailed` (production wiring translates the service
`ConditionalCheckFailedException` via `is_conditional_failure`).
"""
from __future__ import annotations

import dataclasses

from crossover.api import ConflictError, ExistsError
from crossover.domain import Journey


class ConditionalCheckFailed(Exception):
    """A DynamoDB condition expression evaluated to false."""


def is_conditional_failure(exc: Exception) -> bool:
    """Detect conditional failures across service clients and fakes."""
    if isinstance(exc, ConditionalCheckFailed):
        return True
    if type(exc).__name__ == "ConditionalCheckFailedException":
        return True
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return (response.get("Error", {}).get("Code")
                == "ConditionalCheckFailedException")
    return False


@dataclasses.dataclass
class JourneyRecord:
    """Stored journey plus its latest passenger-facing summary."""

    journey: Journey
    last_status: dict
    version: int = 0


class MemoryAppStore:
    """In-memory store with the same conditional rules as DynamoDB."""

    def __init__(self):
        self.journeys: dict = {}
        self.events: dict = {}
        self.groups: dict = {}
        self.outcomes: dict = {}

    # -- journeys ----------------------------------------------------
    def create_journey(self, journey: Journey, last_status: dict):
        if journey.journey_id in self.journeys:
            raise ExistsError(journey.journey_id)
        record = JourneyRecord(journey=journey,
                               last_status=dict(last_status), version=0)
        self.journeys[journey.journey_id] = record
        self.events.setdefault(journey.journey_id, [])
        self.groups.setdefault(journey.journey_id, [])
        return record

    def get_journey(self, journey_id: str):
        return self.journeys.get(journey_id)

    def update_journey(self, journey: Journey, expected_version: int,
                       last_status: dict):
        record = self.journeys.get(journey.journey_id)
        if record is None or record.version != expected_version:
            raise ConflictError(journey.journey_id)
        updated = JourneyRecord(journey=journey,
                                last_status=dict(last_status),
                                version=expected_version + 1)
        self.journeys[journey.journey_id] = updated
        return updated

    # -- outbox ------------------------------------------------------
    def put_event_if_absent(self, journey_id: str, event: dict):
        known = self.events.setdefault(journey_id, [])
        if all(item["event_id"] != event["event_id"] for item in known):
            known.append(dict(event))
        return event["event_id"]

    def put_group_if_absent(self, journey_id: str, group: dict):
        known = self.groups.setdefault(journey_id, [])
        for item in known:
            if item["group_id"] == group["group_id"]:
                return item
        stored = {**group, "status": "PENDING"}
        known.append(stored)
        return stored

    def claim_group(self, journey_id: str, group_id: str, owner: str):
        for item in self.groups.get(journey_id, []):
            if item["group_id"] == group_id:
                if item["status"] != "PENDING":
                    raise ConflictError(group_id)
                item["status"] = "CLAIMED"
                item["owner"] = owner
                return item
        raise ConflictError(group_id)

    def ack_group(self, journey_id: str, group_id: str, owner: str,
                  status: str):
        for item in self.groups.get(journey_id, []):
            if item["group_id"] == group_id:
                if item.get("owner") != owner or \
                        item["status"] != "CLAIMED":
                    raise ConflictError(group_id)
                item["status"] = status
                return item
        raise ConflictError(group_id)

    def list_events(self, journey_id: str):
        return (list(self.events.get(journey_id, [])),
                list(self.groups.get(journey_id, [])))

    # -- outcomes ----------------------------------------------------
    def append_outcome(self, outcome):
        if outcome.outcome_id in self.outcomes:
            raise ExistsError(outcome.outcome_id)
        self.outcomes[outcome.outcome_id] = outcome
        return outcome


class DynamoAppStore:
    """DynamoDB-backed store issuing real conditional writes."""

    JOURNEY_NOT_EXISTS = "attribute_not_exists(journey_id)"
    VERSION_MATCH = "state_version = :expected"
    EVENT_NOT_EXISTS = "attribute_not_exists(event_id)"
    GROUP_NOT_EXISTS = "attribute_not_exists(group_id)"
    GROUP_PENDING = "claim_status = :pending"
    GROUP_CLAIMED_BY = "claim_status = :claimed AND claim_owner = :owner"
    OUTCOME_NOT_EXISTS = "attribute_not_exists(outcome_id)"

    def __init__(self, tables: dict):
        self.tables = tables

    # -- serialization ----------------------------------------------
    @staticmethod
    def journey_from_item(item: dict) -> JourneyRecord:
        import datetime as dt
        from crossover.enums import (CautionLevel, DataConfidence,
                                     Familiarity, LifecycleStatus,
                                     PresentedTier, RiskTier)
        journey = Journey(
            journey_id=item["journey_id"],
            train1_run_key=item.get("train1_run_key", ""),
            train2_run_key=item.get("train2_run_key", ""),
            transfer_station_code=item.get("transfer_station_code", ""),
            lifecycle_status=LifecycleStatus(
                item.get("lifecycle_status", "PENDING_VALIDATION")),
            risk_tier=RiskTier(item.get("risk_tier", "FINE")),
            presented_tier=PresentedTier(
                item.get("presented_tier", "FINE")),
            data_confidence=DataConfidence(
                item.get("data_confidence", "UNAVAILABLE")),
            train1_number=item.get("train1_number", ""),
            train2_number=item.get("train2_number", ""),
            familiarity=Familiarity(
                item.get("familiarity", "OCCASIONAL")),
            caution_level=CautionLevel(
                item.get("caution_level", "BALANCED")),
            boarding_cutoff_seconds=int(
                item.get("boarding_cutoff_seconds", 180)),
            notification_endpoint_ref=item.get(
                "notification_endpoint_ref", ""),
            owner_sub=item.get("owner_sub", ""),
            train1_scheduled_arrival=(
                dt.datetime.fromisoformat(
                    item["train1_scheduled_arrival"])
                if item.get("train1_scheduled_arrival") else None),
            train2_scheduled_departure=(
                dt.datetime.fromisoformat(
                    item["train2_scheduled_departure"])
                if item.get("train2_scheduled_departure") else None))
        return JourneyRecord(journey=journey,
                             last_status=dict(
                                 item.get("last_status", {})),
                             version=int(item.get("state_version", 0)))

    @staticmethod
    def journey_to_item(record: JourneyRecord) -> dict:
        journey = record.journey
        return {
            "journey_id": journey.journey_id,
            "owner_sub": journey.owner_sub,
            "state_version": record.version,
            "lifecycle_status": journey.lifecycle_status.value,
            "risk_tier": journey.risk_tier.value,
            "presented_tier": journey.presented_tier.value,
            "data_confidence": journey.data_confidence.value,
            "train1_run_key": journey.train1_run_key,
            "train2_run_key": journey.train2_run_key,
            "transfer_station_code": journey.transfer_station_code,
            "train1_number": journey.train1_number,
            "train2_number": journey.train2_number,
            "familiarity": journey.familiarity.value,
            "caution_level": journey.caution_level.value,
            "boarding_cutoff_seconds": journey.boarding_cutoff_seconds,
            "notification_endpoint_ref":
                journey.notification_endpoint_ref,
            "train1_scheduled_arrival":
                journey.train1_scheduled_arrival.isoformat()
                if journey.train1_scheduled_arrival else None,
            "train2_scheduled_departure":
                journey.train2_scheduled_departure.isoformat()
                if journey.train2_scheduled_departure else None,
            "last_status": record.last_status,
        }

    # -- journeys ----------------------------------------------------
    def create_journey(self, journey: Journey, last_status: dict):
        record = JourneyRecord(journey=journey,
                               last_status=dict(last_status), version=0)
        try:
            self.tables["journeys"].put_item(
                Item=self.journey_to_item(record),
                ConditionExpression=self.JOURNEY_NOT_EXISTS)
        except Exception as exc:  # noqa: BLE001 — translated below
            if is_conditional_failure(exc):
                raise ExistsError(journey.journey_id)
            raise
        return record

    def get_journey(self, journey_id: str):
        response = self.tables["journeys"].get_item(
            Key={"journey_id": journey_id})
        item = response.get("Item")
        return self.journey_from_item(item) if item else None

    def update_journey(self, journey: Journey, expected_version: int,
                       last_status: dict):
        record = JourneyRecord(journey=journey,
                               last_status=dict(last_status),
                               version=expected_version + 1)
        try:
            self.tables["journeys"].put_item(
                Item=self.journey_to_item(record),
                ConditionExpression=self.VERSION_MATCH,
                ExpressionAttributeValues={
                    ":expected": expected_version})
        except Exception as exc:  # noqa: BLE001 — translated below
            if is_conditional_failure(exc):
                raise ConflictError(journey.journey_id)
            raise
        return record

    # -- outbox ------------------------------------------------------
    def put_event_if_absent(self, journey_id: str, event: dict):
        try:
            self.tables["outbox_events"].put_item(
                Item={**dict(event), "journey_id": journey_id},
                ConditionExpression=self.EVENT_NOT_EXISTS)
        except Exception as exc:  # noqa: BLE001 — translated below
            if is_conditional_failure(exc):
                return event["event_id"]
            raise
        return event["event_id"]

    def put_group_if_absent(self, journey_id: str, group: dict):
        item = {"claim_status": "PENDING", "journey_id": journey_id,
                **group}
        try:
            self.tables["outbox_groups"].put_item(
                Item=item, ConditionExpression=self.GROUP_NOT_EXISTS)
        except Exception as exc:  # noqa: BLE001 — translated below
            if is_conditional_failure(exc):
                response = self.tables["outbox_groups"].get_item(
                    Key={"group_id": group["group_id"]})
                return response.get("Item", item)
            raise
        return item

    def claim_group(self, journey_id: str, group_id: str, owner: str):
        try:
            response = self.tables["outbox_groups"].update_item(
                Key={"group_id": group_id},
                UpdateExpression="SET claim_status = :claimed, "
                                 "claim_owner = :owner",
                ConditionExpression=self.GROUP_PENDING,
                ExpressionAttributeValues={":pending": "PENDING",
                                           ":claimed": "CLAIMED",
                                           ":owner": owner},
                ReturnValues="ALL_NEW")
        except Exception as exc:  # noqa: BLE001 — translated below
            if is_conditional_failure(exc):
                raise ConflictError(group_id)
            raise
        return response.get("Attributes", {})

    def ack_group(self, journey_id: str, group_id: str, owner: str,
                  status: str):
        try:
            response = self.tables["outbox_groups"].update_item(
                Key={"group_id": group_id},
                UpdateExpression="SET claim_status = :status",
                ConditionExpression=self.GROUP_CLAIMED_BY,
                ExpressionAttributeValues={":claimed": "CLAIMED",
                                           ":owner": owner,
                                           ":status": status},
                ReturnValues="ALL_NEW")
        except Exception as exc:  # noqa: BLE001 — translated below
            if is_conditional_failure(exc):
                raise ConflictError(group_id)
            raise
        return response.get("Attributes", {})

    def list_events(self, journey_id: str):
        events = self.tables["outbox_events"].query(
            KeyConditionExpression="journey_id = :j",
            ExpressionAttributeValues={":j": journey_id}).get("Items", [])
        groups = self.tables["outbox_groups"].query(
            KeyConditionExpression="journey_id = :j",
            ExpressionAttributeValues={":j": journey_id}).get("Items", [])
        return (events, groups)

    # -- outcomes ----------------------------------------------------
    def append_outcome(self, outcome):
        from crossover import outcomes as outcomes_mod
        item = {
            "outcome_id": outcome.outcome_id,
            "journey_id": outcome.journey_id,
            "outcome": outcome.outcome.value,
            "evidence_source": outcome.evidence_source,
            "provenance": outcome.provenance.value,
            "prediction_hashes": list(outcome.prediction_hashes),
            "recorded_at": outcome.recorded_at.isoformat()
            if outcome.recorded_at else None,
        }
        if outcome.actual_train1_arrival_utc is not None:
            item["actual_train1_arrival_utc"] = \
                outcome.actual_train1_arrival_utc.isoformat()
        if outcome.actual_train2_departure_utc is not None:
            item["actual_train2_departure_utc"] = \
                outcome.actual_train2_departure_utc.isoformat()
        try:
            self.tables["outcomes"].put_item(
                Item=item, ConditionExpression=self.OUTCOME_NOT_EXISTS)
        except Exception as exc:  # noqa: BLE001 — translated below
            if is_conditional_failure(exc):
                raise ExistsError(outcome.outcome_id)
            raise
        return outcome
