"""Deterministic alert-policy engine (Phase 5).

Implements the frozen v0.8 alert policy (docs/specification/alert-policy.md)
as a pure domain function: previous journey + policy state, one distinct
evaluation, accepted hard-fact evidence and versioned configuration in;
deterministic decision out.

Kept separate, never collapsed:

- Journey lifecycle (ACTIVE / MISSED / terminal states).
- Risk tier (FINE / WATCH / ACT_NOW / CLEARED).
- Data confidence (HIGH / DEGRADED / STALE / UNAVAILABLE).
- Presented tier (risk tier, or the NOT_SURE overlay).

Two consecutive distinct usable evaluations confirm entry and recovery.
Accepted hard facts bypass confirmation. Cooldown suppresses repeat
same-tier notifications only. REPLAY/SIMULATED evidence is honoured only
in explicitly designated replay mode. Calibration is never claimed:
`p_miss_used` is the raw Phase 4 estimate with status NOT_CALIBRATED.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import math

from crossover import config as config_mod
from crossover import risk as risk_mod
from crossover.domain import Journey, ensure_utc, utcnow
from crossover.enums import (
    TERMINAL_LIFECYCLE_STATES,
    CautionLevel,
    DataConfidence,
    LifecycleStatus,
    PresentedTier,
    Provenance,
    RiskTier,
)
from crossover.identity import (
    IDENTITY_SCHEMA_VERSION,
    POLICY_VERSION,
    PolicyError,
    encode_canonical,
    sha256_hex,
)

SAMPLE_VALIDITY_RULE_VERSION = "MONTE_CARLO_SAMPLE_VALIDITY_V1"
EVALUATION_ID_TAG = "EVAL"

CALIBRATION_NOT_CALIBRATED = "NOT_CALIBRATED"

EVIDENCE_LIVE = "LIVE_OBSERVATION"
EVIDENCE_L3 = "L3_FORECAST"
EVIDENCE_PRIOR = "VALIDATED_PRIOR"
EVIDENCE_UNAVAILABLE = "UNAVAILABLE"

QUALITY_BAD = frozenset({"IMPLAUSIBLE", "REJECTED", "SCHEMA_INVALID",
                          "MISSING_FIELDS", "OUT_OF_ORDER"})

REASON_DUPLICATE_EVALUATION = "duplicate_evaluation_noop"


def evaluation_id(*, journey_id: str, train1_ref: str, train2_ref: str,
                  schedule_snapshot_id: str, transfer_profile_version: str,
                  model_version: str, policy_version: str = POLICY_VERSION) -> str:
    """Frozen alert-policy §3 evaluation identity."""
    return sha256_hex(encode_canonical(
        EVALUATION_ID_TAG, IDENTITY_SCHEMA_VERSION, journey_id,
        train1_ref, train2_ref, schedule_snapshot_id,
        transfer_profile_version, model_version, policy_version))


@dataclasses.dataclass(frozen=True)
class PolicyConfig:
    """Immutable policy bundle. Any decision-driving change needs a new version."""

    version: str = POLICY_VERSION
    watch_thresholds: dict = dataclasses.field(default_factory=lambda: {
        CautionLevel.CAUTIOUS.value: config_mod.WATCH_THRESHOLD_CAUTIOUS,
        CautionLevel.BALANCED.value: config_mod.WATCH_THRESHOLD_BALANCED,
        CautionLevel.RELAXED.value: config_mod.WATCH_THRESHOLD_RELAXED})
    act_thresholds: dict = dataclasses.field(default_factory=lambda: {
        CautionLevel.CAUTIOUS.value: config_mod.ACT_NOW_THRESHOLD_CAUTIOUS,
        CautionLevel.BALANCED.value: config_mod.ACT_NOW_THRESHOLD_BALANCED,
        CautionLevel.RELAXED.value: config_mod.ACT_NOW_THRESHOLD_RELAXED})
    clear_threshold: float = config_mod.CLEAR_THRESHOLD
    confirmation_count: int = config_mod.CONFIRMATION_EVALUATIONS
    cooldown_seconds: int = config_mod.ALERT_COOLDOWN_SECONDS
    stale_after_minutes: int = config_mod.STALE_AFTER_MINUTES
    high_freshness_minutes: int = config_mod.HIGH_FRESHNESS_MINUTES
    thin_buffer_seconds: int = config_mod.THIN_BUFFER_SECONDS
    transfer_fallback_p90_seconds: int = config_mod.TRANSFER_FALLBACK_P90_SECONDS
    min_valid_samples: int = risk_mod.MIN_VALID_MONTE_CARLO_SAMPLES
    nominal_samples: int = risk_mod.MONTE_CARLO_SAMPLES
    # Empty by default: the frozen catalogue authorizes no Train 1
    # prior substitution in the MVP (Cases 10/12 + boundary
    # subfixtures). The mechanism is retained for a future policy
    # version, which must explicitly allowlist its methods.
    allowed_train1_prior_methods: tuple = ()
    implausible_jump_minutes: float = config_mod.IMPLAUSIBLE_JUMP_MINUTES
    corroboration_tolerance_minutes: float = 15.0
    enable_data_gap_notification: bool = True

    def watch_for(self, caution: str) -> float:
        try:
            return float(self.watch_thresholds[caution])
        except KeyError as exc:
            raise PolicyError(f"unknown caution level {caution!r}") from exc

    def act_for(self, caution: str) -> float:
        try:
            return float(self.act_thresholds[caution])
        except KeyError as exc:
            raise PolicyError(f"unknown caution level {caution!r}") from exc

    def config_hash(self) -> str:
        payload = {
            "version": self.version,
            "watch": dict(sorted(self.watch_thresholds.items())),
            "act": dict(sorted(self.act_thresholds.items())),
            "clear": self.clear_threshold,
            "confirmation": self.confirmation_count,
            "cooldown_s": self.cooldown_seconds,
            "stale_min": self.stale_after_minutes,
            "high_min": self.high_freshness_minutes,
            "thin_s": self.thin_buffer_seconds,
            "fallback_p90_s": self.transfer_fallback_p90_seconds,
            "min_valid": self.min_valid_samples,
            "nominal": self.nominal_samples,
            "t1_prior_methods": list(self.allowed_train1_prior_methods),
            "jump_min": self.implausible_jump_minutes,
            "corr_tol_min": self.corroboration_tolerance_minutes,
            "gap_notify": self.enable_data_gap_notification,
        }
        import json
        return sha256_hex(json.dumps(
            payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))


@dataclasses.dataclass(frozen=True)
class TrainEvidence:
    """One train's evidence descriptor for a single policy evaluation.

    The caller (use-case adapter) selects and scopes this from Phase 2/3
    outputs. `delay_median_minutes` is the usable transfer-event median
    (q50 when present, else the mean); `stale_median_minutes` carries an
    accepted-but-stale median usable ONLY for the Not Sure slack
    fallback, never for probability. Either may be None.
    """

    evidence_kind: str
    quality: str
    provenance: str
    role: str
    event: str
    scope_ok: bool
    observation_id: str = ""
    prior_id: str = ""
    delay_mean_minutes: float | None = None
    delay_median_minutes: float | None = None
    delay_sigma_minutes: float | None = None
    source_observed_at: dt.datetime | None = None
    fetched_at: dt.datetime | None = None
    quarantined: bool = False
    stale_median_minutes: float | None = None
    prior_method: str = ""
    prior_validation_version: str = ""
    prior_valid_from: dt.datetime | None = None
    prior_valid_until: dt.datetime | None = None

    def ref_id(self) -> str:
        """Identity ref for evaluation_id: observation or prior ID."""
        return self.observation_id or self.prior_id or "none"


@dataclasses.dataclass(frozen=True)
class PolicyEvaluation:
    """One distinct evaluation presented to the policy engine."""

    journey_id: str
    train1: TrainEvidence
    train2: TrainEvidence
    risk: object = None  # crossover.risk.ConnectionRisk (kept loose for layering)
    transfer_median_seconds: float | None = None
    transfer_p90_seconds: float | None = None
    transfer_missing: bool = False
    transfer_provenance: str = ""
    schedule_snapshot_id: str = ""
    scheduled_arrival_1_utc: dt.datetime | None = None
    scheduled_departure_2_utc: dt.datetime | None = None
    boarding_cutoff_seconds: int = 180
    transfer_profile_version: str = ""
    model_version: str = ""
    evaluated_at: dt.datetime | None = None
    replay_mode: bool = False

    def eval_id(self, policy_version: str = POLICY_VERSION) -> str:
        return evaluation_id(
            journey_id=self.journey_id,
            train1_ref=self.train1.ref_id(), train2_ref=self.train2.ref_id(),
            schedule_snapshot_id=self.schedule_snapshot_id,
            transfer_profile_version=self.transfer_profile_version,
            model_version=self.model_version, policy_version=policy_version)


@dataclasses.dataclass
class AcceptedDelay:
    """Latest accepted delay value per train for plausibility checks."""

    delay_minutes: float = 0.0
    observation_id: str = ""


@dataclasses.dataclass
class JourneyPolicyState:
    """Mutable per-journey policy memory: streaks, dedup, cooldown, quarantine."""

    journey_id: str
    watch_streak: int = 0
    act_streak: int = 0
    clear_streak: int = 0
    processed: dict = dataclasses.field(default_factory=dict)
    last_notified_tier: str = ""
    last_notified_at: dt.datetime | None = None
    # "" means never evaluated; a first STALE/UNAVAILABLE outcome is a
    # genuine gap transition, while "" -> HIGH/DEGRADED stays silent.
    last_confidence: str = ""
    last_accepted_d1: AcceptedDelay = dataclasses.field(default_factory=AcceptedDelay)
    last_accepted_d2: AcceptedDelay = dataclasses.field(default_factory=AcceptedDelay)
    quarantined_d1: AcceptedDelay | None = None
    quarantined_d2: AcceptedDelay | None = None
    seen_hard_facts: dict = dataclasses.field(default_factory=dict)
    # Alert ID of the most recent materialized RISK_TRANSITION, for the
    # frozen §7 reminder identity. Set by the use-case layer.
    last_risk_transition_id: str = ""
    # Set when a hard fact drives the tier. Probability entry/clear
    # transitions stay disabled while set: a proven inability cannot be
    # cleared by a low estimated probability.
    hard_fact_lock: bool = False


# ---------------------------------------------------------------------------
# Usability (§3)
# ---------------------------------------------------------------------------

def _finite_number(value: object) -> bool:
    import math
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


def _utc(instant: dt.datetime, field: str) -> dt.datetime:
    """Boundary timezone validation: naive inputs fail as PolicyError."""
    try:
        return ensure_utc(instant, field)
    except ValueError as exc:
        raise PolicyError(
            f"{field} must be a timezone-aware datetime") from exc


def _evidence_age_minutes(evidence: TrainEvidence, evaluated_at: dt.datetime) -> float | None:
    basis = evidence.source_observed_at or evidence.fetched_at
    if basis is None:
        return None
    return (evaluated_at - _utc(basis, "evidence_time")).total_seconds() / 60.0


def _train_usable(evidence: TrainEvidence, *, evaluated_at: dt.datetime,
                  config: PolicyConfig, train1: bool) -> tuple[bool, tuple]:
    """Frozen §3 usable-evaluation predicate, per train.

    Returns (usable, reasons). Reasons name the exact failed gate.
    """
    bad: list = []
    if evidence.evidence_kind == EVIDENCE_UNAVAILABLE:
        return False, ("train_evidence_unavailable",)
    if not evidence.scope_ok:
        bad.append("train_scope_mismatch")
    if evidence.quality in QUALITY_BAD:
        bad.append(f"train_quality_{evidence.quality.lower()}")
    if evidence.quarantined:
        bad.append("train_evidence_quarantined")
    if evidence.role not in ("TRAIN1", "TRAIN2"):
        bad.append("train_role_mismatch")
    if (evidence.delay_mean_minutes is None
            or not _finite_number(evidence.delay_mean_minutes)):
        # Frozen catalogue boundary subfixtures: a fresh observation
        # without a constructible delay mean leaves the distribution
        # unavailable. Never infer zero or fall back to older evidence.
        bad.append("train_delay_mean_missing")
    if bad:
        return False, tuple(bad)
    if evidence.evidence_kind == EVIDENCE_PRIOR:
        # A prior substitutes only with validation evidence: a recorded
        # validation version and a live validation window. The method
        # allowlist additionally gates Train 1 priors; no frozen
        # catalogue value names an approved version registry, so
        # presence (not an invented value list) is enforced here.
        if not evidence.prior_validation_version:
            return False, ("train_prior_validation_missing",)
        if (evidence.prior_valid_from is None or evidence.prior_valid_until is None
                or not (_utc(evidence.prior_valid_from, "prior_from")
                        <= evaluated_at
                        <= _utc(evidence.prior_valid_until, "prior_until"))):
            return False, ("train_prior_window_expired",)
        if (train1 and evidence.prior_method
                not in config.allowed_train1_prior_methods):
            return False, ("train1_prior_method_not_allowed",)
    age = _evidence_age_minutes(evidence, evaluated_at)
    if evidence.evidence_kind == EVIDENCE_PRIOR:
        pass  # validated priors carry their own window, checked above
    elif evidence.provenance == Provenance.LIVE.value and evidence.source_observed_at is not None:
        if age is None or age > config.stale_after_minutes:
            return False, ("train_evidence_stale",)
    else:
        # ESTIMATED without a source timestamp cannot prove freshness.
        if age is None or age > config.stale_after_minutes:
            return False, ("train_evidence_stale",)
    return True, ()


def _provenance_gate(evaluation: PolicyEvaluation) -> tuple[bool, tuple]:
    """REPLAY/SIMULATED inputs are honoured only in explicit replay mode."""
    if evaluation.replay_mode:
        return True, ()
    bad = [key for key, provenance in (
        ("train1", evaluation.train1.provenance),
        ("train2", evaluation.train2.provenance),
        ("transfer", evaluation.transfer_provenance or "ESTIMATED"))
        if provenance in (Provenance.REPLAY.value, Provenance.SIMULATED.value)]
    if bad:
        return False, tuple(f"{key}_replay_provenance_not_permitted" for key in bad)
    return True, ()


def evaluation_usable(train1_ok: bool, train2_ok: bool,
                      risk_usable: bool, risk_valid: int, min_valid: int) -> tuple[bool, tuple]:
    if not (train1_ok and train2_ok):
        return False, ("train_evidence_unusable",)
    if not risk_usable:
        return False, ("risk_output_unavailable",)
    if risk_valid < min_valid:
        return False, ("risk_below_minimum_valid_samples",)
    return True, ()


# ---------------------------------------------------------------------------
# Confidence (§6) and slack (§5)
# ---------------------------------------------------------------------------

def evidence_confidence(train1: TrainEvidence, train2: TrainEvidence, *,
                        evaluated_at: dt.datetime,
                        config: PolicyConfig) -> tuple[str, tuple]:
    """Frozen §6 confidence precedence. Returns (level, reason codes)."""
    for evidence in (train1, train2):
        if evidence.evidence_kind == EVIDENCE_UNAVAILABLE:
            return DataConfidence.UNAVAILABLE.value, ("confidence_unavailable_missing",)
        if (evidence.delay_mean_minutes is None
                or not _finite_number(evidence.delay_mean_minutes)):
            # Frozen catalogue: an undistributable required mean is
            # UNAVAILABLE even when the observation itself is fresh.
            return DataConfidence.UNAVAILABLE.value, ("confidence_unavailable_missing",)
    for evidence in (train1, train2):
        if evidence.evidence_kind == EVIDENCE_PRIOR:
            continue
        age = _evidence_age_minutes(evidence, evaluated_at)
        if evidence.source_observed_at is None or age is None:
            continue  # fetch-fallback is degraded, not stale
        if age > config.stale_after_minutes:
            return DataConfidence.STALE.value, ("confidence_stale_evidence",)
    degraded: list = []
    for evidence in (train1, train2):
        if evidence.evidence_kind == EVIDENCE_PRIOR:
            degraded.append("confidence_degraded_prior")
            continue
        age = _evidence_age_minutes(evidence, evaluated_at)
        if evidence.source_observed_at is None:
            degraded.append("confidence_degraded_fetch_fallback")
        elif age is not None and age > config.high_freshness_minutes:
            degraded.append("confidence_degraded_aging_live")
        elif evidence.provenance == Provenance.ESTIMATED.value:
            degraded.append("confidence_degraded_estimated")
        elif (evidence.provenance != Provenance.LIVE.value
                or evidence.evidence_kind != EVIDENCE_LIVE):
            # Frozen §3: HIGH requires accepted LIVE evidence. REPLAY,
            # SIMULATED and forecast-kind inputs stay DEGRADED at best,
            # even inside explicit replay/test paths.
            degraded.append("confidence_degraded_non_live_source")
    if degraded:
        return DataConfidence.DEGRADED.value, tuple(dict.fromkeys(degraded))
    return DataConfidence.HIGH.value, ("confidence_high_live_fresh",)


@dataclasses.dataclass(frozen=True)
class SlackComponent:
    raw_median: float | None
    effective_median: float
    source_id: str
    provenance: str
    quality: str
    transform_code: str


@dataclasses.dataclass(frozen=True)
class SlackResult:
    usable: bool
    slack_seconds: float | None
    basis: str
    d1: SlackComponent | None
    d2: SlackComponent | None
    transfer: SlackComponent | None
    reasons: tuple = ()


def _component_median(evidence: TrainEvidence, role: str) -> SlackComponent | None:
    """Accepted median for slack: usable median, else accepted stale median."""
    if evidence.delay_median_minutes is not None and _finite_number(evidence.delay_median_minutes):
        return SlackComponent(
            raw_median=float(evidence.delay_median_minutes),
            effective_median=float(evidence.delay_median_minutes),
            source_id=evidence.ref_id(), provenance=evidence.provenance,
            quality=evidence.quality, transform_code="NONE")
    if evidence.stale_median_minutes is not None and _finite_number(evidence.stale_median_minutes):
        return SlackComponent(
            raw_median=float(evidence.stale_median_minutes),
            effective_median=float(evidence.stale_median_minutes),
            source_id=evidence.ref_id(), provenance=evidence.provenance,
            quality=evidence.quality, transform_code="STALE_SLACK_ONLY")
    return None


def remaining_slack(train1: TrainEvidence, train2: TrainEvidence, *,
                    transfer_median_seconds: float | None,
                    transfer_missing: bool,
                    transfer_provenance: str = "",
                    scheduled_arrival_1_utc: dt.datetime | None,
                    scheduled_departure_2_utc: dt.datetime | None,
                    boarding_cutoff_seconds: int,
                    config: PolicyConfig) -> SlackResult:
    """Frozen §5 slack with per-component fallback accounting.

    D1 uses max(median, 0), D2 min(median, 0); missing train medians
    substitute zero; missing transfer substitutes the configured P90
    fallback. Rejected/implausible/quarantined evidence is never
    eligible: it contributes no median, so the zero default applies.
    """
    if scheduled_arrival_1_utc is None or scheduled_departure_2_utc is None:
        return SlackResult(usable=False, slack_seconds=None, basis="",
                           d1=None, d2=None, transfer=None,
                           reasons=("slack_schedule_missing",))

    def eligible(evidence: TrainEvidence) -> bool:
        return (evidence.evidence_kind != EVIDENCE_UNAVAILABLE
                and evidence.quality not in QUALITY_BAD
                and not evidence.quarantined)

    d1 = _component_median(train1, "TRAIN1") if eligible(train1) else None
    d2 = _component_median(train2, "TRAIN2") if eligible(train2) else None
    d1_eff = max(d1.effective_median, 0.0) if d1 else 0.0
    d2_eff = min(d2.effective_median, 0.0) if d2 else 0.0
    d1_out = d1 or SlackComponent(None, 0.0, train1.ref_id(), train1.provenance,
                                  train1.quality, "MISSING_COMPONENT_DEFAULT")
    d2_out = d2 or SlackComponent(None, 0.0, train2.ref_id(), train2.provenance,
                                  train2.quality, "MISSING_COMPONENT_DEFAULT")
    if transfer_missing or transfer_median_seconds is None \
            or not _finite_number(transfer_median_seconds) \
            or transfer_median_seconds < 0:
        t_out = SlackComponent(None, float(config.transfer_fallback_p90_seconds),
                               "config", "ESTIMATED", "FALLBACK",
                               "TRANSFER_FALLBACK_P90")
        t_med = float(config.transfer_fallback_p90_seconds)
    else:
        t_out = SlackComponent(float(transfer_median_seconds),
                               float(transfer_median_seconds),
                               "config", transfer_provenance or "ESTIMATED",
                               "CONFIG", "NONE")
        t_med = float(transfer_median_seconds)
    a1 = _utc(scheduled_arrival_1_utc, "scheduled_arrival_1_utc")
    d2s = _utc(scheduled_departure_2_utc, "scheduled_departure_2_utc")
    slack = ((d2s - a1).total_seconds() + d2_eff * 60.0 - d1_eff * 60.0
             - t_med - boarding_cutoff_seconds)
    basis = "DISTRIBUTION_MEDIAN"
    if d1 is None or d2 is None or t_out.transform_code == "TRANSFER_FALLBACK_P90":
        basis = "PARTIAL_FALLBACK"
    if d1 is None and d2 is None and t_out.transform_code == "TRANSFER_FALLBACK_P90":
        basis = "TIMETABLE_ONLY"
    return SlackResult(usable=True, slack_seconds=slack, basis=basis,
                       d1=d1_out, d2=d2_out, transfer=t_out)


# ---------------------------------------------------------------------------
# Plausibility (§8): provisional jump guard with corroboration
# ---------------------------------------------------------------------------

def check_plausibility(candidate_delay: float | None, candidate_obs_id: str,
                       last: AcceptedDelay, quarantined: AcceptedDelay | None,
                       config: PolicyConfig) -> tuple[str, AcceptedDelay | None]:
    """Classify a candidate delay against the latest accepted value.

    Returns ("ok"|"quarantined"|"corroborated"|"skipped", quarantine-slot-or-None).
    A jump beyond `implausible_jump_minutes` with a new observation ID
    quarantines the candidate unless a different held observation already
    agrees within `corroboration_tolerance_minutes` (independent
    corroboration). Thresholds are provisional: no verified provider
    semantics exist for them yet.
    """
    if candidate_delay is None or not _finite_number(candidate_delay):
        return "skipped", quarantined
    if not last.observation_id or candidate_obs_id == last.observation_id:
        return "ok", quarantined
    if abs(candidate_delay - last.delay_minutes) <= config.implausible_jump_minutes:
        return "ok", quarantined
    if (quarantined is not None
            and quarantined.observation_id != candidate_obs_id
            and abs(candidate_delay - quarantined.delay_minutes)
            <= config.corroboration_tolerance_minutes):
        return "corroborated", None
    return "quarantined", AcceptedDelay(delay_minutes=float(candidate_delay),
                                       observation_id=candidate_obs_id)


# ---------------------------------------------------------------------------
# Train 2 already-departed predicate (frozen §5)
# ---------------------------------------------------------------------------

def departed_proves_missed(evaluation: PolicyEvaluation,
                           actual_departure_utc: dt.datetime | None,
                           config: PolicyConfig,
                           evaluated_at: dt.datetime) -> tuple[bool, str]:
    """Frozen §5: `actual_departure - C_board < passenger_ready_at`.

    `passenger_ready_at` is scheduled Train 1 arrival plus the
    safe-direction transfer-arrival median plus transfer P90. The
    MISSED lifecycle requires usable Train 1 evidence; without it the
    predicate is unevaluable and the departure alone never proves a
    miss. Returns (proves_missed, reason).
    """
    if actual_departure_utc is None:
        return False, "departed_predicate_no_departure_instant"
    if evaluation.scheduled_arrival_1_utc is None:
        return False, "departed_predicate_no_schedule"
    d1_ok, _ = _train_usable(evaluation.train1, evaluated_at=evaluated_at,
                             config=config, train1=True)
    if not d1_ok:
        return False, "departed_predicate_train1_unusable"
    median = evaluation.train1.delay_median_minutes
    if median is None or not _finite_number(median):
        return False, "departed_predicate_no_train1_median"
    p90 = evaluation.transfer_p90_seconds
    if p90 is None or not _finite_number(p90) or p90 < 0:
        return False, "departed_predicate_no_transfer_p90"
    cutoff = evaluation.boarding_cutoff_seconds
    if not _finite_number(cutoff) or cutoff < 0:
        return False, "departed_predicate_bad_cutoff"
    ready_at = (_utc(evaluation.scheduled_arrival_1_utc,
                      "scheduled_arrival_1_utc")
                + dt.timedelta(minutes=max(float(median), 0.0),
                               seconds=float(p90)))
    departed = _utc(actual_departure_utc, "actual_departure_utc")
    if (departed - dt.timedelta(seconds=float(cutoff))) < ready_at:
        return True, "departed_predicate_satisfied"
    return False, "departed_predicate_passenger_could_board"


# ---------------------------------------------------------------------------
# Decision result
# ---------------------------------------------------------------------------

@dataclasses.dataclass(frozen=True)
class PolicyDecision:
    """Everything one engine invocation decided, for the use-case layer."""

    evaluation_id: str
    usable: bool
    prediction_status: str = "UNAVAILABLE"
    unusable_reasons: tuple = ()
    duplicate: bool = False
    p_miss_used: float | None = None
    calibration_status: str = CALIBRATION_NOT_CALIBRATED
    risk_tier: str = RiskTier.FINE.value
    presented_tier: str = PresentedTier.FINE.value
    confidence: str = DataConfidence.UNAVAILABLE.value
    confidence_reasons: tuple = ()
    slack_seconds: float | None = None
    slack_basis: str = ""
    transition: str = ""
    transition_reason: str = ""
    previous_risk_tier: str = RiskTier.FINE.value
    lifecycle_changed: bool = False
    notify: bool = False
    notify_kind: str = ""
    suppressed_reasons: tuple = ()
    hard_facts_applied: tuple = ()
    hard_fact_evidence_events: tuple = ()
    message_context: dict = dataclasses.field(default_factory=dict)


def _reset_streaks(state: JourneyPolicyState) -> None:
    state.watch_streak = 0
    state.act_streak = 0
    state.clear_streak = 0


def _plausibility_gate(evaluation: PolicyEvaluation,
                       state: JourneyPolicyState,
                       config: PolicyConfig) -> tuple[bool, tuple, dict]:
    """Apply the implausible-jump guard to both trains.

    Returns (distributions_available, reasons, slot_updates). Slot updates
    map 'd1'/'d2' to the new quarantine slot (or None when cleared).
    Corroborated candidates clear the slot and are accepted.
    """
    reasons: list = []
    available = True
    updates: dict = {}
    for key, evidence, last, quarantined in (
            ("d1", evaluation.train1, state.last_accepted_d1, state.quarantined_d1),
            ("d2", evaluation.train2, state.last_accepted_d2, state.quarantined_d2)):
        candidate = evidence.delay_mean_minutes
        obs_id = evidence.observation_id
        outcome, slot = check_plausibility(candidate, obs_id, last, quarantined, config)
        updates[key] = slot
        if outcome == "quarantined":
            available = False
            reasons.append(f"{key}_implausible_quarantined")
    return available, tuple(reasons), updates


def evaluate(journey: Journey, state: JourneyPolicyState,
             evaluation: PolicyEvaluation,
             facts: list,
             config: PolicyConfig,
             evaluated_at: dt.datetime) -> tuple:
    """Run one deterministic policy step.

    Returns (updated_journey, decision, events_material) where
    events_material lists accepted hard facts in encounter order for the
    notification layer. `facts` elements are hardfacts.HardFactEvidence.
    Journey and state are replaced, never mutated in place.
    """
    from crossover import hardfacts as hardfacts_mod
    evaluated_at = _utc(evaluated_at, "evaluated_at")
    eval_id = evaluation.eval_id(config.version)
    if eval_id in state.processed:
        recorded = state.processed[eval_id]
        return journey, dataclasses.replace(recorded, duplicate=True), ()

    new_journey = dataclasses.replace(journey)
    for field_name, enum_cls in (
            ("lifecycle_status", LifecycleStatus),
            ("risk_tier", RiskTier),
            ("presented_tier", PresentedTier),
            ("data_confidence", DataConfidence),
            ("caution_level", CautionLevel)):
        value = getattr(new_journey, field_name)
        if isinstance(value, str):
            try:
                setattr(new_journey, field_name, enum_cls(value))
            except ValueError as exc:
                raise PolicyError(
                    f"journey field {field_name} has invalid value {value!r}") from exc
    entry_tier = new_journey.risk_tier.value
    changed = False

    def mark_changed() -> None:
        nonlocal changed
        changed = True

    # --- Hard facts first: bypass confirmation, never inferred. ---
    accepted_facts: list = []
    for candidate in facts:
        try:
            accepted = hardfacts_mod.accept(
                candidate, transfer_station_code=journey.transfer_station_code,
                expected_train1_run_id=journey.train1_run_key,
                expected_train2_run_id=journey.train2_run_key,
                expected_service_date=journey.service_date)
        except PolicyError:
            continue  # rejected evidence is never a hard fact
        accepted_facts.append(accepted)

    hard_applied: list = []
    hard_audit: list = []
    predicate_outcomes: list = []
    for accepted in accepted_facts:
        if accepted.hard_fact_id in state.seen_hard_facts:
            continue  # idempotent retry: no duplicate event
        state.seen_hard_facts[accepted.hard_fact_id] = accepted.normalized_reason_code
        mark_changed()
        if accepted.normalized_reason_code == "TRAIN2_ALREADY_DEPARTED":
            # Frozen §5: a departure instant alone never proves MISSED.
            # The predicate gates the lifecycle; a proven departure with
            # an unsatisfied or unevaluable predicate still removes the
            # booked onward service, so ACT_NOW applies without MISSED.
            proves_missed, predicate_reason = departed_proves_missed(
                evaluation, accepted.evidence.actual_departure_at_utc,
                config, evaluated_at)
            predicate_outcomes.append(
                (accepted.hard_fact_id, proves_missed, predicate_reason))
            if not proves_missed:
                if new_journey.risk_tier != RiskTier.ACT_NOW:
                    new_journey.risk_tier = RiskTier.ACT_NOW
                    new_journey.last_confirmed_risk_tier = RiskTier.ACT_NOW
                    state.hard_fact_lock = True
                    hard_applied.append(
                        (accepted.hard_fact_id, "hard_fact_to_ACT_NOW"))
                else:
                    hard_audit.append(accepted.hard_fact_id)
                continue
            became_missed = (new_journey.lifecycle_status != LifecycleStatus.MISSED)
            if became_missed:
                new_journey.lifecycle_status = LifecycleStatus.MISSED
            if new_journey.risk_tier != RiskTier.ACT_NOW:
                new_journey.risk_tier = RiskTier.ACT_NOW
                new_journey.last_confirmed_risk_tier = RiskTier.ACT_NOW
                state.hard_fact_lock = True
                hard_applied.append((accepted.hard_fact_id, "hard_fact_to_ACT_NOW"))
            elif not became_missed:
                hard_audit.append(accepted.hard_fact_id)
            else:
                hard_applied.append((accepted.hard_fact_id, "hard_fact_to_MISSED"))
        else:
            if new_journey.risk_tier != RiskTier.ACT_NOW:
                new_journey.risk_tier = RiskTier.ACT_NOW
                new_journey.last_confirmed_risk_tier = RiskTier.ACT_NOW
                state.hard_fact_lock = True
                hard_applied.append((accepted.hard_fact_id, "hard_fact_to_ACT_NOW"))
            else:
                hard_audit.append(accepted.hard_fact_id)

    terminal = new_journey.lifecycle_status in TERMINAL_LIFECYCLE_STATES

    # --- Plausibility gate (provisional thresholds). ---
    plaus_ok, plaus_reasons, slot_updates = _plausibility_gate(evaluation, state, config)
    state.quarantined_d1 = slot_updates["d1"]
    state.quarantined_d2 = slot_updates["d2"]

    # --- Usability (§3). ---
    if terminal:
        usable, usable_reasons = False, ("journey_terminal",)
        t1_ok = t2_ok = False
    else:
        t1_ok, t1_reasons = _train_usable(
            evaluation.train1, evaluated_at=evaluated_at, config=config, train1=True)
        t2_ok, t2_reasons = _train_usable(
            evaluation.train2, evaluated_at=evaluated_at, config=config, train1=False)
        provenance_ok, provenance_reasons = _provenance_gate(evaluation)
        risk = evaluation.risk
        risk_p = getattr(risk, "p_miss", None) if risk is not None else None
        risk_ok = (bool(getattr(risk, "usable", False))
                   and _finite_number(risk_p)
                   and 0.0 <= float(risk_p) <= 1.0)
        risk_valid = int(getattr(risk, "n_valid", 0) or 0)
        # A distribution counts as constructed only when its evidence is
        # usable, plausible and provenance-permitted for this evaluation.
        d1_constructed = t1_ok and plaus_ok and provenance_ok
        d2_constructed = t2_ok and plaus_ok and provenance_ok
        usable, usable_reasons = evaluation_usable(
            d1_constructed, d2_constructed,
            risk_ok, risk_valid, config.min_valid_samples)
        usable_reasons = tuple(list(t1_reasons if not t1_ok else [])
                               + list(t2_reasons if not t2_ok else [])
                               + list(plaus_reasons)
                               + list(provenance_reasons)
                               + (["TRAIN1_ARRIVAL_DELAY_UNAVAILABLE"]
                                  if not d1_constructed else [])
                               + (["TRAIN2_DEPARTURE_DELAY_UNAVAILABLE"]
                                  if not d2_constructed else [])
                               + list(usable_reasons))

    p_used = None
    transition = ""
    transition_reason = ""
    notify = False
    notify_kind = ""
    suppressed: list = []

    if usable and not terminal:
        p_used = float(getattr(evaluation.risk, "p_miss"))
        caution = (journey.caution_level.value
                   if hasattr(journey.caution_level, "value") else str(journey.caution_level))
        watch_t = config.watch_for(caution)
        act_t = config.act_for(caution)
        current = new_journey.risk_tier
        target = None
        if state.hard_fact_lock:
            # A proven inability holds the tier: probability streaks
            # neither advance nor clear it while the lock is set.
            _reset_streaks(state)
        # ACT-first precedence. Frozen §10: a dual-qualifying
        # evaluation starts only the ACT streak; the WATCH streak
        # advances on watch-only qualification.
        elif p_used >= act_t:
            state.act_streak += 1
            state.watch_streak = 0
            state.clear_streak = 0
        elif p_used >= watch_t:
            state.watch_streak += 1
            state.act_streak = 0
            state.clear_streak = 0
        elif p_used < config.clear_threshold:
            state.clear_streak += 1
            state.watch_streak = 0
            state.act_streak = 0
        else:
            _reset_streaks(state)
        if not state.hard_fact_lock:
            if state.act_streak >= config.confirmation_count and current != RiskTier.ACT_NOW:
                target = RiskTier.ACT_NOW
                transition_reason = "two_consecutive_act_confirm"
            elif state.watch_streak >= config.confirmation_count \
                    and current in (RiskTier.FINE, RiskTier.CLEARED):
                target = RiskTier.WATCH
                transition_reason = "two_consecutive_watch_confirm"
            elif (state.clear_streak >= config.confirmation_count
                    and current in (RiskTier.WATCH, RiskTier.ACT_NOW)):
                target = RiskTier.CLEARED
                transition_reason = "two_consecutive_clear_confirm"
        if target is not None:
            transition = f"{current.value}_to_{target.value}"
            new_journey.risk_tier = target
            new_journey.last_confirmed_risk_tier = target
            mark_changed()
            _reset_streaks(state)
        # Cooldown: same-tier repeats suppressed, genuine change notifies.
        if transition:
            notify, notify_kind = True, "RISK_TRANSITION"
            state.last_notified_tier = new_journey.risk_tier.value
            state.last_notified_at = evaluated_at
        elif (state.last_notified_tier == new_journey.risk_tier.value
                and state.last_notified_at is not None):
            elapsed = (evaluated_at - ensure_utc(state.last_notified_at,
                                                 "last_notified_at")).total_seconds()
            if elapsed < config.cooldown_seconds:
                suppressed.append("cooldown_suppressed_same_tier")
            else:
                notify, notify_kind = True, "COOLDOWN_REMINDER"
                state.last_notified_at = evaluated_at
    else:
        _reset_streaks(state)

    # Hard facts bypass cooldown: any fresh application notifies now.
    lifecycle_changed = False
    if hard_applied and not terminal:
        notify, notify_kind = True, "HARD_FACT_DECISION"
        state.last_notified_tier = new_journey.risk_tier.value
        state.last_notified_at = evaluated_at
    if new_journey.lifecycle_status == LifecycleStatus.MISSED \
            and journey.lifecycle_status != LifecycleStatus.MISSED:
        lifecycle_changed = True
        notify, notify_kind = True, "LIFECYCLE_TRANSITION"
        state.last_notified_tier = new_journey.risk_tier.value
        state.last_notified_at = evaluated_at

    # --- Confidence (§6) and Not Sure overlay (§5). ---
    confidence, conf_reasons = evidence_confidence(
        evaluation.train1, evaluation.train2, evaluated_at=evaluated_at, config=config)
    new_journey.data_confidence = DataConfidence(confidence)
    new_journey.confidence_reason_codes = conf_reasons
    mark_changed()
    slack = remaining_slack(
        evaluation.train1, evaluation.train2,
        transfer_median_seconds=evaluation.transfer_median_seconds,
        transfer_missing=evaluation.transfer_missing,
        scheduled_arrival_1_utc=evaluation.scheduled_arrival_1_utc,
        scheduled_departure_2_utc=evaluation.scheduled_departure_2_utc,
        boarding_cutoff_seconds=evaluation.boarding_cutoff_seconds,
        config=config)
    presented = new_journey.risk_tier.value
    if (confidence in (DataConfidence.STALE.value, DataConfidence.UNAVAILABLE.value)
            and slack.usable and slack.slack_seconds is not None
            and slack.slack_seconds <= config.thin_buffer_seconds
            and new_journey.last_confirmed_risk_tier != RiskTier.ACT_NOW
            and new_journey.lifecycle_status != LifecycleStatus.MISSED):
        presented = PresentedTier.NOT_SURE.value
    new_journey.presented_tier = PresentedTier(presented)

    if (state.last_confidence != confidence
            and confidence in (DataConfidence.STALE.value,
                               DataConfidence.UNAVAILABLE.value)
            and config.enable_data_gap_notification):
        # Gap onset (including a first evaluation that is already a gap).
        # Recovery back to HIGH/DEGRADED stays silent; resumed usable
        # evaluations and tier messaging communicate it.
        notify, notify_kind = True, "CONFIDENCE_WARNING"
    state.last_confidence = confidence

    new_journey.last_evaluated_at = evaluated_at
    if usable:
        new_journey.last_usable_evaluation_id = eval_id
    if changed:
        new_journey.state_version = journey.state_version + 1
        new_journey.updated_at = evaluated_at

    # Accept new latest delays only from non-quarantined usable evidence.
    if usable and not terminal:
        if evaluation.train1.delay_mean_minutes is not None:
            state.last_accepted_d1 = AcceptedDelay(
                float(evaluation.train1.delay_mean_minutes),
                evaluation.train1.observation_id or evaluation.train1.prior_id)
        if evaluation.train2.delay_mean_minutes is not None:
            state.last_accepted_d2 = AcceptedDelay(
                float(evaluation.train2.delay_mean_minutes),
                evaluation.train2.observation_id or evaluation.train2.prior_id)

    def evidence_summary(evidence: TrainEvidence) -> dict:
        return {
            "kind": evidence.evidence_kind,
            "role": evidence.role,
            "event": evidence.event,
            "scope_ok": evidence.scope_ok,
            "quality": evidence.quality,
            "provenance": evidence.provenance,
            "observation_id": evidence.observation_id,
            "prior_id": evidence.prior_id,
            "prior_method": evidence.prior_method,
            "prior_validation_version": evidence.prior_validation_version,
            "delay_mean_minutes": evidence.delay_mean_minutes,
            "delay_median_minutes": evidence.delay_median_minutes,
            "delay_sigma_minutes": evidence.delay_sigma_minutes,
            "age_minutes": _evidence_age_minutes(evidence, evaluated_at),
        }

    message_context = {
        "evaluation_id": eval_id,
        "journey_id": journey.journey_id,
        "prediction_status": "AVAILABLE" if usable else "UNAVAILABLE",
        "p_miss_used": p_used,
        "calibration_status": CALIBRATION_NOT_CALIBRATED,
        "zero_miss_bound_95": (getattr(evaluation.risk, "mc_upper_bound_95", None)
                               if p_used == 0.0 else None),
        "risk_tier": new_journey.risk_tier.value,
        "previous_risk_tier": entry_tier,
        "lifecycle_status": new_journey.lifecycle_status.value,
        "lifecycle_changed": lifecycle_changed,
        "presented_tier": new_journey.presented_tier.value,
        "confidence": confidence,
        "confidence_reasons": conf_reasons,
        "slack_seconds": slack.slack_seconds if slack.usable else None,
        "slack_basis": slack.basis,
        "transition": transition,
        "transition_reason": transition_reason,
        "notify": notify,
        "notify_kind": notify_kind,
        "suppressed_reasons": tuple(suppressed),
        "hard_facts_applied": tuple(hard_applied),
        "hard_fact_evidence_events": tuple(hard_audit),
        "departed_predicate_outcomes": tuple(predicate_outcomes),
        "unusable_reasons": tuple(usable_reasons) if not usable else (),
        "transfer_profile_version": evaluation.transfer_profile_version,
        "model_version": evaluation.model_version,
        "schedule_snapshot_id": evaluation.schedule_snapshot_id,
        "policy_version": config.version,
        "policy_config_hash": config.config_hash(),
        "train1": evidence_summary(evaluation.train1),
        "train2": evidence_summary(evaluation.train2),
    }

    decision = PolicyDecision(
        evaluation_id=eval_id, usable=usable,
        prediction_status="AVAILABLE" if usable else "UNAVAILABLE",
        unusable_reasons=tuple(usable_reasons) if not usable else (),
        p_miss_used=p_used, previous_risk_tier=entry_tier,
        risk_tier=new_journey.risk_tier.value,
        presented_tier=new_journey.presented_tier.value,
        confidence=confidence, confidence_reasons=conf_reasons,
        slack_seconds=slack.slack_seconds if slack.usable else None,
        slack_basis=slack.basis,
        transition=transition, transition_reason=transition_reason,
        lifecycle_changed=lifecycle_changed,
        notify=notify, notify_kind=notify_kind,
        suppressed_reasons=tuple(suppressed),
        hard_facts_applied=tuple(hard_applied),
        hard_fact_evidence_events=tuple(hard_audit),
        message_context=message_context)
    state.processed[eval_id] = decision
    return new_journey, decision, tuple(accepted_facts)
