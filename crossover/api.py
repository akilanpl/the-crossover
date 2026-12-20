"""HTTP application service over the accepted domain use cases.

Framework-independent handlers: each takes a `Request` (already
authenticated at the gateway; ownership comes from the authorizer's
`sub` claim) plus an `AppStore`, and returns a `Response` with a
stable JSON-safe body. A thin Lambda adapter lives in
`infra/aws/application/lambda_src/api_handler.py` and only translates
API Gateway events into `Request`.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover import outcomes as outcomes_mod
from crossover import registration as registration_mod
from crossover.domain import Journey, ScheduleSnapshot, StationScheduleEntry
from crossover.enums import LifecycleStatus
from crossover.identity import PolicyError


class ApiError(Exception):
    """HTTP-mapped application error."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class ExistsError(Exception):
    """Raised by stores on duplicate create."""


class ConflictError(Exception):
    """Raised by stores on version/condition mismatch."""


@dataclasses.dataclass(frozen=True)
class Request:
    """One authenticated API call."""

    method: str
    path: str
    path_params: dict
    query: dict
    body: dict
    requester_sub: str = ""
    request_id: str = ""
    claims: dict = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Response:
    """Stable API response."""

    status: int
    body: dict


TERMINAL_LIFECYCLE = frozenset({
    LifecycleStatus.MISSED.value, LifecycleStatus.COMPLETED.value,
    LifecycleStatus.CANCELLED.value, LifecycleStatus.INVALID.value})


def _utc(value, name: str) -> dt.datetime:
    if isinstance(value, str):
        try:
            value = dt.datetime.fromisoformat(value)
        except ValueError:
            raise ApiError(400, "invalid_timestamp",
                           f"{name} must be ISO-8601")
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ApiError(400, "invalid_timestamp",
                       f"{name} must be timezone-aware")
    return value.astimezone(dt.timezone.utc)


def _require_sub(request: Request) -> str:
    if not request.requester_sub:
        raise ApiError(401, "unauthenticated",
                       "missing authorizer subject")
    return request.requester_sub


def journey_to_dict(journey: Journey) -> dict:
    """Stable passenger-facing journey shape (no internal objects)."""
    def iso(value):
        return value.isoformat() if value is not None else None

    return {
        "journey_id": journey.journey_id,
        "train1_run_key": journey.train1_run_key,
        "train2_run_key": journey.train2_run_key,
        "transfer_station_code": journey.transfer_station_code,
        "train1_number": journey.train1_number,
        "train2_number": journey.train2_number,
        "service_date": journey.service_date.isoformat()
        if journey.service_date is not None else None,
        "lifecycle_status": journey.lifecycle_status.value,
        "risk_tier": journey.risk_tier.value,
        "presented_tier": journey.presented_tier.value,
        "data_confidence": journey.data_confidence.value,
        "train1_scheduled_arrival": iso(journey.train1_scheduled_arrival),
        "train2_scheduled_departure": iso(
            journey.train2_scheduled_departure),
        "state_version": journey.state_version,
    }


def _snapshot(train_key: str, body: dict, field: str,
              captured_at: dt.datetime) -> ScheduleSnapshot:
    raw = body.get(field)
    if not isinstance(raw, dict):
        raise ApiError(400, "invalid_schedule",
                       f"{field} must be an object")
    entries = []
    for item in raw.get("entries", []):
        if not isinstance(item, dict) or not item.get("station_code"):
            raise ApiError(400, "invalid_schedule",
                           f"{field}.entries must carry station_code")
        try:
            entries.append(StationScheduleEntry(
                station_code=item["station_code"],
                sequence=int(item["sequence"]),
                is_halt=bool(item.get("is_halt", True))))
        except (TypeError, ValueError):
            raise ApiError(400, "invalid_schedule",
                           f"{field}.entries need integer sequence")
    service_date = raw.get("service_date")
    try:
        day = (dt.date.fromisoformat(service_date)
               if isinstance(service_date, str) else service_date)
    except ValueError:
        raise ApiError(400, "invalid_schedule",
                       f"{field}.service_date must be YYYY-MM-DD")
    if not isinstance(day, dt.date):
        raise ApiError(400, "invalid_schedule",
                       f"{field}.service_date is required")
    try:
        return ScheduleSnapshot(
            schedule_snapshot_id=raw.get("schedule_snapshot_id",
                                         f"{train_key}-snap"),
            train_number=raw.get("train_number", ""),
            entries=tuple(entries),
            source_namespace=raw.get("source_namespace", "API"),
            captured_at=captured_at, service_date=day,
            station_timezone=raw.get("station_timezone", "Asia/Kolkata"),
            operator_namespace=raw.get("operator_namespace", "API"))
    except (TypeError, ValueError) as exc:
        raise ApiError(400, "invalid_schedule", str(exc))


