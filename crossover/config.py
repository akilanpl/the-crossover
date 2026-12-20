"""Single source of truth for decision-driving constants.

Every value below equals the long-standing default previously
duplicated across modules and `.env.example`; a dedicated test
pins them. Optional `CROSSOVER_`-prefixed environment variables
override at process start for experiments — overrides never change
the committed defaults and any decision-driving change still needs
a new versioned method/config per the frozen-spec discipline.
"""
from __future__ import annotations

import os


def _get_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _get_int(name: str, default: int) -> int:
    try:
        return int(float(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


# Alert thresholds (frozen policy defaults).
WATCH_THRESHOLD_CAUTIOUS = _get_float(
    "CROSSOVER_WATCH_CAUTIOUS", 0.20)
WATCH_THRESHOLD_BALANCED = _get_float(
    "CROSSOVER_WATCH_BALANCED", 0.30)
WATCH_THRESHOLD_RELAXED = _get_float(
    "CROSSOVER_WATCH_RELAXED", 0.40)
ACT_NOW_THRESHOLD_CAUTIOUS = _get_float("CROSSOVER_ACT_CAUTIOUS", 0.45)
ACT_NOW_THRESHOLD_BALANCED = _get_float("CROSSOVER_ACT_BALANCED", 0.60)
ACT_NOW_THRESHOLD_RELAXED = _get_float("CROSSOVER_ACT_RELAXED", 0.70)
CLEAR_THRESHOLD = _get_float("CROSSOVER_CLEAR_THRESHOLD", 0.15)
CONFIRMATION_EVALUATIONS = _get_int("CROSSOVER_CONFIRMATIONS", 2)
ALERT_COOLDOWN_SECONDS = _get_int("CROSSOVER_COOLDOWN_SECONDS", 900)

# Sample counts.
MONTE_CARLO_SAMPLES = _get_int("CROSSOVER_MONTE_CARLO_SAMPLES", 2000)
MIN_VALID_MONTE_CARLO_SAMPLES = _get_int(
    "CROSSOVER_MIN_VALID_SAMPLES", 1600)

# Sigma values (provisional assumptions, see module docstrings).
TRAIN1_BASELINE_SIGMA_MINUTES = _get_float(
    "CROSSOVER_TRAIN1_SIGMA", 10.0)
TRAIN2_BASE_SIGMA_MINUTES = _get_float("CROSSOVER_TRAIN2_SIGMA", 3.0)
TRAIN2_UNCERTAINTY_GROWTH_PER_HOUR = _get_float(
    "CROSSOVER_TRAIN2_GROWTH", 4.0)

# Corridor pair registry: ONE entry per pair. Switch pairs by name;
# every consumer (alert_backtest, demo, fixtures) reads from here.
PAIRS = {
    "real": {
        "train1_number": "12243", "train2_number": "12639",
        "origin_code": "MAS", "transfer_station_code": "KPD",
        "destination_code": "SBC", "scheduled_buffer_min": 52,
        "transfer_minutes": 20.0, "cutoff_seconds": 180,
        "history_csv": "local-data/dataset-candidate/train-coverage.csv",
        "provenance": "REPLAY",
    },
    "sim": {
        "train1_number": "SIM-T1", "train2_number": "SIM-T2",
        "origin_code": "S1A", "transfer_station_code": "HUB",
        "destination_code": "S2E", "scheduled_buffer_min": 30,
        "transfer_minutes": 8.0, "cutoff_seconds": 120,
        "sim_root": "data/simulated/corridor_sim_v1",
        "provenance": "SIMULATED",
    },
}


def get_pair(name: str) -> dict:
    """Return a copy of one pair entry; unknown names raise."""
    try:
        return dict(PAIRS[name])
    except KeyError:
        raise ValueError(f"unknown pair: {name}")


# Freshness and buffer rules.
STALE_AFTER_MINUTES = _get_int("CROSSOVER_STALE_AFTER_MINUTES", 25)
HIGH_FRESHNESS_MINUTES = _get_int("CROSSOVER_HIGH_FRESH_MINUTES", 10)
THIN_BUFFER_SECONDS = _get_int("CROSSOVER_THIN_BUFFER_SECONDS", 600)
TRANSFER_FALLBACK_P90_SECONDS = _get_int(
    "CROSSOVER_TRANSFER_FALLBACK_P90", 1200)
IMPLAUSIBLE_JUMP_MINUTES = _get_float("CROSSOVER_IMPLAUSIBLE_JUMP", 90.0)
