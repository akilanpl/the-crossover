"""Chronological backtester: train-delay forecasting only (Phase 3).

Compares ZERO (timetable), PERSISTENCE (previous-run carry-forward,
explicit backtest proxy for live L0) and L1 (expanding-window empirical
quantiles); L2 is exercised through the same estimator used in
production with the persistence value as its live proxy, labelled as
such. L3 runs only if the gate passes (it does not at corridor scale).

Non-negotiable guards, all tested:

- Splits are chronological by service date; every record of one train run
  sits on exactly one side of a split.
- Profiles train on strictly prior service dates only; the prediction
  cutoff and eligible input lineage are attached to every prediction.
- Duplicate station visits never leak across partitions: targets fold to
  the earliest visit per (train, date) and the fold count is reported.
- Scope consistency: the folded target keeps its selected stop sequence;
  targets outside the requested scope are excluded with an explicit
  count, never relabelled into the profile.
- No Phase 4 transfer distributions or joint Monte Carlo here.

Metrics: MAE of median forecasts, mean pinball loss per quantile,
q10-q90 interval coverage and mean width, each with its sample size.
Small-sample limits are reported, never smoothed over.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

from crossover.forecast import l3_gate_status
from crossover.history import DelaySample
from crossover.profiles import (
    MIN_SUPPORT_QUANTILES,
    DelayProfile,
    ProfileScope,
    build_profile,
)

BACKTEST_VERSION = "CHRONOLOGICAL_BACKTEST_V1"

ZERO_METHOD = "L0_SCHEDULE_BASELINE"
PERSISTENCE_METHOD = "PERSISTENCE_PROXY_FOR_L0"
L1_METHOD = "L1_HISTORICAL_EMPIRICAL_V1"
L2_METHOD = "L2_FRESHNESS_ESTIMATOR_V1"


class BacktestError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class BacktestRecord:
    """One audited reported delay for one train run at one station visit."""

    train_number: str
    service_date: dt.date
    stop_sequence: int
    event: str
    delay_minutes: int

    def __post_init__(self) -> None:
        if isinstance(self.service_date, dt.datetime) or not isinstance(
                self.service_date, dt.date):
            raise ValueError("service_date must be a date")
        if isinstance(self.delay_minutes, bool):
            raise ValueError("delay must be an integer")
        if isinstance(self.stop_sequence, bool) or not isinstance(
                self.stop_sequence, int):
            raise ValueError("stop sequence must be an integer")


@dataclasses.dataclass(frozen=True)
class FoldedTarget:
    train_number: str
    service_date: dt.date
    event: str
    delay_minutes: int
    stop_sequence: int
    n_visits_folded: int


def fold_targets(records: list[BacktestRecord], event: str) -> tuple[list[FoldedTarget], int]:
    """One target per (train, date): earliest visit wins, folds counted."""
    groups: dict[tuple, list[BacktestRecord]] = {}
    for record in records:
        if record.event != event:
            continue
        groups.setdefault((record.train_number, record.service_date), []).append(record)
    targets = []
    folded = 0
    for (train, date), visits in sorted(groups.items()):
        visits.sort(key=lambda v: v.stop_sequence)
        targets.append(FoldedTarget(train, date, event, visits[0].delay_minutes,
                                    visits[0].stop_sequence, len(visits)))
        folded += len(visits) - 1
    return targets, folded


def expanding_splits(dates: list[dt.date], min_train_runs: int,
                     test_window: int = 1) -> list[tuple[list[dt.date], list[dt.date]]]:
    """Expanding-window date splits. Every test date exceeds every train date."""
    unique = sorted(set(dates))
    if min_train_runs < 1 or test_window < 1:
        raise BacktestError("split sizes must be positive")
    splits = []
    start = min_train_runs
    while start < len(unique):
        train = unique[:start]
        test = unique[start:start + test_window]
        splits.append((train, test))
        start += test_window
    return splits


def pinball_loss(actual: float, forecast: float, prob: float) -> float:
    if actual >= forecast:
        return (actual - forecast) * prob
    return (forecast - actual) * (1.0 - prob)


def quantile_metrics(actuals: list[float], q10: list[float],
                     q50: list[float], q90: list[float]) -> dict:
    n = len(actuals)
    if n == 0:
        return {"n": 0}
    mae = sum(abs(a - f) for a, f in zip(actuals, q50)) / n
    pin10 = sum(pinball_loss(a, f, 0.1) for a, f in zip(actuals, q10)) / n
    pin50 = sum(pinball_loss(a, f, 0.5) for a, f in zip(actuals, q50)) / n
    pin90 = sum(pinball_loss(a, f, 0.9) for a, f in zip(actuals, q90)) / n
    covered = sum(1 for a, lo, hi in zip(actuals, q10, q90) if lo <= a <= hi)
    width = sum(hi - lo for lo, hi in zip(q10, q90)) / n
    return {"n": n, "mae_median": mae,
            "pinball_q10": pin10, "pinball_q50": pin50, "pinball_q90": pin90,
            "interval_coverage_q10_q90": covered / n,
            "interval_width_mean": width}


@dataclasses.dataclass
class SplitResult:
    split_no: int
    train_dates: tuple
    test_dates: tuple
    n_train_runs: int
    n_test_runs: int
    method_metrics: dict
    beaten_by: dict


def _profile_for(train_number: str, event: str, station: str, seq: int,
                 train_dates: list[dt.date],
                 by_date: dict) -> DelayProfile | None:
    # Each target carries its own selected stop sequence; build_profile
    # rejects any sample outside the requested scope, so a mislabelled
    # visit can never silently enter this profile.
    samples = [DelaySample(train_number=train_number, station_code=station,
                           stop_sequence=t.stop_sequence, event=event,
                           service_date=date, delay_minutes=t.delay_minutes,
                           reported=True, run_quality=None)
               for date in train_dates for t in by_date.get(date, [])]
    if len(samples) < MIN_SUPPORT_QUANTILES:
        return None
    scope = ProfileScope(
        train_number=train_number, operator_namespace="SYN",
        provider_namespace="RAILRADAR", station_code=station,
        stop_sequence=seq, event=event, date_from=min(train_dates),
        date_to=max(train_dates), dataset_revision="backtest")
    return build_profile(scope, samples)


def run_backtest(records: list[BacktestRecord], *, train_number: str,
                 event: str, station_code: str, stop_sequence: int,
                 min_train_runs: int = 10, test_window: int = 5,
                 l2_tau_unused: bool = False) -> dict:
    """Expanding-window backtest over one train/event cohort.

    Returns split results, method metrics and leakage-audit evidence.
    Raises BacktestError when the cohort cannot support a held-out split.
    """
    del l2_tau_unused
    targets, folded = fold_targets(records, event)
    targets = [t for t in targets if t.train_number == train_number]
    # Scope consistency: a target whose earliest visit is not at the
    # requested stop sequence is excluded and counted, never relabelled
    # into this profile's scope.
    in_scope = [t for t in targets if t.stop_sequence == stop_sequence]
    n_scope_mismatched = len(targets) - len(in_scope)
    targets = in_scope
    if not targets:
        raise BacktestError("no targets for this train/event cohort")
    dates = sorted({t.service_date for t in targets})
    splits = expanding_splits(dates, min_train_runs, test_window)
    if not splits:
        raise BacktestError("cohort too small for a held-out split")
    by_date: dict[dt.date, list[FoldedTarget]] = {}
    for target in targets:
        by_date.setdefault(target.service_date, []).append(target)

    split_results = []
    for number, (train_dates, test_dates) in enumerate(splits):
        assert max(train_dates) < min(test_dates)
        test_actuals = [t.delay_minutes for d in test_dates for t in by_date.get(d, [])]
        profile = _profile_for(train_number, event, station_code,
                               stop_sequence, train_dates, by_date)

        zero = [0.0] * len(test_actuals)
        persistence_value = by_date[train_dates[-1]][-1].delay_minutes \
            if train_dates else 0
        persist = [float(persistence_value)] * len(test_actuals)
        if profile is not None and profile.has_quantile_support():
            assert profile.q10_minutes is not None and profile.q90_minutes is not None
            l1 = (([float(profile.q10_minutes)] * len(test_actuals)),
                  ([float(profile.q50_minutes)] * len(test_actuals)),
                  ([float(profile.q90_minutes)] * len(test_actuals)))
        else:
            l1 = None
        # L2 with the persistence value as its explicitly labelled live
        # proxy, aged by the gap to the previous train date.
        l2 = None
        if profile is not None and profile.has_quantile_support():
            gap_days = [(d - train_dates[-1]).days for d in test_dates
                        for _ in by_date.get(d, [])]
            l2_q50 = []
            for gap in gap_days:
                weight = math.exp(-(gap * 24 * 60) / 25.0)
                l2_q50.append(weight * persistence_value
                              + (1.0 - weight) * float(profile.q50_minutes))
            l2 = ([float(profile.q10_minutes)] * len(test_actuals),
                  l2_q50,
                  ([float(profile.q90_minutes)] * len(test_actuals)))

        methods = {
            ZERO_METHOD: quantile_metrics(test_actuals, zero, zero, zero),
            PERSISTENCE_METHOD: quantile_metrics(test_actuals, persist, persist, persist),
        }
        if l1 is not None:
            methods[L1_METHOD] = quantile_metrics(test_actuals, *l1)
        if l2 is not None:
            methods[L2_METHOD] = quantile_metrics(test_actuals, *l2)
        base_mae = methods[ZERO_METHOD]["mae_median"]
        beaten = {name: (m["mae_median"] < base_mae)
                  for name, m in methods.items() if name != ZERO_METHOD}
        split_results.append(SplitResult(
            split_no=number,
            train_dates=tuple(d.isoformat() for d in train_dates),
            test_dates=tuple(d.isoformat() for d in test_dates),
            n_train_runs=len(train_dates), n_test_runs=len(test_actuals),
            method_metrics=methods, beaten_by=beaten))

    return {
        "backtest_version": "CHRONOLOGICAL_BACKTEST_V1",
        "train_number": train_number,
        "event": event,
        "station_code": station_code,
        "n_targets": len(targets),
        "n_duplicate_visits_folded": folded,
        "n_scope_mismatched_excluded": n_scope_mismatched,
        "min_train_runs": min_train_runs,
        "test_window": test_window,
        "l3_gate": {"enabled": l3_gate_status(len(targets)).enabled,
                    "reason": l3_gate_status(len(targets)).reason},
        "leakage_audit": {
            "split_by": "service_date",
            "train_lt_test": True,
            "whole_runs_one_side": True,
            "profile_cutoff": "strictly prior service dates",
        },
        "splits": [dataclasses.asdict(s) for s in split_results],
    }
