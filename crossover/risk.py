"""Joint Monte Carlo connection-risk engine (Phase 4).

Computes P(miss) from the frozen-spec rule:

    miss iff A1_sched + D1 + T_transfer > D2_sched + D2 - C_board
    P(miss) = missed_samples / valid_samples

Train-delay inputs are Phase 3 `DelayEstimate` values consumed through
documented sampling adapters WITHOUT changing their semantics:

- QUANTILE_INTERPOLATION: finite ordered q10/q50/q90 sampled with the
  frozen `PIECEWISE_LINEAR_Q10_Q50_Q90_WITH_LINEAR_TAIL_EXTRAPOLATION_V1`
  reconstruction (L1 empirical quantiles; L3 if ever validated).
- NORMAL: finite (mean, sigma) sampled with a Gaussian inverse-CDF
  approximation. Explicitly an approximation, not a fitted model.
- PAIRED_EMPIRICAL (opt-in): uniform draw over audited same-date
  (D1, D2) pairs; transfer duration stays independent.

Initial dependence is INDEPENDENT. Unavailable, stale, mismatched or
out-of-scope train inputs never become zero: the evaluation returns
unusable with explicit reasons and null probabilities.

Draw validity follows the frozen precedence: NON_FINITE_DELAY,
NON_POSITIVE_TRANSFER, NON_FINITE_DERIVED_INSTANT. Negative delays are
valid (early running) and are never clipped. Strict `>` is the miss
boundary: arriving exactly at the cutoff counts as made.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import math
import random
import statistics

from crossover import config as config_mod
from crossover.domain import ensure_utc
from crossover.forecast import DelayEstimate, sample_quantile_interpolation
from crossover.transfer import TransferDistribution, sample_transfer_seconds

MONTE_CARLO_SAMPLES = config_mod.MONTE_CARLO_SAMPLES
MIN_VALID_MONTE_CARLO_SAMPLES = config_mod.MIN_VALID_MONTE_CARLO_SAMPLES
RISK_MODEL_VERSION = "JOINT_MONTE_CARLO_P_MISS_V1"
RNG_ALGORITHM = "PYTHON_RANDOM_MERSENNE_TWISTER_V1"

SAMPLING_INDEPENDENT = "INDEPENDENT"
SAMPLING_PAIRED = "PAIRED_EMPIRICAL"

FAMILY_NORMAL = "NORMAL"
FAMILY_QUANTILE = "QUANTILE_INTERPOLATION"
FAMILY_PAIRED = "PAIRED_EMPIRICAL"

REASON_NON_FINITE_DELAY = "NON_FINITE_DELAY"
REASON_NON_POSITIVE_TRANSFER = "NON_POSITIVE_TRANSFER"
REASON_NON_FINITE_DERIVED_INSTANT = "NON_FINITE_DERIVED_INSTANT"
REASON_MIN_VALID_UNMET = "MIN_VALID_SAMPLES_UNMET"
REASON_ZERO_MISS_BOUND = "zero_misses_upper_bound_reported"
REASON_ALL_MISS_BOUND = "all_misses_upper_bound_reported"

# One-sided exact binomial (Clopper-Pearson) upper confidence level for
# the degenerate sampling-error endpoints. The bound is conditional on
# the selected input distributions and dependence mode: it is NOT a
# bound on real passenger risk, a safety guarantee, or calibration.
MC_BOUND_CONFIDENCE = 0.95
MC_BOUND_METHOD = "EXACT_BINOMIAL_ONE_SIDED_95_V1"
ZERO_MISS_BOUND_EXPLANATION = (
    "Zero misses were observed, so the plug-in sampling error is 0.0. "
    "That does not prove the conditional simulation probability is zero: "
    "mc_upper_bound_95 is the exact one-sided 95% binomial upper bound "
    "for the observed miss count over the valid draws, conditional on "
    "the selected input distributions and dependence mode. It carries no "
    "information about predictive or real-world calibration uncertainty.")

# Weakest-link provenance order for the overall result.
_PROVENANCE_RANK = {"SIMULATED": 0, "ESTIMATED": 1, "REPLAY": 2, "LIVE": 3}


class RiskError(Exception):
    pass


def _finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value)


@dataclasses.dataclass(frozen=True)
class TrainDelaySampler:
    """One documented sampling adapter for a Phase 3 train estimate."""

    train_role: str
    event: str
    family: str
    method: str
    mean_minutes: float | None
    sigma_minutes: float | None
    q10_minutes: float | None
    q50_minutes: float | None
    q90_minutes: float | None
    provenance: str
    confidence: str
    observation_id: str
    profile_id: str

    def __post_init__(self) -> None:
        if self.family not in (FAMILY_NORMAL, FAMILY_QUANTILE):
            raise RiskError(f"unsupported sampler family {self.family!r}")
        if not self.train_role or not self.event:
            raise RiskError("sampler requires a train role and event")
        if self.family == FAMILY_QUANTILE:
            quants = (self.q10_minutes, self.q50_minutes, self.q90_minutes)
            if any(q is None for q in quants):
                raise RiskError("quantile sampler requires q10, q50 and q90")
            if not all(_finite_number(q) for q in quants):
                raise RiskError("quantile sampler requires finite quantiles")
            assert self.q10_minutes is not None and self.q50_minutes is not None
            assert self.q90_minutes is not None
            if not (self.q10_minutes <= self.q50_minutes <= self.q90_minutes):
                raise RiskError("quantile sampler requires q10 <= q50 <= q90")
        else:
            if self.mean_minutes is None or not _finite_number(self.mean_minutes):
                raise RiskError("Gaussian sampler requires a finite mean")
            if (self.sigma_minutes is None
                    or not _finite_number(self.sigma_minutes)
                    or self.sigma_minutes < 0):
                raise RiskError("Gaussian sampler requires a finite non-negative sigma")

    def sample_delay_minutes(self, u: float) -> float:
        """Sample one delay for a uniform draw u in [0, 1)."""
        if isinstance(u, bool) or not isinstance(u, (int, float)) \
                or not math.isfinite(float(u)):
            raise RiskError(f"uniform draw must be finite, got {u!r}")
        if not 0.0 <= float(u) < 1.0:
            raise RiskError(f"uniform draw must satisfy 0 <= u < 1, got {u!r}")
        if self.family == FAMILY_QUANTILE:
            assert self.q10_minutes is not None and self.q50_minutes is not None
            assert self.q90_minutes is not None
            return sample_quantile_interpolation(float(u), self.q10_minutes,
                                                 self.q50_minutes, self.q90_minutes)
        if self.family == FAMILY_NORMAL:
            assert self.mean_minutes is not None and self.sigma_minutes is not None
            if self.sigma_minutes == 0 or float(u) == 0.0:
                # u == 0 is the -inf tail limit; the engine excludes it
                # as NON_FINITE_DELAY. A zero sigma is an exact constant.
                return float(self.mean_minutes) if self.sigma_minutes == 0 \
                    else float("-inf")
            return statistics.NormalDist(self.mean_minutes,
                                         self.sigma_minutes).inv_cdf(float(u))
        raise RiskError(f"unsupported sampler family {self.family!r}")


def select_sampler(estimate: DelayEstimate | None, *, expected_role: str,
                   expected_event: str,
                   unavailable_reason: str) -> tuple[TrainDelaySampler | None, tuple]:
    """Choose the most defensible adapter for one Phase 3 estimate.

    Quantile estimates use the frozen piecewise-linear reconstruction;
    mean/sigma estimates use the documented Gaussian approximation.
    Anything unusable, mismatched or non-finite returns no sampler and an
    explicit reason — never a zero-delay substitute.
    """
    if estimate is None:
        return None, (unavailable_reason, "no_estimate")
    if not estimate.usable:
        return None, (unavailable_reason, *estimate.reasons)
    if estimate.train_role != expected_role or estimate.event != expected_event:
        return None, (unavailable_reason, "train_role_event_mismatch")
    quants = (estimate.q10_minutes, estimate.q50_minutes, estimate.q90_minutes)
    if all(q is not None for q in quants):
        assert estimate.q10_minutes is not None and estimate.q50_minutes is not None
        assert estimate.q90_minutes is not None
        if not all(_finite_number(q) for q in quants):
            return None, (unavailable_reason, "non_finite_quantiles")
        if not (estimate.q10_minutes <= estimate.q50_minutes <= estimate.q90_minutes):
            return None, (unavailable_reason, "unordered_quantiles")
        return TrainDelaySampler(
            train_role=estimate.train_role, event=estimate.event,
            family=FAMILY_QUANTILE, method=estimate.method,
            mean_minutes=estimate.mean_minutes, sigma_minutes=estimate.sigma_minutes,
            q10_minutes=estimate.q10_minutes, q50_minutes=estimate.q50_minutes,
            q90_minutes=estimate.q90_minutes,
            provenance=estimate.mean_provenance.value if estimate.mean_provenance else "ESTIMATED",
            confidence=estimate.confidence.value,
            observation_id=estimate.observation_id, profile_id=estimate.profile_id), ()
    if estimate.mean_minutes is None or not _finite_number(estimate.mean_minutes):
        return None, (unavailable_reason, "no_usable_delay_mean")
    if estimate.sigma_minutes is None or not _finite_number(estimate.sigma_minutes) \
            or estimate.sigma_minutes < 0:
        return None, (unavailable_reason, "no_usable_delay_sigma")
    return TrainDelaySampler(
        train_role=estimate.train_role, event=estimate.event,
        family=FAMILY_NORMAL, method=estimate.method,
        mean_minutes=float(estimate.mean_minutes),
        sigma_minutes=float(estimate.sigma_minutes),
        q10_minutes=None, q50_minutes=None, q90_minutes=None,
        provenance=estimate.mean_provenance.value if estimate.mean_provenance else "ESTIMATED",
        confidence=estimate.confidence.value,
        observation_id=estimate.observation_id, profile_id=estimate.profile_id), ()


@dataclasses.dataclass(frozen=True)
class PairedDelaySamples:
    """Audited same-service-date (D1 arrival, D2 departure) delay pairs.

    Pairs are matched by service date only; they preserve observed
    same-day association without claiming a causal joint model.
    """

    train1_number: str
    train2_number: str
    station_code: str
    date_from: dt.date
    date_to: dt.date
    pairs: tuple
    provenance: str
    source_description: str

    def __post_init__(self) -> None:
        if not self.pairs:
            raise RiskError("paired samples must be non-empty")
        for pair in self.pairs:
            if not isinstance(pair, (tuple, list)) or len(pair) != 2 \
                    or not all(_finite_number(v) for v in pair):
                raise RiskError("each pair must hold two finite delays")

    @property
    def pair_hash(self) -> str:
        canonical = json.dumps(
            {"t1": self.train1_number, "t2": self.train2_number,
             "stn": self.station_code,
             "from": self.date_from.isoformat(), "to": self.date_to.isoformat(),
             "pairs": [[float(a), float(b)] for a, b in self.pairs]},
            sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclasses.dataclass(frozen=True)
class RiskInputs:
    """Complete prediction-driving inputs for one P(miss) evaluation."""

    train1: DelayEstimate | None
    train2: DelayEstimate | None
    transfer: TransferDistribution
    scheduled_arrival_1_utc: dt.datetime
    scheduled_departure_2_utc: dt.datetime
    boarding_cutoff_seconds: int = 180
    n_samples: int = MONTE_CARLO_SAMPLES
    min_valid_samples: int = MIN_VALID_MONTE_CARLO_SAMPLES
    seed: int = 0
    dependence: str = SAMPLING_INDEPENDENT
    paired: PairedDelaySamples | None = None
    # Optional explicit runtime identity for replay records. None resolves
    # to the live interpreter; an explicit value must describe the runtime
    # that actually produced the result.
    runtime_implementation: str | None = None
    runtime_version: str | None = None


@dataclasses.dataclass(frozen=True)
class ConnectionRisk:
    """One reproducible joint Monte Carlo connection-risk result."""

    usable: bool
    p_miss: float | None
    n_samples: int
    n_valid: int
    n_missed: int
    invalid_reasons: dict
    mc_standard_error: float | None
    mc_upper_bound_95: float | None
    mc_bound_method: str | None
    seed: int
    runtime_implementation: str
    runtime_version: str
    rng_algorithm: str
    dependence: str
    train1_summary: dict
    train2_summary: dict
    transfer_summary: dict
    provenances: dict
    overall_provenance: str
    overall_confidence: str
    reasons: tuple
    evaluated_input_hash: str
    model_version: str = RISK_MODEL_VERSION


def _runtime_identity(inputs: RiskInputs) -> tuple[str, str]:
    """Resolve the recorded runtime identity for this evaluation."""
    import platform
    implementation = inputs.runtime_implementation
    if implementation is None:
        implementation = platform.python_implementation()
    version = inputs.runtime_version
    if version is None:
        version = platform.python_version()
    if not implementation or not version:
        raise RiskError("runtime identity must be non-empty")
    return implementation, version


def _validate_inputs(inputs: RiskInputs) -> tuple[dt.datetime, dt.datetime]:
    if inputs.transfer is None:
        raise RiskError("transfer distribution is required")
    if inputs.transfer.family != "LOGNORMAL":
        raise RiskError(f"unsupported transfer family {inputs.transfer.family!r}")
    a1 = ensure_utc(inputs.scheduled_arrival_1_utc, "scheduled_arrival_1_utc")
    d2 = ensure_utc(inputs.scheduled_departure_2_utc, "scheduled_departure_2_utc")
    if d2 <= a1:
        raise RiskError("scheduled Train 2 departure must be after "
                        "scheduled Train 1 arrival")
    if isinstance(inputs.boarding_cutoff_seconds, bool) \
            or not isinstance(inputs.boarding_cutoff_seconds, int):
        raise RiskError("boarding cutoff must be an integer number of seconds")
    if inputs.boarding_cutoff_seconds < 0:
        raise RiskError("boarding cutoff must be non-negative")
    if not isinstance(inputs.n_samples, int) or isinstance(inputs.n_samples, bool) \
            or inputs.n_samples < 1:
        raise RiskError("sample count must be a positive integer")
    if not isinstance(inputs.min_valid_samples, int) \
            or isinstance(inputs.min_valid_samples, bool) \
            or not 1 <= inputs.min_valid_samples <= inputs.n_samples:
        raise RiskError("minimum valid samples must satisfy 1 <= min <= n_samples")
    if not isinstance(inputs.seed, int) or isinstance(inputs.seed, bool):
        raise RiskError("seed must be an integer")
    if inputs.dependence not in (SAMPLING_INDEPENDENT, SAMPLING_PAIRED):
        raise RiskError(f"unknown dependence mode {inputs.dependence!r}")
    if inputs.dependence == SAMPLING_PAIRED and inputs.paired is None:
        raise RiskError("paired dependence requires paired samples")
    if inputs.dependence != SAMPLING_PAIRED and inputs.paired is not None:
        raise RiskError("paired samples supplied without paired dependence mode")
    return a1, d2


def _summarize_sampler(sampler: TrainDelaySampler | None,
                       estimate: DelayEstimate | None) -> dict:
    if sampler is None:
        return {"available": False,
                "reasons": list(estimate.reasons) if estimate is not None else ["no_estimate"]}
    return {"available": True, "family": sampler.family, "method": sampler.method,
            "mean_minutes": sampler.mean_minutes, "sigma_minutes": sampler.sigma_minutes,
            "q10_minutes": sampler.q10_minutes, "q50_minutes": sampler.q50_minutes,
            "q90_minutes": sampler.q90_minutes, "provenance": sampler.provenance,
            "confidence": sampler.confidence, "observation_id": sampler.observation_id,
            "profile_id": sampler.profile_id}


def _input_hash(payload: dict) -> str:
    return hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=True, default=str).encode("utf-8")).hexdigest()


def evaluate_connection(inputs: RiskInputs) -> ConnectionRisk:
    """Run the joint Monte Carlo evaluation for one connection.

    CALLER PRECONDITION (not validated here): both DelayEstimates must
    already be selected for the intended connection legs — correct train
    number, namespaced train-run identity, service date, transfer
    station, applicable stop sequence, role/provenance, and freshness and
    quality eligibility under the Phase 3 contract. The engine checks
    only the (train_role, event) slot and estimate usability; hashed
    profile/observation lineage aids audit but does not independently
    establish run, date or station correctness. Passing estimates scoped
    to another run, date or station silently computes the wrong
    connection's risk.

    Returns an unusable result with explicit reasons (never a fabricated
    P(miss)) when any essential input is missing or invalid, or when too
    few draws survive validation.
    """
    a1, d2 = _validate_inputs(inputs)
    runtime_impl, runtime_ver = _runtime_identity(inputs)
    cutoff = dt.timedelta(seconds=inputs.boarding_cutoff_seconds)
    sampler1, reasons1 = select_sampler(
        inputs.train1, expected_role="TRAIN1", expected_event="ARRIVAL",
        unavailable_reason="TRAIN1_ARRIVAL_DELAY_UNAVAILABLE")
    sampler2, reasons2 = select_sampler(
        inputs.train2, expected_role="TRAIN2", expected_event="DEPARTURE",
        unavailable_reason="TRAIN2_DEPARTURE_DELAY_UNAVAILABLE")

    if inputs.dependence == SAMPLING_PAIRED and inputs.paired is not None:
        pair_scope = {
            "available": True, "family": FAMILY_PAIRED,
            "train1_number": inputs.paired.train1_number,
            "train2_number": inputs.paired.train2_number,
            "station_code": inputs.paired.station_code,
            "date_from": inputs.paired.date_from.isoformat(),
            "date_to": inputs.paired.date_to.isoformat(),
            "n_pairs": len(inputs.paired.pairs),
            "pair_hash": inputs.paired.pair_hash,
            "provenance": inputs.paired.provenance,
            "source_description": inputs.paired.source_description,
        }
        train1_summary = {**pair_scope, "train_role": "TRAIN1", "event": "ARRIVAL"}
        train2_summary = {**pair_scope, "train_role": "TRAIN2", "event": "DEPARTURE"}
        pair_provenance = inputs.paired.provenance
    else:
        train1_summary = _summarize_sampler(sampler1, inputs.train1)
        train2_summary = _summarize_sampler(sampler2, inputs.train2)
        pair_provenance = None
    transfer_summary = {
        "family": inputs.transfer.family,
        "mu_log": inputs.transfer.mu_log, "sigma_log": inputs.transfer.sigma_log,
        "mean_seconds": inputs.transfer.mean_seconds,
        "stddev_seconds": inputs.transfer.stddev_seconds,
        "config_version": inputs.transfer.config_version,
        "station_code": inputs.transfer.station_code,
        "platform_case": inputs.transfer.platform_case,
        "familiarity": inputs.transfer.familiarity,
        "extra_time_required": inputs.transfer.extra_time_required,
        "assumptions": list(inputs.transfer.assumptions),
        "provenance": inputs.transfer.provenance,
    }
    provenances = {
        "train1": (sampler1.provenance if sampler1
                   else (pair_provenance or "ESTIMATED")),
        "train2": (sampler2.provenance if sampler2
                   else (pair_provenance or "ESTIMATED")),
        "transfer": inputs.transfer.provenance}
    overall_provenance = min(provenances.values(),
                             key=lambda p: _PROVENANCE_RANK.get(p, -1))
    degraded_transfer = bool(inputs.transfer.degraded)
    high_inputs = (sampler1 is not None and sampler1.confidence == "HIGH"
                   and sampler2 is not None and sampler2.confidence == "HIGH")
    overall_confidence = "HIGH" if (high_inputs and not degraded_transfer) else "DEGRADED"

    hash_payload = {
        "model_version": RISK_MODEL_VERSION,
        "scheduled_arrival_1_utc": a1.isoformat(),
        "scheduled_departure_2_utc": d2.isoformat(),
        "boarding_cutoff_seconds": inputs.boarding_cutoff_seconds,
        "n_samples": inputs.n_samples, "seed": inputs.seed,
        "rng_algorithm": RNG_ALGORITHM,
        "runtime_implementation": runtime_impl,
        "runtime_version": runtime_ver,
        "dependence": inputs.dependence,
        "train1": train1_summary, "train2": train2_summary,
        "transfer": transfer_summary,
        "paired_hash": inputs.paired.pair_hash if inputs.paired else None,
    }
    evaluated_hash = _input_hash(hash_payload)

    base = dict(n_samples=inputs.n_samples, seed=inputs.seed,
                runtime_implementation=runtime_impl,
                runtime_version=runtime_ver,
                rng_algorithm=RNG_ALGORITHM, dependence=inputs.dependence,
                train1_summary=train1_summary, train2_summary=train2_summary,
                transfer_summary=transfer_summary, provenances=provenances,
                overall_provenance=overall_provenance,
                overall_confidence=overall_confidence,
                evaluated_input_hash=evaluated_hash)
    zero_invalid = {REASON_NON_FINITE_DELAY: 0,
                    REASON_NON_POSITIVE_TRANSFER: 0,
                    REASON_NON_FINITE_DERIVED_INSTANT: 0}

    unusable: list = []
    if inputs.dependence == SAMPLING_PAIRED:
        # Paired mode draws both train delays from the audited pair list;
        # per-train DelayEstimates are not required and must not be
        # fabricated to satisfy the independent-mode path.
        pass
    else:
        if sampler1 is None:
            unusable.extend(reasons1)
        if sampler2 is None:
            unusable.extend(reasons2)
    if unusable:
        return ConnectionRisk(usable=False, p_miss=None, n_valid=0, n_missed=0,
                              invalid_reasons=dict(zero_invalid),
                              mc_standard_error=None,
                              mc_upper_bound_95=None, mc_bound_method=None,
                              reasons=tuple(unusable), **base)

    rng = random.Random(inputs.seed)
    pairs = list(inputs.paired.pairs) if inputs.paired is not None else None
    missed = 0
    valid = 0
    invalid = dict(zero_invalid)
    for _ in range(inputs.n_samples):
        if pairs is not None:
            idx = min(int(rng.random() * len(pairs)), len(pairs) - 1)
            d1, d2_delay = pairs[idx]
            u_t = rng.random()
        else:
            d1 = sampler1.sample_delay_minutes(rng.random())
            d2_delay = sampler2.sample_delay_minutes(rng.random())
            u_t = rng.random()
        if not _finite_number(d1) or not _finite_number(d2_delay):
            invalid[REASON_NON_FINITE_DELAY] += 1
            continue
        t_seconds = sample_transfer_seconds(inputs.transfer, u_t)
        if not _finite_number(t_seconds) or t_seconds <= 0:
            invalid[REASON_NON_POSITIVE_TRANSFER] += 1
            continue
        try:
            arrival_1 = a1 + dt.timedelta(minutes=float(d1))
            departure_2 = d2 + dt.timedelta(minutes=float(d2_delay))
            required_end = arrival_1 + dt.timedelta(seconds=float(t_seconds))
            latest_end = departure_2 - cutoff
        except (OverflowError, ValueError):
            invalid[REASON_NON_FINITE_DERIVED_INSTANT] += 1
            continue
        valid += 1
        if required_end > latest_end:
            missed += 1

    if valid < inputs.min_valid_samples:
        return ConnectionRisk(usable=False, p_miss=None, n_valid=valid,
                              n_missed=missed, invalid_reasons=invalid,
                              mc_standard_error=None,
                              mc_upper_bound_95=None, mc_bound_method=None,
                              reasons=(REASON_MIN_VALID_UNMET,), **base)
    p_miss = missed / valid
    mc_se = math.sqrt(p_miss * (1.0 - p_miss) / valid) if valid else 0.0
    # Exact one-sided binomial upper bound at the degenerate sampling-error
    # endpoints only. Interior counts keep the plug-in standard error and
    # no bound; unusable results carry neither.
    upper_95: float | None = None
    bound_method: str | None = None
    bound_reasons: tuple = ()
    if missed == 0:
        upper_95 = 1.0 - (1.0 - MC_BOUND_CONFIDENCE) ** (1.0 / valid)
        bound_method = MC_BOUND_METHOD
        bound_reasons = (REASON_ZERO_MISS_BOUND,)
    elif missed == valid:
        upper_95 = 1.0
        bound_method = MC_BOUND_METHOD
        bound_reasons = (REASON_ALL_MISS_BOUND,)
    return ConnectionRisk(usable=True, p_miss=p_miss, n_valid=valid,
                          n_missed=missed, invalid_reasons=invalid,
                          mc_standard_error=mc_se,
                          mc_upper_bound_95=upper_95,
                          mc_bound_method=bound_method,
                          reasons=("sampling_dependence_" + inputs.dependence.lower(),
                                   *bound_reasons),
                          **base)


# New corridor default config version (INDEPENDENT remains the engine
# default and stays selectable). Values are measured where stated;
# association is observed, not a calibrated joint model.
CORRIDOR_RISK_CONFIG_V2 = {
    "version": "CORRIDOR_RISK_CONFIG_V2",
    "dependence": SAMPLING_PAIRED,
    "train2_sigma_minutes": 8.26,
    "train2_sigma_source": "forecast.TRAIN2_FITTED_SIGMA_MINUTES_V2 "
                           "(69 reported departures)",
    "same_date_association": 0.615,
    "association_source": "59 same-date KPD pairs "
                          "(train-coverage.csv corridor history)",
}


def dependence_sensitivity(train1_estimate, train2_estimate, transfer,
                           scheduled_arrival_1_utc, scheduled_departure_2_utc,
                           paired: PairedDelaySamples,
                           seed: int = 0,
                           spreads=(3.0, 10.0)) -> dict:
    """P(miss) across Train 2 spreads and both dependence modes.

    Same marginal means everywhere; only the Train 2 spread and the
    joint sampler change. Anything unusable is reported with its
    reason, never silently dropped.
    """
    table = {}
    for spread in spreads:
        row = {}
        varied = dataclasses.replace(train2_estimate,
                                     sigma_minutes=float(spread))
        independent = evaluate_connection(RiskInputs(
            train1=train1_estimate, train2=varied, transfer=transfer,
            scheduled_arrival_1_utc=scheduled_arrival_1_utc,
            scheduled_departure_2_utc=scheduled_departure_2_utc,
            seed=seed, dependence=SAMPLING_INDEPENDENT))
        joint = evaluate_connection(RiskInputs(
            train1=train1_estimate, train2=varied, transfer=transfer,
            scheduled_arrival_1_utc=scheduled_arrival_1_utc,
            scheduled_departure_2_utc=scheduled_departure_2_utc,
            seed=seed, dependence=SAMPLING_PAIRED, paired=paired))
        row["independent"] = {
            "usable": independent.usable, "p_miss": independent.p_miss,
            "reasons": list(independent.reasons)}
        row["paired"] = {
            "usable": joint.usable, "p_miss": joint.p_miss,
            "reasons": list(joint.reasons)}
        table[str(spread)] = row
    return {"config_version": CORRIDOR_RISK_CONFIG_V2["version"],
            "seed": seed, "by_spread": table}
