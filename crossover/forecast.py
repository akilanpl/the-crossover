"""Train delay forecasting: L0, L1, L2 and the L3 gate (Phase 3).

Implements the frozen v0.8 selected-evidence rules:

- Train 1 L0 (`TRAIN1_L0_CARRY_FORWARD_NORMAL`): newest ACCEPTED fresh
  observation for the exact run, stop sequence at or upstream of the
  transfer stop. Direct transfer evidence uses the normalized
  arrival-delay value as a LIVE mean (derivation from actual/scheduled
  instants lives in observation normalization and is recorded in
  lineage); upstream evidence carries forward as ESTIMATED. No zero
  inference, no older-observation fallback, no cross-run borrowing.
- Train 2 baseline (`TRAIN2_LIVE_CARRY_FORWARD_NORMAL`): same selection
  on the departure signal with base-plus-growth uncertainty; a validated
  station/service prior may substitute only when live evidence is stale,
  absent or lacks a usable value (ESTIMATED, DEGRADED cap).
- L1 (`L1_HISTORICAL_EMPIRICAL_V1`) is the later versioned Train 1 model
  method the frozen spec requires before any Train 1 historical prior may
  be used: empirical q10/q50/q90 from a pinned, in-support profile with
  full lineage. Train 2 stays anchored to the live departure signal;
  history only fills the documented prior role.
- L2 (`L2_FRESHNESS_ESTIMATOR_V1`, implementation-owned, equations
  documented below) blends one selected live observation with the
  historical prior using a freshness weight. Confidence never improves
  as evidence ages (HIGH only for fresh source-timed live blends, else
  DEGRADED); predictive sigma follows the documented blend equation and
  is NOT guaranteed monotonic in age — it can narrow toward a tighter
  prior — so sigma alone must never be read as a freshness signal.
  Stale evidence falls back to the prior-only or unavailable path.
- L3 stays disabled until the evidence gate passes (see `l3_gate_status`).

No Monte Carlo joint `P(miss)` here (Phase 4+). The L3 inverse-CDF
reconstruction is included because the frozen spec defines it exactly
and L1 quantile output needs a deterministic consumer.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

from crossover import config as config_mod
from crossover.domain import STALE_AFTER_MINUTES, Clock, TrainObservation, ensure_utc, utcnow
from crossover.enums import DataConfidence, ObservationQuality, Provenance
from crossover.profiles import DelayProfile

TRAIN1_L0_METHOD = "TRAIN1_L0_CARRY_FORWARD_NORMAL"
TRAIN2_LIVE_METHOD = "TRAIN2_LIVE_CARRY_FORWARD_NORMAL"
L1_METHOD = "L1_HISTORICAL_EMPIRICAL_V1"
L2_METHOD = "L2_FRESHNESS_ESTIMATOR_V1"
L3_SAMPLING_METHOD = "PIECEWISE_LINEAR_Q10_Q50_Q90_WITH_LINEAR_TAIL_EXTRAPOLATION_V1"

TRAIN1_BASELINE_SIGMA_MINUTES = config_mod.TRAIN1_BASELINE_SIGMA_MINUTES
TRAIN2_BASE_SIGMA_MINUTES = config_mod.TRAIN2_BASE_SIGMA_MINUTES
TRAIN2_UNCERTAINTY_GROWTH_PER_HOUR = config_mod.TRAIN2_UNCERTAINTY_GROWTH_PER_HOUR
L2_FRESHNESS_TAU_MINUTES = 25.0
L2_UNCERTAINTY_GROWTH_PER_HOUR = 4.0

TRAIN1_UNAVAILABLE = "TRAIN1_ARRIVAL_DELAY_UNAVAILABLE"
TRAIN2_UNAVAILABLE = "TRAIN2_DEPARTURE_DELAY_UNAVAILABLE"

L3_MIN_INDEPENDENT_RUNS = 500


class ForecastError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class DelayEstimate:
    """One train/event delay distribution summary with full lineage."""

    train_role: str
    event: str
    usable: bool
    mean_minutes: float | None = None
    sigma_minutes: float | None = None
    q10_minutes: float | None = None
    q50_minutes: float | None = None
    q90_minutes: float | None = None
    method: str = ""
    model_version: str = ""
    mean_provenance: Provenance | None = None
    confidence: DataConfidence = DataConfidence.UNAVAILABLE
    observation_id: str = ""
    profile_id: str = ""
    estimator_version: str = ""
    age_minutes: float | None = None
    age_basis: str = ""
    reasons: tuple = ()

    def __post_init__(self) -> None:
        for field in ("mean_minutes", "sigma_minutes", "q10_minutes",
                      "q50_minutes", "q90_minutes"):
            value = getattr(self, field)
            if value is not None and (not isinstance(value, (int, float))
                                      or isinstance(value, bool)
                                      or not math.isfinite(value)):
                raise ValueError(f"{field} must be finite or null")
        quants = (self.q10_minutes, self.q50_minutes, self.q90_minutes)
        if any(v is not None for v in quants) and not all(v is not None for v in quants):
            raise ValueError("quantiles must be all present or all absent")
        if all(v is not None for v in quants):
            assert self.q10_minutes is not None
            if not (self.q10_minutes <= self.q50_minutes <= self.q90_minutes):  # type: ignore[operator]
                raise ValueError("quantiles must satisfy q10 <= q50 <= q90")


def _age_minutes(observation: TrainObservation, now: dt.datetime) -> tuple[float, str]:
    basis, fallback = observation.age_basis_instant()
    age = max(0.0, (ensure_utc(now, "now") - basis).total_seconds() / 60.0)
    return age, ("FETCHED_AT" if fallback else "SOURCE_OBSERVED_AT")


def _eligible_live(observation: TrainObservation, run_key: str,
                   transfer_seq: int) -> str | None:
    """Return None when the observation is eligible live evidence, else why."""
    if observation.train_run_id != run_key:
        return "wrong_train_run"
    if observation.quality != ObservationQuality.ACCEPTED:
        return f"quality_{observation.quality.value}"
    if observation.station_sequence > transfer_seq:
        return "downstream_of_transfer"
    if observation.delay_minutes is None or not math.isfinite(observation.delay_minutes):
        return "no_usable_delay"
    return None


def sample_quantile_interpolation(u: float, q10: float, q50: float, q90: float) -> float:
    """Frozen L3 inverse-CDF reconstruction (deterministic approximation)."""
    for value in (u, q10, q50, q90):
        if not isinstance(value, (int, float)) or isinstance(value, bool) \
                or not math.isfinite(value):
            raise ForecastError("quantile reconstruction needs finite numerics")
    if not 0.0 <= u < 1.0:
        raise ForecastError("u must satisfy 0 <= u < 1")
    if not (q10 <= q50 <= q90):
        raise ForecastError("quantiles must satisfy q10 <= q50 <= q90")
    if u <= 0.5:
        return q10 + ((u - 0.10) / 0.40) * (q50 - q10)
    return q50 + ((u - 0.50) / 0.40) * (q90 - q50)


def train1_l0(observation: TrainObservation | None, *, run_key: str,
              transfer_seq: int, transfer_code: str,
              now: dt.datetime | None = None,
              residual_profile: DelayProfile | None = None,
              clock: Clock | None = None) -> DelayEstimate:
    """TRAIN1_L0_CARRY_FORWARD_NORMAL over one pre-selected observation."""
    instant = clock.now() if clock is not None else (now if now is not None else utcnow())
    instant = ensure_utc(instant, "now")
    base = {"train_role": "TRAIN1", "event": "ARRIVAL", "method": TRAIN1_L0_METHOD,
            "model_version": "L0"}
    if observation is None:
        return DelayEstimate(usable=False, reasons=(TRAIN1_UNAVAILABLE, "no_observation"), **base)
    ineligibility = _eligible_live(observation, run_key, transfer_seq)
    if ineligibility is not None:
        return DelayEstimate(usable=False, observation_id=observation.observation_id,
                             reasons=(TRAIN1_UNAVAILABLE, ineligibility), **base)
    age, basis = _age_minutes(observation, instant)
    if age > STALE_AFTER_MINUTES:
        return DelayEstimate(usable=False, observation_id=observation.observation_id,
                             age_minutes=age, age_basis=basis,
                             reasons=(TRAIN1_UNAVAILABLE, "stale_observation"), **base)
    direct = observation.station_code == transfer_code
    mean_provenance = Provenance.LIVE if direct else Provenance.ESTIMATED
    sigma = TRAIN1_BASELINE_SIGMA_MINUTES
    profile_id = ""
    if residual_profile is not None:
        if (residual_profile.scope.station_code != transfer_code
                or residual_profile.scope.event != "ARRIVAL"):
            return DelayEstimate(usable=False, observation_id=observation.observation_id,
                                 reasons=(TRAIN1_UNAVAILABLE, "residual_scope_mismatch"), **base)
        if residual_profile.variance_minutes is not None:
            sigma = math.sqrt(max(0.0, residual_profile.variance_minutes))
            profile_id = residual_profile.profile_id
    assert observation.delay_minutes is not None
    return DelayEstimate(
        usable=True, mean_minutes=float(observation.delay_minutes),
        sigma_minutes=float(sigma), mean_provenance=mean_provenance,
        confidence=DataConfidence.HIGH if basis == "SOURCE_OBSERVED_AT" else DataConfidence.DEGRADED,
        observation_id=observation.observation_id, profile_id=profile_id,
        age_minutes=age, age_basis=basis, **base)


def train2_live_baseline(observation: TrainObservation | None, *, run_key: str,
                         transfer_seq: int, transfer_code: str,
                         scheduled_departure_utc: dt.datetime,
                         now: dt.datetime | None = None,
                         clock: Clock | None = None) -> DelayEstimate:
    """TRAIN2_LIVE_CARRY_FORWARD_NORMAL with base-plus-growth uncertainty."""
    instant = clock.now() if clock is not None else (now if now is not None else utcnow())
    instant = ensure_utc(instant, "now")
    departure = ensure_utc(scheduled_departure_utc, "scheduled_departure_utc")
    base = {"train_role": "TRAIN2", "event": "DEPARTURE",
            "method": TRAIN2_LIVE_METHOD, "model_version": "L0"}
    if observation is None:
        return DelayEstimate(usable=False, reasons=(TRAIN2_UNAVAILABLE, "no_observation"), **base)
    ineligibility = _eligible_live(observation, run_key, transfer_seq)
    if ineligibility is not None:
        return DelayEstimate(usable=False, observation_id=observation.observation_id,
                             reasons=(TRAIN2_UNAVAILABLE, ineligibility), **base)
    age, basis = _age_minutes(observation, instant)
    if age > STALE_AFTER_MINUTES:
        return DelayEstimate(usable=False, observation_id=observation.observation_id,
                             age_minutes=age, age_basis=basis,
                             reasons=(TRAIN2_UNAVAILABLE, "stale_observation"), **base)
    direct = observation.station_code == transfer_code
    hours_until = max(0.0, (departure - instant).total_seconds() / 3600.0)
    sigma = math.sqrt(TRAIN2_BASE_SIGMA_MINUTES ** 2
                      + (TRAIN2_UNCERTAINTY_GROWTH_PER_HOUR * hours_until) ** 2)
    assert observation.delay_minutes is not None
    return DelayEstimate(
        usable=True, mean_minutes=float(observation.delay_minutes),
        sigma_minutes=float(sigma),
        mean_provenance=Provenance.LIVE if direct else Provenance.ESTIMATED,
        confidence=DataConfidence.HIGH if basis == "SOURCE_OBSERVED_AT" else DataConfidence.DEGRADED,
        observation_id=observation.observation_id,
        age_minutes=age, age_basis=basis, **base)


def train1_l1(profile: DelayProfile | None) -> DelayEstimate:
    """L1 historical empirical arrival distribution for Train 1."""
    base = {"train_role": "TRAIN1", "event": "ARRIVAL",
            "method": L1_METHOD, "model_version": "L1"}
    if profile is None:
        return DelayEstimate(usable=False, reasons=(TRAIN1_UNAVAILABLE, "no_profile"), **base)
    if profile.scope.event != "ARRIVAL":
        return DelayEstimate(usable=False, profile_id=profile.profile_id,
                             reasons=(TRAIN1_UNAVAILABLE, "profile_event_mismatch"), **base)
    if not profile.has_quantile_support():
        return DelayEstimate(usable=False, profile_id=profile.profile_id,
                             reasons=(TRAIN1_UNAVAILABLE, "profile_below_support",
                                      f"n={profile.n_observed}"), **base)
    assert profile.q10_minutes is not None and profile.q90_minutes is not None
    assert profile.q50_minutes is not None and profile.median_minutes is not None
    return DelayEstimate(
        usable=True, mean_minutes=float(profile.median_minutes),
        sigma_minutes=math.sqrt(max(0.0, profile.variance_minutes or 0.0)),
        q10_minutes=float(profile.q10_minutes), q50_minutes=float(profile.q50_minutes),
        q90_minutes=float(profile.q90_minutes),
        mean_provenance=Provenance.ESTIMATED, confidence=DataConfidence.DEGRADED,
        profile_id=profile.profile_id,
        reasons=(f"n={profile.n_observed}", f"scope={profile.scope.train_number}/"
                 f"{profile.scope.station_code}/{profile.scope.event}"), **base)


def train2_validated_prior(profile: DelayProfile | None, *,
                            evaluated_at: dt.datetime,
                            valid_from: dt.datetime | None = None,
                            valid_until: dt.datetime | None = None,
                            validation_version: str = "") -> DelayEstimate:
    """Train 2 historical prior: ESTIMATED mean, DEGRADED cap, window-checked."""
    base = {"train_role": "TRAIN2", "event": "DEPARTURE",
            "method": L1_METHOD, "model_version": "L1"}
    instant = ensure_utc(evaluated_at, "evaluated_at")
    if profile is None or not profile.has_quantile_support():
        return DelayEstimate(usable=False,
                             profile_id=profile.profile_id if profile else "",
                             reasons=(TRAIN2_UNAVAILABLE, "no_valid_prior"), **base)
    if profile.scope.event != "DEPARTURE":
        return DelayEstimate(usable=False, profile_id=profile.profile_id,
                             reasons=(TRAIN2_UNAVAILABLE, "prior_event_mismatch"), **base)
    if valid_from is not None and instant < ensure_utc(valid_from, "valid_from"):
        return DelayEstimate(usable=False, profile_id=profile.profile_id,
                             reasons=(TRAIN2_UNAVAILABLE, "prior_window_mismatch"), **base)
    if valid_until is not None and instant > ensure_utc(valid_until, "valid_until"):
        return DelayEstimate(usable=False, profile_id=profile.profile_id,
                             reasons=(TRAIN2_UNAVAILABLE, "prior_window_mismatch"), **base)
    assert profile.q50_minutes is not None
    return DelayEstimate(
        usable=True, mean_minutes=float(profile.q50_minutes),
        sigma_minutes=math.sqrt(max(0.0, profile.variance_minutes or 0.0)),
        mean_provenance=Provenance.ESTIMATED, confidence=DataConfidence.DEGRADED,
        profile_id=profile.profile_id,
        reasons=(f"n={profile.n_observed}", f"validation={validation_version}"), **base)


def l2_freshness_estimate(live: DelayEstimate | None, prior: DelayProfile | None, *,
                          train_role: str, event: str,
                          unavailable_reason: str) -> DelayEstimate:
    """L2 freshness-weighted blend of one selected live estimate and a prior.

    weight w = exp(-age_min / TAU); posterior mean = w*live + (1-w)*prior;
    posterior variance = w^2*sigma_live^2 + (1-w)^2*sigma_prior^2 +
    (growth*age_hours)^2. Confidence never improves as evidence ages
    (HIGH only for fresh source-timed live blends with w >= 0.8, else
    DEGRADED). Predictive sigma is NOT guaranteed monotonic in age: when
    the prior is tighter than the live estimate, sigma narrows as weight
    shifts to the prior. Prior-only output is ESTIMATED/DEGRADED; missing
    both is UNAVAILABLE. Backtesting on multi-day gaps does not prove
    live-freshness calibration.
    """
    base = {"train_role": train_role, "event": event,
            "method": L2_METHOD, "model_version": "L2",
            "estimator_version": L2_METHOD}
    prior_median = prior_sigma = None
    prior_id = ""
    prior_scope_reasons: tuple = ()
    if prior is not None:
        # A prior scoped to another event must never be blended into this
        # train/event estimate. It is ignored with an explicit reason;
        # a usable live estimate still stands on its own.
        if prior.scope.event != event:
            prior_id = prior.profile_id
            prior_scope_reasons = ("prior_event_mismatch",)
        elif prior.median_minutes is not None:
            prior_median = float(prior.median_minutes)
            prior_sigma = math.sqrt(max(0.0, prior.variance_minutes or 0.0))
            prior_id = prior.profile_id
    if live is None or not live.usable or live.age_minutes is None:
        if prior_median is None:
            reasons = [unavailable_reason]
            if live is not None:
                reasons.extend(live.reasons)
            else:
                reasons.append("no_live_estimate")
            reasons.extend(prior_scope_reasons)
            reasons.append("no_prior")
            return DelayEstimate(usable=False, profile_id=prior_id, reasons=tuple(reasons), **base)
        if live is None:
            # No live estimate at all: prior-only output carries empty
            # observation lineage and no age. Never fabricate either.
            return DelayEstimate(
                usable=True, mean_minutes=prior_median, sigma_minutes=float(prior_sigma),
                mean_provenance=Provenance.ESTIMATED, confidence=DataConfidence.DEGRADED,
                profile_id=prior_id,
                reasons=("prior_only", "no_live_estimate"), **base)
        return DelayEstimate(
            usable=True, mean_minutes=prior_median, sigma_minutes=float(prior_sigma),
            mean_provenance=Provenance.ESTIMATED, confidence=DataConfidence.DEGRADED,
            observation_id=live.observation_id, profile_id=prior_id,
            age_minutes=live.age_minutes, age_basis=live.age_basis,
            reasons=("prior_only", *live.reasons), **base)
    assert live.mean_minutes is not None and live.sigma_minutes is not None
    age_hours = live.age_minutes / 60.0
    weight = math.exp(-live.age_minutes / L2_FRESHNESS_TAU_MINUTES)
    if prior_median is None:
        mean, sigma = float(live.mean_minutes), float(live.sigma_minutes)
        reasons = ("live_only_no_prior", *prior_scope_reasons)
    else:
        mean = weight * live.mean_minutes + (1.0 - weight) * prior_median
        sigma = math.sqrt((weight * live.sigma_minutes) ** 2
                          + ((1.0 - weight) * prior_sigma) ** 2
                          + (L2_UNCERTAINTY_GROWTH_PER_HOUR * age_hours) ** 2)
        reasons = (f"freshness_weight={weight:.4f}",)
    if live.confidence == DataConfidence.DEGRADED or weight < 0.8:
        confidence = DataConfidence.DEGRADED
    else:
        confidence = DataConfidence.HIGH
    return DelayEstimate(
        usable=True, mean_minutes=float(mean), sigma_minutes=float(sigma),
        mean_provenance=live.mean_provenance, confidence=confidence,
        observation_id=live.observation_id, profile_id=prior_id,
        age_minutes=live.age_minutes, age_basis=live.age_basis,
        reasons=reasons, **base)


@dataclasses.dataclass(frozen=True)
class L3GateDecision:
    enabled: bool
    reason: str
    minimum_evidence: str


L2B_METHOD = "TRAIN1_L2B_HORIZON_AWARE_V1"
L2B_BLEND_METHOD = "L2B_PRECISION_BLEND_V1"
L2B_MIN_BUCKET_RUNS = 8
# Remaining-stop buckets; spread must shrink as stops_remaining falls.
L2B_BUCKETS = ((0, 2), (3, 5), (6, 10), (11, None))
# Assumed live-side variance growth per remaining stop (documented
# assumption, not a fitted value: no per-stop run histories exist yet).
L2B_GROWTH_PER_STOP_MINUTES = 1.0

TRAIN2_FITTED_SIGMA_MINUTES_V2 = 8.26
TRAIN2_FITTED_SIGMA_SOURCE = (
    "69 reported 12639/KPD departures, train-coverage.csv "
    "(sample std of departure_delay_min)")


def _l2b_quantile(sorted_values: list[float], prob: float) -> float:
    if not sorted_values:
        raise ForecastError("l2b bucket is empty")
    if not 0.0 <= prob <= 1.0:
        raise ForecastError("quantile probability must lie in [0, 1]")
    position = (len(sorted_values) - 1) * prob
    low = int(math.floor(position))
    high = int(math.ceil(position))
    if low == high:
        return float(sorted_values[low])
    return float(sorted_values[low] + (sorted_values[high] - sorted_values[low])
                 * (position - low))


def l2b_bucket_for(stops_remaining: int) -> tuple[int, int | None]:
    """Assign a remaining-stop count to its versioned bucket."""
    if isinstance(stops_remaining, bool) or not isinstance(stops_remaining, int):
        raise ForecastError("stops_remaining must be an integer")
    if stops_remaining < 0:
        raise ForecastError("stops_remaining must be non-negative")
    for low, high in L2B_BUCKETS:
        if high is None or stops_remaining <= high:
            if stops_remaining >= low:
                return (low, high)
    raise ForecastError("stops_remaining outside all buckets")  # unreachable


def fit_l2b_buckets(changes: list) -> dict:
    """Fit per-bucket delay-change distributions from run history.

    `changes` holds (stops_remaining, delay_change_minutes) pairs
    measured within single train runs (same run, two stop visits).
    Returns bucket key -> {n, q10, q50, q90, std}. Buckets below
    L2B_MIN_BUCKET_RUNS are still reported; `train1_l2b` refuses to
    use them and falls back with an explicit reason.
    """
    grouped: dict = {}
    for stops_remaining, delta in changes:
        bucket = l2b_bucket_for(stops_remaining)
        if not isinstance(delta, (int, float)) or isinstance(delta, bool) \
                or not math.isfinite(delta):
            raise ForecastError("delay changes must be finite numbers")
        grouped.setdefault(bucket, []).append(float(delta))
    fitted = {}
    for bucket, values in grouped.items():
        ordered = sorted(values)
        mean = sum(ordered) / len(ordered)
        variance = sum((v - mean) ** 2 for v in ordered) / len(ordered)
        fitted[bucket] = {
            "n": len(ordered),
            "q10": _l2b_quantile(ordered, 0.10),
            "q50": _l2b_quantile(ordered, 0.50),
            "q90": _l2b_quantile(ordered, 0.90),
            "std": math.sqrt(variance),
        }
    return fitted


def train1_l2b(current_delay_minutes: float, stops_remaining: int,
               buckets: dict,
               fallback_profile: DelayProfile | None = None) -> DelayEstimate:
    """L2b horizon-aware Train 1 arrival estimate (NEW; L0/L1/L2 kept).

    Predicted arrival delay = current delay + bucket-median delay
    change; spread comes from the bucket, so uncertainty shrinks as
    the train nears the transfer stop. A bucket with fewer than
    L2B_MIN_BUCKET_RUNS runs falls back to `train1_l1` with an
    explicit reason instead of inventing support.
    """
    base = {"train_role": "TRAIN1", "event": "ARRIVAL",
            "method": L2B_METHOD, "model_version": "L2b",
            "estimator_version": L2B_METHOD}
    if not isinstance(current_delay_minutes, (int, float)) \
            or isinstance(current_delay_minutes, bool) \
            or not math.isfinite(current_delay_minutes):
        return DelayEstimate(usable=False, reasons=(TRAIN1_UNAVAILABLE, "l2b_bad_current_delay"), **base)
    bucket = l2b_bucket_for(stops_remaining)
    stats = buckets.get(bucket)
    if stats is None or stats["n"] < L2B_MIN_BUCKET_RUNS:
        fallback = train1_l1(fallback_profile)
        return dataclasses.replace(
            fallback, method=L2B_METHOD + "+FALLBACK_L1",
            estimator_version=L2B_METHOD,
            reasons=tuple(fallback.reasons) + ("l2b_bucket_below_support",))
    current = float(current_delay_minutes)
    return DelayEstimate(
        usable=True, mean_minutes=current + stats["q50"],
        sigma_minutes=float(stats["std"]),
        q10_minutes=current + stats["q10"],
        q50_minutes=current + stats["q50"],
        q90_minutes=current + stats["q90"],
        mean_provenance=Provenance.ESTIMATED,
        confidence=DataConfidence.DEGRADED,
        reasons=(f"l2b_bucket_{bucket[0]}_to_{bucket[1]}", f"n={stats['n']}"),
        **base)


def l2b_precision_blend(live_mean: float, live_sigma: float,
                        prior_median: float, prior_sigma: float,
                        stops_remaining: int) -> dict:
    """L2b precision-weighted live/prior blend (NEW; L2 exp blend kept).

    Live-side variance grows with remaining stops; the history weight
    therefore rises with distance from the transfer stop. Returns the
    blended mean/variance plus the weights for audit.
    """
    for name, value in (("live_mean", live_mean), ("live_sigma", live_sigma),
                        ("prior_median", prior_median),
                        ("prior_sigma", prior_sigma)):
        if not isinstance(value, (int, float)) or isinstance(value, bool) \
                or not math.isfinite(value):
            raise ForecastError(f"l2b blend needs finite {name}")
    if live_sigma < 0 or prior_sigma < 0:
        raise ForecastError("l2b blend needs non-negative sigmas")
    bucket = l2b_bucket_for(stops_remaining)
    live_var = live_sigma ** 2 + (L2B_GROWTH_PER_STOP_MINUTES * stops_remaining) ** 2
    prior_var = max(prior_sigma ** 2, 1e-9)
    live_var = max(live_var, 1e-9)
    weight_live = (1.0 / live_var) / (1.0 / live_var + 1.0 / prior_var)
    mean = weight_live * live_mean + (1.0 - weight_live) * prior_median
    variance = 1.0 / (1.0 / live_var + 1.0 / prior_var)
    return {"method": L2B_BLEND_METHOD, "bucket": bucket,
            "weight_live": weight_live,
            "weight_prior": 1.0 - weight_live,
            "mean_minutes": mean, "variance_minutes": variance}


def l3_gate_status(n_independent_runs: int,
                   held_out_beats_baseline: bool = False) -> L3GateDecision:
    """L3 conditional gate: high-capacity model needs lawful scale + proof."""
    minimum = (f">={L3_MIN_INDEPENDENT_RUNS} independent train runs, leakage-safe "
               "validation, and held-out q10/q50/q90 loss beating L0/L1")
    if n_independent_runs < L3_MIN_INDEPENDENT_RUNS:
        return L3GateDecision(False, "insufficient_independent_runs", minimum)
    if not held_out_beats_baseline:
        return L3GateDecision(False, "no_held_out_advantage", minimum)
    return L3GateDecision(True, "evidence_gate_passed", minimum)
