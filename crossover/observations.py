"""Observation ingestion: normalize, validate, accept, then apply.

Acceptance (validation + quality assignment) and application (updating
current train state) are separate, independently testable operations. An
older observation never overwrites newer accepted state.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import math

from crossover.domain import (
    STALE_AFTER_MINUTES,
    Clock,
    TrainObservation,
    TrainRun,
    ensure_utc,
    utcnow,
)
from crossover.enums import ObservationQuality, Provenance, TrainState
from crossover.lifecycle import apply_train_status


@dataclasses.dataclass(frozen=True)
class AcceptanceResult:
    accepted: bool
    observation: TrainObservation | None = None
    quality: ObservationQuality = ObservationQuality.REJECTED
    reasons: tuple = ()


@dataclasses.dataclass(frozen=True)
class ApplyResult:
    applied: bool
    outcome: str = ""
    observation_id: str = ""


def _parse_instant(value: object, field: str, reasons: list) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            reasons.append(f"{field}_naive")
            return None
        return value.astimezone(dt.timezone.utc)
    if isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            reasons.append(f"{field}_unparseable")
            return None
        if parsed.tzinfo is None:
            reasons.append(f"{field}_naive")
            return None
        return parsed.astimezone(dt.timezone.utc)
    reasons.append(f"{field}_bad_type")
    return None


def _parse_delay(value: object, reasons: list) -> float | None:
    """A missing delay stays None; zero is never inferred."""
    if value is None:
        return None
    if isinstance(value, bool):
        reasons.append("delay_bad_type")
        return None
    if isinstance(value, (int, float)):
        parsed = float(value)
        if not math.isfinite(parsed):
            reasons.append("delay_non_finite")
            return None
        return parsed
    reasons.append("delay_unparseable")
    return None


def payload_fingerprint(payload: dict) -> str:
    """Stable hash of sanitized observation content (no raw retention)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_observation(raw: dict, *, fetched_at: dt.datetime,
                          clock: Clock | None = None) -> AcceptanceResult:
    """Validate a provider-shaped mapping into a TrainObservation.

    Required: train_run_id, source, provenance, status fields. Optional
    delay/timestamps stay None when absent — zero is never inferred.
    """
    reasons: list = []
    if not isinstance(raw, dict):
        return AcceptanceResult(False, None, ObservationQuality.SCHEMA_INVALID,
                                ("not_a_mapping",))
    train_run_id = raw.get("train_run_id", "")
    source = raw.get("source", "")
    if not train_run_id or not source:
        reasons.append("missing_identity")
    try:
        provenance = Provenance(str(raw.get("provenance", "")))
    except ValueError:
        reasons.append("bad_provenance")
        provenance = None
    status_raw = str(raw.get("status_raw", raw.get("status", "")))
    status_normalized = normalize_status(raw.get("status_normalized"), status_raw)
    try:
        fetched = ensure_utc(fetched_at, "fetched_at")
    except ValueError:
        reasons.append("bad_fetched_at")
        fetched = None
    observed_at = _parse_instant(raw.get("source_observed_at"), "source_observed_at", reasons)
    delay = _parse_delay(raw.get("delay_minutes"), reasons)
    eta = _parse_instant(raw.get("eta_utc", raw.get("eta")), "eta", reasons)
    sequence = raw.get("station_sequence", 0)
    try:
        sequence = int(sequence)
    except (TypeError, ValueError):
        reasons.append("bad_sequence")
        sequence = 0
    if fetched is None or provenance is None:
        return AcceptanceResult(False, None, ObservationQuality.SCHEMA_INVALID,
                                tuple(reasons) or ("invalid_envelope",))
    if reasons and any(r in ("missing_identity",) for r in reasons):
        return AcceptanceResult(False, None, ObservationQuality.MISSING_FIELDS,
                                tuple(reasons))
    quality = ObservationQuality.ACCEPTED
    if reasons:
        quality = ObservationQuality.MISSING_FIELDS
        # Non-structural gaps (unparseable optionals) keep the observation
        # auditable but unusable; structural identity loss rejects it.
        if any(r in ("missing_identity", "bad_provenance", "bad_fetched_at")
               for r in reasons):
            return AcceptanceResult(False, None, quality, tuple(reasons))
    now = (clock.now() if clock is not None else utcnow())
    basis = observed_at if observed_at is not None else fetched
    fallback = observed_at is None
    age_minutes = (now - basis).total_seconds() / 60.0
    if age_minutes > STALE_AFTER_MINUTES:
        quality = ObservationQuality.STALE
    observation = TrainObservation(
        observation_id=str(raw.get("observation_id", "")) or _derive_id(raw, fetched),
        train_run_id=str(train_run_id),
        source=str(source),
        fetched_at=fetched,
        status_normalized=status_normalized,
        provenance=provenance,
        quality=quality,
        source_observed_at=observed_at,
        delay_minutes=delay,
        status_raw=status_raw[:200],
        station_code=str(raw.get("station_code", ""))[:32],
        station_sequence=sequence,
        eta_utc=eta,
        arrival_platform=str(raw.get("arrival_platform", ""))[:32],
        departure_platform=str(raw.get("departure_platform", ""))[:32],
        payload_hash=payload_fingerprint({k: v for k, v in raw.items()
                                          if k != "raw_payload"}),
        source_request_id=str(raw.get("source_request_id", ""))[:200],
        source_timestamp_fallback=fallback,
    )
    return AcceptanceResult(True, observation, quality, tuple(reasons))