def register_journey(request: Request, store) -> Response:
    """POST /v1/journeys — validate, register and persist a journey."""
    sub = _require_sub(request)
    body = request.body or {}
    for field in ("journey_id", "train1_run_key", "train2_run_key",
                  "transfer_station_code"):
        if not body.get(field):
            raise ApiError(400, "invalid_journey",
                           f"{field} is required")
    now = dt.datetime.now(dt.timezone.utc)
    try:
        journey = Journey(
            journey_id=str(body["journey_id"]),
            train1_run_key=str(body["train1_run_key"]),
            train2_run_key=str(body["train2_run_key"]),
            transfer_station_code=str(body["transfer_station_code"]),
            train1_number=str(body.get("train1_number", "")),
            train2_number=str(body.get("train2_number", "")),
            train1_scheduled_arrival=(
                _utc(body["train1_scheduled_arrival"],
                     "train1_scheduled_arrival")
                if body.get("train1_scheduled_arrival") else None),
            train2_scheduled_departure=(
                _utc(body["train2_scheduled_departure"],
                     "train2_scheduled_departure")
                if body.get("train2_scheduled_departure") else None),
            owner_sub=sub)
    except (ValueError, PolicyError) as exc:
        raise ApiError(400, "invalid_journey", str(exc))
    snap1 = _snapshot("train1", body, "train1_schedule", now)
    snap2 = _snapshot("train2", body, "train2_schedule", now)
    try:
        result = registration_mod.register_journey(
            journey, train1_snapshot=snap1, train2_snapshot=snap2,
            transfer_station_code=journey.transfer_station_code,
            boarding_cutoff_seconds=int(
                body.get("boarding_cutoff_seconds", 180)))
    except (ValueError, PolicyError) as exc:
        raise ApiError(400, "invalid_journey", str(exc))
    try:
        stored = store.create_journey(result.journey, {
            "registered": result.registered, "reason": result.reason,
            "train1_snapshot_id": snap1.schedule_snapshot_id,
            "train2_snapshot_id": snap2.schedule_snapshot_id})
    except ExistsError:
        raise ApiError(409, "journey_exists",
                       "journey_id is already registered")
    status = 201 if result.registered else 422
    return Response(status, {
        "journey": journey_to_dict(stored.journey),
        "registered": result.registered, "reason": result.reason})


def _owned_journey(request: Request, store) -> object:
    sub = _require_sub(request)
    journey_id = request.path_params.get("journey_id", "")
    record = store.get_journey(journey_id)
    if record is None or record.journey.owner_sub != sub:
        raise ApiError(404, "journey_not_found", "no such journey")
    return record


def get_journey(request: Request, store) -> Response:
    """GET /v1/journeys/{journey_id}."""
    record = _owned_journey(request, store)
    return Response(200, {
        "journey": journey_to_dict(record.journey),
        "last_status": record.last_status})


def cancel_journey(request: Request, store) -> Response:
    """DELETE /v1/journeys/{journey_id} — safe deactivation."""
    record = _owned_journey(request, store)
    journey = record.journey
    if journey.lifecycle_status.value in TERMINAL_LIFECYCLE:
        raise ApiError(409, "journey_terminal",
                       "terminal journeys cannot be cancelled")
    cancelled = dataclasses.replace(
        journey, lifecycle_status=LifecycleStatus.CANCELLED,
        state_version=journey.state_version + 1,
        updated_at=dt.datetime.now(dt.timezone.utc))
    try:
        stored = store.update_journey(
            cancelled, record.version,
            {**(record.last_status or {}), "cancelled": True})
    except ConflictError:
        raise ApiError(409, "version_conflict",
                       "journey changed; refetch and retry")
    return Response(200, {"journey": journey_to_dict(stored.journey)})


