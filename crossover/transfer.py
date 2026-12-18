"""Passenger transfer-time distribution (Phase 4).

Frozen-spec implementation (foundation §5, data-contracts):

- Transfer duration follows a LogNormal distribution so samples are
  strictly positive. Log-space parameters (`mu_log`, `sigma_log`) and
  the arithmetic mean/std summary are persisted in seconds.
- Station/platform route, familiarity and extra-time preference
  determine the arithmetic mean `m` and std `s` through an explicit,
  versioned configuration table. Unknown or changed platforms widen
  `s`; they are never silently treated as the same platform.
- Station-specific parameter estimation is Phase 6 work. Every value in
  the V1 table is a labelled configuration assumption (provenance
  ESTIMATED), never measured station data.

No empirical transfer-time observations exist in this project, so no
output here may be labelled historical or calibrated.
"""
from __future__ import annotations

import dataclasses
import math
import statistics

TRANSFER_PROFILE_VERSION = "TRANSFER_PROFILE_V1"
TRANSFER_DISTRIBUTION_FAMILY = "LOGNORMAL"

FAMILIARITY_REGULAR = "REGULAR"
FAMILIARITY_OCCASIONAL = "OCCASIONAL"
FAMILIARITY_FIRST_TIME = "FIRST_TIME"
FAMILIARITIES = (FAMILIARITY_REGULAR, FAMILIARITY_OCCASIONAL, FAMILIARITY_FIRST_TIME)

PLATFORM_SAME = "SAME_PLATFORM"
PLATFORM_CROSS = "CROSS_PLATFORM"
PLATFORM_UNKNOWN = "UNKNOWN_PLATFORM"

# Explicit assumption: extra-time toggle adds this many seconds to the
# arithmetic mean. The frozen spec defines no minute value; this default
# is configurable and recorded on every output.
EXTRA_TIME_MEAN_SECONDS = 300.0

# Versioned configuration assumptions: (arithmetic mean seconds,
# arithmetic std-dev seconds) per (platform case, familiarity).
# Same-platform is tightest; changed platforms widen; unknown platforms
# widen most. These are engineering assumptions, not measurements.
TRANSFER_TABLE_SECONDS: dict = {
    (PLATFORM_SAME, FAMILIARITY_REGULAR): (240.0, 90.0),
    (PLATFORM_SAME, FAMILIARITY_OCCASIONAL): (330.0, 120.0),
    (PLATFORM_SAME, FAMILIARITY_FIRST_TIME): (450.0, 150.0),
    (PLATFORM_CROSS, FAMILIARITY_REGULAR): (360.0, 150.0),
    (PLATFORM_CROSS, FAMILIARITY_OCCASIONAL): (480.0, 180.0),
    (PLATFORM_CROSS, FAMILIARITY_FIRST_TIME): (600.0, 210.0),
    (PLATFORM_UNKNOWN, FAMILIARITY_REGULAR): (360.0, 240.0),
    (PLATFORM_UNKNOWN, FAMILIARITY_OCCASIONAL): (480.0, 270.0),
    (PLATFORM_UNKNOWN, FAMILIARITY_FIRST_TIME): (600.0, 300.0),
}


class TransferError(Exception):
    pass


def classify_platform_case(arrival_platform: str, departure_platform: str) -> tuple[str, tuple]:
    """Classify the platform path without inventing a known pair.

    SAME_PLATFORM only when both platforms are known non-empty and
    exactly equal (case-insensitive). Anything else with both known is
    CROSS_PLATFORM; any missing side is UNKNOWN_PLATFORM with an
    explicit widening reason.
    """
    arr = (arrival_platform or "").strip()
    dep = (departure_platform or "").strip()
    if not arr or not dep:
        return PLATFORM_UNKNOWN, ("unknown_platform_widened",)
    if arr.lower() == dep.lower():
        return PLATFORM_SAME, ()
    return PLATFORM_CROSS, ()