def _derive_id(raw: dict, fetched: dt.datetime) -> str:
    seed = "|".join([
        str(raw.get("train_run_id", "")),
        str(raw.get("station_code", "")),
        str(raw.get("source_observed_at", "")),
        fetched.isoformat(),
    ])
    return "obs-" + hashlib.sha256(seed.encode()).hexdigest()[:16]


_KNOWN_STATUSES = {
    "not_started": TrainState.NOT_STARTED,
    "notstarted": TrainState.NOT_STARTED,
    "running": TrainState.RUNNING,
    "delayed": TrainState.DELAYED,
    "cancelled": TrainState.CANCELLED,
    "canceled": TrainState.CANCELLED,
    "diverted": TrainState.DIVERTED,
    "short_terminated": TrainState.SHORT_TERMINATED,
    "shortterminated": TrainState.SHORT_TERMINATED,
    "arrived": TrainState.ARRIVED,
    "departed": TrainState.DEPARTED,
}


def normalize_status(explicit: object, raw: str) -> TrainState:
    """Map a provider status; unfamiliar values stay UNKNOWN, never RUNNING."""
    if explicit is not None:
        try:
            return TrainState(str(explicit))
        except ValueError:
            pass
    key = str(raw or "").strip().lower().replace(" ", "_").replace("-", "_")
    return _KNOWN_STATUSES.get(key, TrainState.UNKNOWN)


def check_implausible(observation: TrainObservation, latest_delay: float | None,
                      *, max_jump_minutes: float) -> bool:
    """Flag an extreme delay jump pending corroboration."""
    if observation.delay_minutes is None or latest_delay is None:
        return False
    return abs(observation.delay_minutes - latest_delay) > max_jump_minutes


def apply_observation(run: TrainRun, observation: TrainObservation,
                      *, clock: Clock | None = None) -> ApplyResult:
    """Apply an accepted observation to current state iff it is newer.

    Older source evidence is recorded as OUT_OF_ORDER and never overwrites
    newer state. Identical evidence is a duplicate no-op.
    """
    now = clock.now() if clock is not None else utcnow()
    if observation.observation_id == run.latest_observation_id and run.latest_observation_id:
        return ApplyResult(False, "duplicate", observation.observation_id)
    new_basis, _ = observation.age_basis_instant()
    old_basis = run.latest_observed_at or run.latest_fetched_at
    if old_basis is not None and new_basis < old_basis:
        return ApplyResult(False, "out_of_order", observation.observation_id)
    if old_basis is not None and new_basis == old_basis:
        return ApplyResult(False, "duplicate", observation.observation_id)
    transition = apply_train_status(run.train_state,
                                    observation.status_normalized,
                                    observation.delay_minutes)
    if transition.changed:
        run.train_state = TrainState(transition.to_state)
    run.latest_observation_id = observation.observation_id
    run.latest_observed_at = observation.source_observed_at
    run.latest_fetched_at = observation.fetched_at
    if observation.delay_minutes is not None:
        run.latest_delay_minutes = observation.delay_minutes
    if observation.station_code:
        run.current_station_code = observation.station_code
    if observation.arrival_platform:
        run.arrival_platform = observation.arrival_platform
    if observation.departure_platform:
        run.departure_platform = observation.departure_platform
    run.source_quality = observation.quality.value
    if observation.provenance in (Provenance.LIVE, Provenance.ESTIMATED):
        run.provider_derived = True
        run.provider_source = observation.source
    run.updated_at = now
    return ApplyResult(True, "applied", observation.observation_id)


def source_age_seconds(observation: TrainObservation,
                       now: dt.datetime) -> tuple[float, str]:
    """Return (age_seconds, basis) using source time or fetch fallback."""
    basis, fallback = observation.age_basis_instant()
    age = (ensure_utc(now, "now") - basis).total_seconds()
    return max(0.0, age), ("FETCHED_AT" if fallback else "SOURCE_OBSERVED_AT")
