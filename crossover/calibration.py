"""Prediction-quality measurement and gated calibration.

Two problems stay separate, as the frozen contracts require:

A. Train-delay distribution checks (quantile coverage, pinball loss)
   against reported historical observations.
B. Connection-miss probability calibration, which needs genuine,
   independently observed connection outcomes — never SIMULATED or
   REPLAY predictions, never the model's own forecasts as labels.

Calibrators carry explicit minimum-sample gates and refuse to fit
below them. `CALIBRATION_VERSION` and the training manifest travel
with every fitted artifact so a deployed pipeline can state exactly
what a number is. Nothing here flips any result to CALIBRATED on
its own; promotion requires held-out evidence reviewed against
these same metrics.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import math

CALIBRATION_VERSION = "CALIBRATION_V1"
MIN_OUTCOMES_PLATT = 30
MIN_OUTCOMES_ISOTONIC = 100


def brier_score(probabilities: list, labels: list) -> float:
    """Mean squared error between forecast probability and 0/1 label."""
    _check_pairs(probabilities, labels)
    return sum((p - y) ** 2 for p, y in zip(probabilities, labels)) / len(
        labels)


def log_loss(probabilities: list, labels: list) -> float:
    """Binary log loss with epsilon clipping (never log(0))."""
    _check_pairs(probabilities, labels)
    eps = 1e-12
    total = 0.0
    for p, y in zip(probabilities, labels):
        q = min(max(p, eps), 1.0 - eps)
        total += -(y * math.log(q) + (1 - y) * math.log(1 - q))
    return total / len(labels)


def reliability_table(probabilities: list, labels: list,
                       bins: int = 10) -> list:
    """Per-bin mean forecast, empirical rate and count (ECE input)."""
    _check_pairs(probabilities, labels)
    if bins < 1:
        raise ValueError("bins must be positive")
    edges = [i / bins for i in range(bins + 1)]
    table = []
    for low, high in zip(edges, edges[1:]):
        idx = [i for i, p in enumerate(probabilities)
               if (low <= p < high) or (high == 1.0 and p == 1.0)]
        if not idx:
            table.append({"bin": [low, high], "mean_forecast": None,
                          "empirical_rate": None, "count": 0})
            continue
        mean_p = sum(probabilities[i] for i in idx) / len(idx)
        rate = sum(labels[i] for i in idx) / len(idx)
        table.append({"bin": [low, high], "mean_forecast": mean_p,
                      "empirical_rate": rate, "count": len(idx)})
    return table


def expected_calibration_error(probabilities: list, labels: list,
                               bins: int = 10) -> float:
    """Count-weighted mean |forecast - empirical| across bins."""
    table = reliability_table(probabilities, labels, bins)
    total = sum(row["count"] for row in table)
    if not total:
        raise ValueError("no observations")
    return sum(abs(row["mean_forecast"] - row["empirical_rate"])
               * row["count"] for row in table
               if row["count"]) / total


def pinball_loss(quantile: float, forecast: float, actual: float) -> float:
    """Asymmetric quantile loss; q=0.5 equals half the absolute error."""
    if not 0.0 < quantile < 1.0:
        raise ValueError("quantile must be in (0, 1)")
    error = actual - forecast
    return (quantile * error if error >= 0
            else (quantile - 1.0) * error)


def quantile_coverage(forecasts: list, actuals: list,
                      quantile: float) -> float:
    """Fraction of actuals at or below the forecast quantile."""
    if len(forecasts) != len(actuals) or not actuals:
        raise ValueError("forecasts and actuals must be non-empty pairs")
    return sum(1 for f, a in zip(forecasts, actuals) if a <= f) / len(
        actuals)


def _check_pairs(probabilities: list, labels: list) -> None:
    if len(probabilities) != len(labels) or not labels:
        raise ValueError("probabilities and labels must be non-empty pairs")
    for p, y in zip(probabilities, labels):
        if not isinstance(p, (int, float)) or not math.isfinite(p):
            raise ValueError("probabilities must be finite numbers")
        if not 0.0 <= p <= 1.0:
            raise ValueError("probabilities must lie in [0, 1]")
        if y not in (0, 1):
            raise ValueError("labels must be 0 or 1")


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    ex = math.exp(x)
    return ex / (1.0 + ex)


@dataclasses.dataclass(frozen=True)
class CalibratorResult:
    """A fitted calibrator plus the evidence that justifies it."""

    method: str  # "platt" | "isotonic"
    version: str
    intercept: float
    slope: float
    thresholds: tuple
    values: tuple
    n_outcomes: int
    positive_rate: float
    train_manifest_hash: str
    heldout_brier: float | None = None
    heldout_brier_baseline: float | None = None


def manifest_hash(entries: list) -> str:
    """Stable hash over training-manifest entries (dicts)."""
    canonical = json.dumps(entries, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def fit_platt(probabilities: list, labels: list,
              manifest: list, provenance: str = "LIVE") -> CalibratorResult:
    """1-D logistic (Platt) scaling with a minimum-sample gate.

    Refuses below MIN_OUTCOMES_PLATT or single-class input, and
    refuses REPLAY/SIMULATED labels outright: a calibrator fitted on
    replay or synthetic labels would launder the model's own
    assumptions into a calibration claim. Returns intercept/slope
    mapping raw p -> calibrated q via the logit transform; never
    claims held-out performance (fields stay None until
    `evaluate_calibrator` fills them).
    """
    if provenance != "LIVE":
        raise ValueError(
            "calibration requires genuine LIVE outcome labels, "
            f"not {provenance}")
    _check_pairs(probabilities, labels)
    if len(labels) < MIN_OUTCOMES_PLATT:
        raise ValueError(
            f"platt needs at least {MIN_OUTCOMES_PLATT} outcomes")
    if len(set(labels)) < 2:
        raise ValueError("platt needs both outcome classes")
    eps = 1e-6
    xs = [math.log(min(max(p, eps), 1 - eps) / (1 - min(max(p, eps),
                                                       1 - eps)))
          for p in probabilities]
    intercept, slope = 0.0, 1.0
    for _ in range(200):
        grad_b = grad_m = curv_b = curv_m = curv_bm = 0.0
        for x, y in zip(xs, labels):
            q = _sigmoid(intercept + slope * x)
            w = q * (1 - q)
            grad_b += q - y
            grad_m += (q - y) * x
            curv_b += w
            curv_m += w * x * x
            curv_bm += w * x
        det = curv_b * curv_m - curv_bm * curv_bm + 1e-9
        step_b = (curv_m * grad_b - curv_bm * grad_m) / det
        step_m = (curv_b * grad_m - curv_bm * grad_b) / det
        intercept -= step_b
        slope -= step_m
        if abs(step_b) + abs(step_m) < 1e-9:
            break
    return CalibratorResult(
        method="platt", version=CALIBRATION_VERSION,
        intercept=intercept, slope=slope, thresholds=(), values=(),
        n_outcomes=len(labels),
        positive_rate=sum(labels) / len(labels),
        train_manifest_hash=manifest_hash(manifest))


def apply_platt(calibrator: CalibratorResult,
                probability: float) -> float:
    """Map one raw probability through a fitted Platt calibrator."""
    if calibrator.method != "platt":
        raise ValueError("not a platt calibrator")
    if not 0.0 <= probability <= 1.0:
        raise ValueError("probability must lie in [0, 1]")
    eps = 1e-6
    q = min(max(probability, eps), 1 - eps)
    logit = math.log(q / (1 - q))
    return _sigmoid(calibrator.intercept + calibrator.slope * logit)


def evaluate_calibrator(calibrator: CalibratorResult,
                        probabilities: list, labels: list,
                        apply) -> CalibratorResult:
    """Held-out check: calibrated Brier vs raw Brier baseline."""
    _check_pairs(probabilities, labels)
    calibrated = [apply(calibrator, p) for p in probabilities]
    return dataclasses.replace(
        calibrator, heldout_brier=brier_score(calibrated, labels),
        heldout_brier_baseline=brier_score(probabilities, labels))
