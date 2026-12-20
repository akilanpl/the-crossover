"""Alert-level backtest with buffer sweep (REPLAY-COUNTERFACTUAL).

Replays one historical day per evaluation through
`usecase.evaluate_journey` at scheduled buffers 15..60 minutes
(Train 2's scheduled departure is shifted; real reported delays are
kept). A day is labelled MISS when Train 1 actual arrival plus a
FIXED ASSUMED transfer time exceeds Train 2 actual departure minus
the cutoff — both parameters are explicit, recorded in the output,
and never presented as measured passenger outcomes.

Every figure is labelled REPLAY-COUNTERFACTUAL under a stated fixed
assumed transfer time, not passenger calibration. History here has
one observed stop per train/day, so the first-alert stop is always
the transfer stop and lead times coincide with the naive rule; the
sweep discriminates on threshold behaviour (precision/recall/Brier),
not on timing.

CLI: python -m crossover.alert_backtest --csv <train-coverage.csv>
     --out-dir docs/backtest [--transfer-minutes 20]
     [--cutoff-seconds 180]
"""
from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import json
import math
import os
import sys

BUFFERS_MINUTES = (15, 20, 25, 30, 40, 50, 60)
BACKTEST_SEED = 20261217
STATUS_LABEL = "REPLAY-COUNTERFACTUAL"


class BacktestDataError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class HistoryDay:
    """One same-date corridor pair with reported actuals."""

    service_date: dt.date
    d1_sched_arrival: dt.datetime
    d1_actual_arrival: dt.datetime
    d1_delay_minutes: float
    d2_sched_departure: dt.datetime
    d2_actual_departure: dt.datetime
    d2_delay_minutes: float