def journey_events(request: Request, store) -> Response:
    """GET /v1/journeys/{journey_id}/events."""
    record = _owned_journey(request, store)
    events, groups = store.list_events(record.journey.journey_id)
    return Response(200, {
        "journey_id": record.journey.journey_id,
        "events": events, "groups": groups})


def submit_outcome(request: Request, store) -> Response:
    """POST /v1/journeys/{journey_id}/outcome."""
    record = _owned_journey(request, store)
    body = request.body or {}
    try:
        outcome = outcomes_mod.ConnectionOutcome(str(body["outcome"]))
    except (KeyError, ValueError):
        raise ApiError(400, "invalid_outcome", "unknown outcome value")
    try:
        recorded = outcomes_mod.record_outcome(
            journey_id=record.journey.journey_id, outcome=outcome,
            actual_train1_arrival_utc=(
                _utc(body["actual_train1_arrival_utc"],
                     "actual_train1_arrival_utc")
                if body.get("actual_train1_arrival_utc") else None),
            actual_train2_departure_utc=(
                _utc(body["actual_train2_departure_utc"],
                     "actual_train2_departure_utc")
                if body.get("actual_train2_departure_utc") else None),
            evidence_source=str(body.get("evidence_source", "")),
            provenance=_provenance(body.get("provenance", "REPLAY")),
            prediction_hashes=tuple(body.get("prediction_hashes", ())))
    except PolicyError as exc:
        raise ApiError(400, "invalid_outcome", str(exc))
    try:
        store.append_outcome(recorded)
    except ExistsError:
        raise ApiError(409, "outcome_exists",
                       "this outcome was already recorded")
    return Response(201, {"outcome_id": recorded.outcome_id,
                          "outcome": recorded.outcome.value})


MANUAL_FACT_SOURCES = frozenset({
    "MANUAL_NTES", "MANUAL_STATION_ANNOUNCEMENT"})
ADMIN_GROUP = "admin"


def _evidence_to_dict(evidence) -> dict:
    raw = dataclasses.asdict(evidence)
    for key, value in list(raw.items()):
        if isinstance(value, dt.datetime):
            raw[key] = value.isoformat()
    return raw


def _evidence_from_dict(raw: dict):
    from crossover import hardfacts as hardfacts_mod
    data = dict(raw)
    for key in ("source_observed_at_utc", "actual_departure_at_utc"):
        if isinstance(data.get(key), str):
            data[key] = _utc(data[key], key)
    return hardfacts_mod.HardFactEvidence(**data)


def submit_hard_fact(request: Request, store) -> Response:
    """POST /v1/journeys/{journey_id}/hard-facts (manual sources only)."""
    from crossover import hardfacts as hardfacts_mod
    record = _owned_journey(request, store)
    journey = record.journey
    body = request.body or {}
    source = str(body.get("source_namespace", ""))
    if source not in MANUAL_FACT_SOURCES:
        raise ApiError(400, "invalid_fact_source",
                       "hard facts accept only MANUAL_NTES or "
                       "MANUAL_STATION_ANNOUNCEMENT")
    if body.get("delay_minutes") is not None and not body.get(
            "operational_event_type"):
        raise ApiError(400, "delay_is_not_a_fact",
                       "a delay value alone can never create a hard fact")
    try:
        candidate = _evidence_from_dict({
            "train_role": str(body.get("train_role", "")),
            "operational_event_type": str(
                body.get("operational_event_type", "")),
            "train_run_id": str(body.get("train_run_id", "")),
            "journey_id": journey.journey_id,
            "transfer_station_code": journey.transfer_station_code,
            "source_namespace": source,
            "source_fact_key": str(body.get("source_fact_key", "")),
            "source_observed_at_utc": body.get("source_observed_at_utc"),
            "event_station_code": str(body.get("event_station_code", "")),
            "termination_station_sequence": body.get(
                "termination_station_sequence"),
            "transfer_stop_sequence": body.get("transfer_stop_sequence"),
            "route_serves_transfer": body.get("route_serves_transfer"),
            "booked_leg_requires_downstream": bool(
                body.get("booked_leg_requires_downstream", False)),
            "actual_departure_at_utc": body.get("actual_departure_at_utc"),
            "corroborated": bool(body.get("corroborated", False)),
            "verification_provenance": str(
                body.get("verification_provenance", "")),
        })
        accepted = hardfacts_mod.accept(
            candidate,
            transfer_station_code=journey.transfer_station_code,
            expected_train1_run_id=journey.train1_run_key,
            expected_train2_run_id=journey.train2_run_key,
            expected_service_date=journey.service_date,
            transfer_stop_sequence=body.get("transfer_stop_sequence"))
    except (ApiError, ValueError, PolicyError, TypeError) as exc:
        raise ApiError(400, "fact_rejected", str(exc))
    pending = list((record.last_status or {}).get("pending_facts", []))
    pending.append(_evidence_to_dict(candidate))
    try:
        store.update_journey(journey, record.version,
                             {**(record.last_status or {}),
                              "pending_facts": pending})
    except ConflictError:
        raise ApiError(409, "version_conflict",
                       "journey changed; refetch and retry")
    return Response(201, {"hard_fact_id": accepted.hard_fact_id,
                          "reason": accepted.normalized_reason_code})


