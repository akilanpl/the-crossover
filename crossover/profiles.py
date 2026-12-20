"""Historical delay profiles: reproducible empirical baselines (Phase 3).

A profile summarizes audited reported delays for one scoped
train/station/event cohort. Quantiles use documented linear interpolation
(QUANTILE_LINEAR_INTERPOLATION_V1); no arrival/departure mixing, no
cross-run or cross-station pooling, no estimated-or-missing values passed
off as reported.

Support rule: means/medians need >= 1 observation; q10/q90 need >= 5.
Below support, counts are still recorded but quantiles are None and L1
falls back explicitly.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import json
import statistics

from crossover.history import (
    APPROVED_CONFIG,
    ARRIVAL,
    DATASET_ID,
    DATASET_LICENCE,
    DEPARTURE,
    DelaySample,
)

PROFILE_TRANSFORM_VERSION = "HISTORICAL_QUANTILE_PROFILE_V1"
QUANTILE_METHOD = "QUANTILE_LINEAR_INTERPOLATION_V1"
MIN_SUPPORT_QUANTILES = 5


class ProfileError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class ProfileScope:
    """Exact cohort identity: train, station visit, event, dates, source."""

    train_number: str
    operator_namespace: str
    provider_namespace: str
    station_code: str
    stop_sequence: int
    event: str
    date_from: dt.date
    date_to: dt.date
    dataset_revision: str
    dataset_config: str = APPROVED_CONFIG
    transform_version: str = PROFILE_TRANSFORM_VERSION

    def __post_init__(self) -> None:
        if not self.train_number or not self.station_code:
            raise ValueError("profile scope requires train and station")
        if self.event not in (ARRIVAL, DEPARTURE):
            raise ValueError("profile event must be ARRIVAL or DEPARTURE")
        if isinstance(self.stop_sequence, bool) or self.stop_sequence < 0:
            raise ValueError("stop sequence must be a non-negative integer")
        for field in ("date_from", "date_to"):
            value = getattr(self, field)
            if isinstance(value, dt.datetime) or not isinstance(value, dt.date):
                raise ValueError("profile dates must be dates")
        if self.date_from > self.date_to:
            raise ValueError("profile date_from must not exceed date_to")
        if not self.dataset_revision:
            raise ValueError("profile requires a pinned dataset revision")

    def canonical(self) -> dict:
        return {
            "dataset": DATASET_ID,
            "licence": DATASET_LICENCE,
            "config": self.dataset_config,
            "revision": self.dataset_revision,
            "transform": self.transform_version,
            "train_number": self.train_number,
            "operator_namespace": self.operator_namespace,
            "provider_namespace": self.provider_namespace,
            "station_code": self.station_code,
            "stop_sequence": self.stop_sequence,
            "event": self.event,
            "date_from": self.date_from.isoformat(),
            "date_to": self.date_to.isoformat(),
        }


def quantile_linear(sorted_values: list[float], prob: float) -> float:
    """Linear-interpolation quantile (numpy 'linear'/type-7 equivalent)."""
    if not sorted_values:
        raise ProfileError("no values for quantile")
    if not 0.0 <= prob <= 1.0:
        raise ProfileError("quantile probability must be in [0, 1]")
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    rank = (len(sorted_values) - 1) * prob
    low = int(rank)
    high = min(low + 1, len(sorted_values) - 1)
    frac = rank - low
    return float(sorted_values[low] + (sorted_values[high] - sorted_values[low]) * frac)


@dataclasses.dataclass(frozen=True)
class DelayProfile:
    """Aggregate-only profile. No raw rows travel with it."""

    scope: ProfileScope
    n_observed: int
    n_excluded_unreported: int
    n_excluded_missing: int
    mean_minutes: float | None
    variance_minutes: float | None
    median_minutes: float | None
    q10_minutes: float | None
    q50_minutes: float | None
    q90_minutes: float | None
    min_minutes: int | None
    max_minutes: int | None
    profile_id: str = ""
    note: str = ""

    def has_quantile_support(self) -> bool:
        return (self.q10_minutes is not None and self.q50_minutes is not None
                and self.q90_minutes is not None)


SIMULATED_REVISIONS = frozenset({"corridor_sim_v1"})


def build_profile(scope: ProfileScope, samples: list[DelaySample],
                  filter_report: dict | None = None) -> DelayProfile:
    """Build a profile from audited samples strictly inside the scope."""
    for sample in samples:
        if sample.dataset_revision in SIMULATED_REVISIONS \
                or sample.dataset_revision.upper().startswith("SIM"):
            raise ProfileError(
                "SIMULATED samples must never enter real profiles")
        if (sample.train_number != scope.train_number
                or sample.station_code != scope.station_code
                or sample.event != scope.event
                or sample.stop_sequence != scope.stop_sequence):
            raise ProfileError("sample outside profile scope")
        if not (scope.date_from <= sample.service_date <= scope.date_to):
            raise ProfileError("sample outside profile date range")
        if not sample.reported:
            raise ProfileError("only reported samples may enter a profile")
    delays = sorted(s.delay_minutes for s in samples)
    n = len(delays)
    report = filter_report or {}
    if n == 0:
        mean = variance = median = q10 = q50 = q90 = None
    else:
        mean = statistics.fmean(delays)
        variance = statistics.variance(delays) if n > 1 else 0.0
        median = q50 = quantile_linear(delays, 0.5)
        if n >= MIN_SUPPORT_QUANTILES:
            q10 = quantile_linear(delays, 0.1)
            q90 = quantile_linear(delays, 0.9)
        else:
            q10 = q90 = None
    digest = hashlib.sha256(json.dumps(
        {**scope.canonical(), "n_observed": n,
         "q10": q10, "q50": q50, "q90": q90},
        sort_keys=True).encode("utf-8")).hexdigest()
    return DelayProfile(
        scope=scope, n_observed=n,
        n_excluded_unreported=int(report.get("excluded_unreported", 0)),
        n_excluded_missing=int(report.get("excluded_missing_delay", 0))
        + int(report.get("excluded_invalid_row", 0)),
        mean_minutes=mean, variance_minutes=variance,
        median_minutes=median, q10_minutes=q10, q50_minutes=q50,
        q90_minutes=q90,
        min_minutes=delays[0] if delays else None,
        max_minutes=delays[-1] if delays else None,
        profile_id=f"hqp-{digest[:16]}")