def _parse_instant(value: str, field: str) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def load_days(csv_path: str, *, train1: str = "12243",
              train2: str = "12639", station: str = "KPD") -> list[HistoryDay]:
    """Load same-date completed/reported corridor pairs from CSV."""
    if not os.path.exists(csv_path):
        raise BacktestDataError(f"dataset not found: {csv_path}")
    by_key: dict = {}
    with open(csv_path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("station_code") != station \
                    or row.get("status") != "completed":
                continue
            by_key[(row.get("train_number"), row.get("start_date"))] = row
    days = []
    dates = sorted({date for _, date in by_key})
    for date in dates:
        first = by_key.get((train1, date))
        second = by_key.get((train2, date))
        if not first or not second:
            continue
        if first.get("arrival_reported") != "True" \
                or second.get("departure_reported") != "True":
            continue
        try:
            day = HistoryDay(
                service_date=dt.date.fromisoformat(date),
                d1_sched_arrival=_parse_instant(
                    first["scheduled_arrival"], "scheduled_arrival"),
                d1_actual_arrival=_parse_instant(
                    first["actual_arrival"], "actual_arrival"),
                d1_delay_minutes=float(first["arrival_delay_min"]),
                d2_sched_departure=_parse_instant(
                    second["scheduled_departure"], "scheduled_departure"),
                d2_actual_departure=_parse_instant(
                    second["actual_departure"], "actual_departure"),
                d2_delay_minutes=float(second["departure_delay_min"]),
            )
        except (ValueError, TypeError, KeyError):
            continue
        if day.d1_actual_arrival is None \
                or day.d2_actual_departure is None \
                or day.d1_sched_arrival is None:
            continue
        if not all(math.isfinite(v) for v in (
                day.d1_delay_minutes, day.d2_delay_minutes)):
            continue
        days.append(day)
    if not days:
        raise BacktestDataError(f"no usable corridor pairs in {csv_path}")
    return days


def label_miss(day: HistoryDay, *, transfer_minutes: float,
               cutoff_seconds: int) -> bool:
    """MISS when arrival + assumed transfer beats departure - cutoff."""
    assert day.d1_actual_arrival is not None
    assert day.d2_actual_departure is not None
    ready = day.d1_actual_arrival + dt.timedelta(minutes=transfer_minutes)
    latest = day.d2_actual_departure - dt.timedelta(seconds=cutoff_seconds)
    return ready > latest


def label_miss_at_buffer(day: HistoryDay, *, buffer_minutes: float,
                         transfer_minutes: float,
                         cutoff_seconds: int) -> bool:
    """Counterfactual MISS at a swept buffer with the same real delays.

    Train 2's scheduled departure is shifted to
    ``d1_sched_arrival + buffer`` while its actual delay is preserved, i.e.
    miss ⟺ (d1 delay − d2 delay) > buffer − transfer − cutoff/60.
    Labels from the unshifted schedule (label_miss) are buffer-independent
    and must not be used for counterfactual buffers.
    """
    hypo_departure = (
        day.d1_sched_arrival + dt.timedelta(minutes=buffer_minutes)
        + dt.timedelta(minutes=day.d2_delay_minutes))
    ready = day.d1_actual_arrival + dt.timedelta(minutes=transfer_minutes)
    latest = hypo_departure - dt.timedelta(seconds=cutoff_seconds)
    return ready > latest


def is_degenerate_buffer(buffer_minutes: float, transfer_minutes: float,
                         cutoff_seconds: int) -> bool:
    """A buffer below transfer + cutoff misses even for on-time trains."""
    return buffer_minutes < transfer_minutes + cutoff_seconds / 60.0


def load_sim_days(sim_root: str, *, pair: dict) -> list[HistoryDay]:
    """Build HistoryDays from the SIMULATED corridor (stress test)."""
    from crossover import sim_loader
    corridor = sim_loader.load_sim_corridor(sim_root)
    hub = {}
    for obs in corridor.observations:
        if obs.stop_code != pair["transfer_station_code"]:
            continue
        if obs.role == "T1" and obs.event == "ARR":
            hub[(obs.run_id, "T1")] = obs
        elif obs.role == "T2" and obs.event == "DEP":
            hub[(obs.run_id, "T2")] = obs
    days = []
    for label in corridor.labels:
        first = hub.get((label.run_id, "T1"))
        second = hub.get((label.run_id, "T2"))
        if first is None or second is None:
            continue
        if label.t1_hub_arr_delay_min is None \
                or label.t2_hub_dep_delay_min is None:
            continue
        if first.actual_ts is None or second.actual_ts is None:
            continue
        days.append(HistoryDay(
            service_date=label.service_date,
            d1_sched_arrival=first.sched_ts,
            d1_actual_arrival=first.actual_ts,
            d1_delay_minutes=label.t1_hub_arr_delay_min,
            d2_sched_departure=second.sched_ts,
            d2_actual_departure=second.actual_ts,
            d2_delay_minutes=label.t2_hub_dep_delay_min))
    if not days:
        raise BacktestDataError(f"no usable sim pairs in {sim_root}")
    return sorted(days, key=lambda d: d.service_date)


def evaluate_day(day: HistoryDay, *, buffer_minutes: float,
                 transfer_minutes: float, seed: int = BACKTEST_SEED,
                 station_code: str = "KPD",
                 provenance: str = "REPLAY",
                 estimates: tuple | None = None) -> dict:
    """Two confirming evaluations for one day at one buffer.

    A fresh policy state per day keeps streaks within the day: alert
    requires both same-evidence evaluations to confirm, mirroring the
    two-consecutive rule without leaking streaks across days. `estimates`
    optionally supplies a (train1, train2) DelayEstimate pair (e.g. L1
    historical profiles or an L2 blend) instead of the default Gaussian
    carry-forward built from the day's own delays.
    """
    from crossover import notify as notify_mod
    from crossover import policy as policy_mod
    from crossover import risk as risk_mod
    from crossover import transfer as transfer_mod
    from crossover import usecase as usecase_mod
    from crossover.domain import Journey
    from crossover.enums import DataConfidence, Provenance
    from crossover.forecast import DelayEstimate

    departure = day.d1_sched_arrival + dt.timedelta(minutes=buffer_minutes)
    journey = Journey(
        journey_id=f"BT-{day.service_date.isoformat()}-{buffer_minutes:g}",
        train1_run_key="R1", train2_run_key="R2",
        transfer_station_code="KPD",
        train1_scheduled_arrival=day.d1_sched_arrival,
        train2_scheduled_departure=departure)
    dist = transfer_mod.build_transfer_distribution(
        transfer_mod.TransferInputs(
            station_code=station_code, familiarity="REGULAR",
            extra_time_required=False))
    p90 = math.exp(dist.mu_log + 1.2815515655446004 * dist.sigma_log)
    outbox = notify_mod.InMemoryOutbox()
    state = policy_mod.JourneyPolicyState(journey_id=journey.journey_id)
    final = None
    for tag in ("a", "b"):
        if estimates is not None:
            # Distinct lineage per confirming evaluation; the policy
            # dedup would otherwise replay the first evaluation forever.
            est1 = dataclasses.replace(
                estimates[0],
                observation_id=f"d1-{day.service_date.isoformat()}-{tag}")
            est2 = dataclasses.replace(
                estimates[1],
                observation_id=f"d2-{day.service_date.isoformat()}-{tag}")
        else:
            est1 = DelayEstimate(
                train_role="TRAIN1", event="ARRIVAL", usable=True,
                mean_minutes=day.d1_delay_minutes, sigma_minutes=8.0,
                mean_provenance=Provenance(provenance),
                confidence=DataConfidence.DEGRADED,
                observation_id=f"d1-{day.service_date.isoformat()}-{tag}")
            est2 = DelayEstimate(
                train_role="TRAIN2", event="DEPARTURE", usable=True,
                mean_minutes=day.d2_delay_minutes, sigma_minutes=5.0,
                mean_provenance=Provenance(provenance),
                confidence=DataConfidence.DEGRADED,
                observation_id=f"d2-{day.service_date.isoformat()}-{tag}")
        risk = risk_mod.evaluate_connection(risk_mod.RiskInputs(
            train1=est1, train2=est2, transfer=dist,
            scheduled_arrival_1_utc=day.d1_sched_arrival,
            scheduled_departure_2_utc=departure, seed=seed))
        src = day.d1_sched_arrival
        final = usecase_mod.evaluate_journey(
            journey, state,
            train1=usecase_mod.EvidenceBundle(
                estimate=est1, evidence_kind="LIVE_OBSERVATION",
                quality="ACCEPTED", scope_ok=True,
                source_observed_at=src, fetched_at=src),
            train2=usecase_mod.EvidenceBundle(
                estimate=est2, evidence_kind="LIVE_OBSERVATION",
                quality="ACCEPTED", scope_ok=True,
                source_observed_at=src, fetched_at=src),
            risk=risk, transfer=dist, transfer_median_seconds=None,
            transfer_p90_seconds=p90, schedule_snapshot_id="bt",
            model_version="L0", outbox=outbox, replay_mode=True,
            evaluated_at=src)
        journey = final.journey
    assert final is not None
    tier = final.journey.risk_tier
    return {
        "usable": final.decision.usable,
        "p_miss": final.decision.p_miss_used,
        "alerted": tier in ("WATCH", "ACT_NOW"),
        "tier": tier,
    }


def naive_alert(day: HistoryDay, *, buffer_minutes: float,
                transfer_minutes: float) -> bool:
    """Naive rule: alert when the Train 1 delay eats the margin."""
    return day.d1_delay_minutes > (buffer_minutes - transfer_minutes)


def sweep(days: list[HistoryDay], *, buffers=BUFFERS_MINUTES,
          transfer_minutes: float, cutoff_seconds: int,
          seed: int = BACKTEST_SEED, station_code: str = "KPD",
          provenance: str = "REPLAY", pair: str = "real") -> dict:
    """Per-buffer alert metrics with time-ordered split structure."""
    from crossover.backtest import expanding_splits
    dates = sorted({d.service_date for d in days})
    splits = expanding_splits(dates, min_train_runs=20, test_window=10)
    if not splits:
        splits = [(dates, dates)]
    by_buffer: dict = {}
    for buffer_minutes in buffers:
        degenerate = is_degenerate_buffer(
            buffer_minutes, transfer_minutes, cutoff_seconds)
        rows = []
        for day in days:
            miss = label_miss_at_buffer(
                day, buffer_minutes=buffer_minutes,
                transfer_minutes=transfer_minutes,
                cutoff_seconds=cutoff_seconds)
            feared = evaluate_day(day, buffer_minutes=buffer_minutes,
                                  transfer_minutes=transfer_minutes,
                                  seed=seed, station_code=station_code,
                                  provenance=provenance)
            naive = naive_alert(day, buffer_minutes=buffer_minutes,
                                transfer_minutes=transfer_minutes)
            lead = ((day.d2_actual_departure
                     - dt.timedelta(seconds=cutoff_seconds)
                     - day.d1_sched_arrival).total_seconds() / 60.0
                    if day.d2_actual_departure and day.d1_sched_arrival
                    else None)
            rows.append({"date": day.service_date.isoformat(),
                         "miss": miss, "alerted": feared["alerted"],
                         "p_miss": feared["p_miss"],
                         "usable": feared["usable"], "naive": naive,
                         "lead_minutes": lead})
        usable = [r for r in rows if r["usable"] and r["p_miss"] is not None]
        tp = sum(1 for r in usable if r["alerted"] and r["miss"])
        fp = sum(1 for r in usable if r["alerted"] and not r["miss"])
        fn = sum(1 for r in usable if not r["alerted"] and r["miss"])
        brier = (sum((r["p_miss"] - (1.0 if r["miss"] else 0.0)) ** 2
                     for r in usable) / len(usable)) if usable else None
        naive_tp = sum(1 for r in rows if r["naive"] and r["miss"])
        naive_fp = sum(1 for r in rows if r["naive"] and not r["miss"])
        naive_fn = sum(1 for r in rows if not r["naive"] and r["miss"])
        by_buffer[str(buffer_minutes)] = {
            "n_days": len(rows), "n_usable": len(usable),
            "n_miss": sum(1 for r in rows if r["miss"]),
            "degenerate": degenerate,
            "alerts": tp + fp, "true_positives": tp,
            "false_positives": fp, "false_negatives": fn,
            "precision": (tp / (tp + fp) if tp + fp else None)
            if not degenerate else None,
            "recall": (tp / (tp + fn) if tp + fn else None)
            if not degenerate else None,
            "false_alarms_per_journey": fp / len(rows) if rows else None,
            "brier": brier,
            "naive": {"alerts": naive_tp + naive_fp,
                      "precision": naive_tp / (naive_tp + naive_fp)
                      if naive_tp + naive_fp else None,
                      "recall": naive_tp / (naive_tp + naive_fn)
                      if naive_tp + naive_fn else None},
        }
    return {
        "status": STATUS_LABEL,
        "pair": pair,
        "provenance": provenance,
        "buffers_minutes": list(buffers),
        "assumed_transfer_minutes": transfer_minutes,
        "boarding_cutoff_seconds": cutoff_seconds,
        "seed": seed,
        "n_days": len(days),
        "n_splits": len(splits),
        "by_buffer": by_buffer,
    }


def reliability(days: list[HistoryDay], *, buffer_minutes: float = 30.0,
                  transfer_minutes: float, cutoff_seconds: int,
                  seed: int = BACKTEST_SEED, station_code: str = "KPD",
                  provenance: str = "REPLAY") -> dict:
    """Reliability of replay P(miss) on the later half of days.

    Time-ordered split: first half is the untouched past, metrics run
    on the second half only. Uses calibration.py measurement only;
    nothing is fitted and nothing is promoted: status stays
    REPLAY-COUNTERFACTUAL and any P(miss) remains NOT_CALIBRATED.
    """
    from crossover.calibration import (
        brier_score, expected_calibration_error, reliability_table)
    ordered = sorted(days, key=lambda d: d.service_date)
    held = ordered[len(ordered) // 2:]
    probs, labels = [], []
    for day in held:
        feared = evaluate_day(day, buffer_minutes=buffer_minutes,
                              transfer_minutes=transfer_minutes, seed=seed,
                              station_code=station_code,
                              provenance=provenance)
        if not feared["usable"] or feared["p_miss"] is None:
            continue
        probs.append(feared["p_miss"])
        labels.append(1 if label_miss_at_buffer(
            day, buffer_minutes=buffer_minutes,
            transfer_minutes=transfer_minutes,
            cutoff_seconds=cutoff_seconds) else 0)
    if not probs:
        return {"status": STATUS_LABEL, "n": 0, "table": [],
                "ece": None, "brier": None}
    return {
        "status": STATUS_LABEL,
        "n": len(probs),
        "buffer_minutes": buffer_minutes,
        "table": reliability_table(probs, labels, bins=5),
        "ece": expected_calibration_error(probs, labels, bins=5),
        "brier": brier_score(probs, labels),
    }


def reliability_markdown(report: dict) -> str:
    """Markdown reliability table; counts always reconcile to n."""
    lines = ["| bin | mean forecast | empirical rate | count |",
             "|---|---|---:|---:|"]
    for row in report.get("table", []):
        low, high = row["bin"]
        mean = "n/a" if row["mean_forecast"] is None \
            else f"{row['mean_forecast']:.3f}"
        rate = "n/a" if row["empirical_rate"] is None \
            else f"{row['empirical_rate']:.3f}"
        lines.append(f"| [{low:.1f}, {high:.1f}] | {mean} | {rate} | "
                     f"{row['count']} |")
    lines.append(f"\nn={report.get('n')}, ece={report.get('ece')}, "
                 f"brier={report.get('brier')}")
    return "\n".join(lines) + "\n"


def markdown_table(result: dict) -> str:
    """Markdown summary table; every number traceable to results JSON."""
    lines = ["| buffer | days | miss | alerts | TP | FP | precision | recall | "
             "FA/journey | brier | naive P/R |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    for buffer_minutes in result["buffers_minutes"]:
        row = result["by_buffer"][str(buffer_minutes)]

        def fmt(value, digits=3):
            return "n/a" if value is None else f"{value:.{digits}f}"

        naive = row["naive"]
        lines.append(
            f"| {buffer_minutes} | {row['n_days']} | {row['n_miss']} | "
            f"{row['alerts']} | {row['true_positives']} | "
            f"{row['false_positives']} | {fmt(row['precision'])} | "
            f"{fmt(row['recall'])} | {fmt(row['false_alarms_per_journey'])} | "
            f"{fmt(row['brier'])} | {fmt(naive['precision'])}/"
            f"{fmt(naive['recall'])} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """CLI entry: replay one pair's history across buffers."""
    import argparse
    from crossover.config import get_pair
    parser = argparse.ArgumentParser(
        description="Alert-level replay backtest (REPLAY-COUNTERFACTUAL).")
    parser.add_argument("--pair", default="real")
    parser.add_argument("--csv", default=None)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--transfer-minutes", type=float, default=None)
    parser.add_argument("--cutoff-seconds", type=int, default=None)
    parser.add_argument("--scoreboard", action="store_true",
                        help="sim pair only: per-stop policy replay grid "
                             "with hard-fact rows (minutes, SIMULATED)")
    args = parser.parse_args(argv)
    try:
        pair = get_pair(args.pair)
    except ValueError as exc:
        print(f"unknown pair: {exc}")
        return 2
    transfer = (args.transfer_minutes
                if args.transfer_minutes is not None
                else pair["transfer_minutes"])
    cutoff = (args.cutoff_seconds if args.cutoff_seconds is not None
              else pair["cutoff_seconds"])
    if args.scoreboard:
        if args.pair != "sim":
            print("scoreboard mode supports only --pair sim")
            return 2
        from crossover import sim_scoreboard as scoreboard_mod
        report = scoreboard_mod.run_scoreboard(
            pair["sim_root"], transfer_minutes=transfer,
            cutoff_seconds=cutoff)
        os.makedirs(args.out_dir, exist_ok=True)
        with open(os.path.join(args.out_dir, "sim_alert_scoreboard.json"),
                  "w", encoding="utf-8") as handle:
            json.dump(report, handle, indent=1, sort_keys=True, default=str)
        print("scoreboard splits=" + ",".join(sorted(report["by_split"])))
        return 0
    try:
        if args.pair == "sim":
            days = load_sim_days(pair["sim_root"], pair=pair)
        else:
            days = load_days(args.csv or pair["history_csv"],
                             train1=pair["train1_number"],
                             train2=pair["train2_number"],
                             station=pair["transfer_station_code"])
    except (BacktestDataError, FileNotFoundError, ValueError) as exc:
        print(f"dataset not found: {exc}")
        return 2
    result = sweep(days, buffers=BUFFERS_MINUTES,
                   transfer_minutes=transfer, cutoff_seconds=cutoff,
                   station_code=pair["transfer_station_code"],
                   provenance=pair["provenance"], pair=args.pair)
    os.makedirs(args.out_dir, exist_ok=True)
    with open(os.path.join(args.out_dir, "alert-backtest.json"),
              "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=1, sort_keys=True)
    with open(os.path.join(args.out_dir, "alert-backtest.md"),
              "w", encoding="utf-8") as handle:
        handle.write(
            f"# Alert backtest {args.pair} (REPLAY-COUNTERFACTUAL)\n\n"
            "Fixed assumed transfer "
            f"{transfer:g} min, cutoff "
            f"{cutoff} s. Not passenger calibration.\n\n"
            + markdown_table(result))
    rel = reliability(days, transfer_minutes=transfer,
                      cutoff_seconds=cutoff,
                      station_code=pair["transfer_station_code"],
                      provenance=pair["provenance"])
    with open(os.path.join(args.out_dir, "reliability.md"),
              "w", encoding="utf-8") as handle:
        handle.write(
            "# Sweep reliability (REPLAY-COUNTERFACTUAL)\n\n"
            "Measurement only: no calibrator fitted, nothing promoted, "
            "P(miss) stays NOT_CALIBRATED.\n\n"
            + reliability_markdown(rel))
    print(f"days={result['n_days']} buffers={result['buffers_minutes']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