def submit_correction(request: Request, store) -> Response:
    """POST /v1/journeys/{journey_id}/corrections (operator-only)."""
    from crossover import corrections as corrections_mod
    record = _owned_journey(request, store)
    groups = (request.claims or {}).get("cognito:groups", [])
    if ADMIN_GROUP not in (groups if isinstance(groups, list) else []):
        raise ApiError(403, "operator_only",
                       "corrections require the admin group")
    body = request.body or {}
    ledger = corrections_mod.CorrectionLedger()
    for raw in (record.last_status or {}).get("corrections", []):
        data = dict(raw)
        if isinstance(data.get("recorded_at"), str):
            data["recorded_at"] = _utc(data["recorded_at"], "recorded_at")
        entry = corrections_mod.FactCorrection(**data)
        ledger.corrections[entry.hard_fact_id] = entry
    replacement = None
    if body.get("replacement") is not None:
        if not isinstance(body["replacement"], dict):
            raise ApiError(400, "invalid_replacement",
                           "replacement must be an evidence object")
        try:
            replacement = _evidence_from_dict({
                **body["replacement"], "journey_id": record.journey.journey_id,
                "transfer_station_code":
                    record.journey.transfer_station_code})
        except (ValueError, TypeError) as exc:
            raise ApiError(400, "invalid_replacement", str(exc))
    try:
        correction, _ = corrections_mod.submit_correction(
            ledger=ledger, hard_fact_id=str(body.get("hard_fact_id", "")),
            journey_id=record.journey.journey_id,
            action=str(body.get("action", "")),
            operator_id=request.requester_sub,
            reason=str(body.get("reason", "")),
            replacement=replacement, expected_journey=record.journey)
    except PolicyError as exc:
        raise ApiError(400, "correction_rejected", str(exc))
    stored = list((record.last_status or {}).get("corrections", []))
    stored.append(_evidence_to_dict(correction))
    try:
        store.update_journey(record.journey, record.version,
                             {**(record.last_status or {}),
                              "corrections": stored})
    except ConflictError:
        raise ApiError(409, "version_conflict",
                       "journey changed; refetch and retry")
    return Response(201, {"correction_id": correction.correction_id,
                          "action": correction.action})


def _provenance(value: str):
    from crossover.enums import Provenance
    try:
        return Provenance(str(value))
    except ValueError:
        raise ApiError(400, "invalid_outcome", "unknown provenance")


def health(request: Request, probes: dict) -> Response:
    """GET /health — dependency status, never secrets."""
    status = {}
    ok = True
    for name, probe in probes.items():
        try:
            probe()
            status[name] = "ok"
        except Exception as exc:  # noqa: BLE001 — health must not raise
            status[name] = f"error: {type(exc).__name__}"
            ok = False
    return Response(200 if ok else 503,
                    {"ok": ok, "dependencies": status})