def lognormal_params(mean_seconds: float, stddev_seconds: float) -> tuple[float, float]:
    """Convert arithmetic (m, s) to LogNormal (mu_log, sigma_log).

    Frozen-spec formulas: sigma_log^2 = ln(1 + (s/m)^2),
    mu_log = ln(m) - sigma_log^2/2.
    """
    for name, value in (("mean_seconds", mean_seconds), ("stddev_seconds", stddev_seconds)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            raise TransferError(f"{name} must be finite, got {value!r}")
    if mean_seconds <= 0:
        raise TransferError(f"mean_seconds must be positive, got {mean_seconds!r}")
    if stddev_seconds <= 0:
        raise TransferError(f"stddev_seconds must be positive, got {stddev_seconds!r}")
    var_log = math.log1p((stddev_seconds / mean_seconds) ** 2)
    sigma_log = math.sqrt(var_log)
    mu_log = math.log(mean_seconds) - var_log / 2.0
    return mu_log, sigma_log


@dataclasses.dataclass(frozen=True)
class TransferInputs:
    """Passenger transfer inputs for one journey's transfer leg."""

    station_code: str
    familiarity: str
    extra_time_required: bool
    arrival_platform: str = ""
    departure_platform: str = ""


@dataclasses.dataclass(frozen=True)
class TransferDistribution:
    """LogNormal transfer-time distribution with full assumption lineage."""

    family: str
    mu_log: float
    sigma_log: float
    mean_seconds: float
    stddev_seconds: float
    config_version: str
    provenance: str
    station_code: str
    platform_case: str
    familiarity: str
    extra_time_required: bool
    degraded: bool
    assumptions: tuple = ()
    reasons: tuple = ()


def build_transfer_distribution(inputs: TransferInputs, *,
                                extra_time_mean_seconds: float = EXTRA_TIME_MEAN_SECONDS,
                                config_version: str = TRANSFER_PROFILE_VERSION
                                ) -> TransferDistribution:
    """Build the V1 LogNormal transfer distribution for one passenger leg.

    Missing platforms degrade to UNKNOWN_PLATFORM (widest sigma) with an
    explicit reason; invalid familiarity or non-positive table/config
    values fail closed. The output is always assumption-based
    (provenance ESTIMATED, degraded True) until measured station
    parameters exist (Phase 6).
    """
    if not inputs.station_code:
        raise TransferError("transfer station code is required")
    if inputs.familiarity not in FAMILIARITIES:
        raise TransferError(
            f"familiarity must be one of {FAMILIARITIES}, got {inputs.familiarity!r}")
    if not isinstance(inputs.extra_time_required, bool):
        raise TransferError("extra_time_required must be a boolean")
    platform_case, platform_reasons = classify_platform_case(
        inputs.arrival_platform, inputs.departure_platform)
    try:
        mean_s, std_s = TRANSFER_TABLE_SECONDS[(platform_case, inputs.familiarity)]
    except KeyError as exc:
        raise TransferError(f"no transfer parameters for {platform_case}/"
                            f"{inputs.familiarity}") from exc
    assumptions = [f"config={config_version}",
                   f"platform_case={platform_case}",
                   f"familiarity={inputs.familiarity}"]
    if inputs.extra_time_required:
        if not math.isfinite(extra_time_mean_seconds) or extra_time_mean_seconds < 0:
            raise TransferError("extra-time increment must be finite and non-negative")
        mean_s = mean_s + extra_time_mean_seconds
        assumptions.append(f"extra_time_required_adds_{extra_time_mean_seconds:g}s")
    mu_log, sigma_log = lognormal_params(mean_s, std_s)
    return TransferDistribution(
        family=TRANSFER_DISTRIBUTION_FAMILY,
        mu_log=mu_log, sigma_log=sigma_log,
        mean_seconds=float(mean_s), stddev_seconds=float(std_s),
        config_version=config_version, provenance="ESTIMATED",
        station_code=inputs.station_code, platform_case=platform_case,
        familiarity=inputs.familiarity,
        extra_time_required=inputs.extra_time_required,
        degraded=True,
        assumptions=tuple(assumptions),
        reasons=tuple(platform_reasons))


def sample_transfer_seconds(distribution: TransferDistribution, u: float) -> float:
    """Inverse-CDF LogNormal sample for a uniform draw u in [0, 1).

    u == 0 yields 0.0, which the Monte Carlo engine excludes as
    NON_POSITIVE_TRANSFER. Non-finite or out-of-range u is rejected.
    """
    if isinstance(u, bool) or not isinstance(u, (int, float)) \
            or not math.isfinite(float(u)):
        raise TransferError(f"uniform draw must be finite, got {u!r}")
    if not 0.0 <= float(u) < 1.0:
        raise TransferError(f"uniform draw must satisfy 0 <= u < 1, got {u!r}")
    if distribution.family != TRANSFER_DISTRIBUTION_FAMILY:
        raise TransferError(f"unsupported transfer family {distribution.family!r}")
    if float(u) == 0.0:
        # Limit of the LogNormal inverse-CDF at zero: exact 0.0, which the
        # Monte Carlo engine excludes as NON_POSITIVE_TRANSFER.
        return 0.0
    z = statistics.NormalDist().inv_cdf(float(u))
    return math.exp(distribution.mu_log + distribution.sigma_log * z)
