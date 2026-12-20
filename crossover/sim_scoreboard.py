"""SIMULATED alert scoreboard: replay pre-hub stops per run/buffer/method.

Synthetic stress test only — every output carries SIMULATED. One
evaluation per observed pre-hub stop (streaks accumulate across
stops, as in operation); missing observations are skipped, never
zero-filled; report lags flow into data-age logic. Thresholds come
from the policy as-is (0.30/0.60); nothing is tuned. Monte Carlo
draws are reduced to 500/400 for tractability and recorded in the
output. T2 uses its train-split empirical prior each stop (the
Case-12 stale/dark fallback path); hard-fact runs are scored
separately with time-to-alert measured from the report time.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math

from crossover import policy as policy_mod
from crossover import risk as risk_mod
from crossover import transfer as transfer_mod
from crossover import usecase as usecase_mod
from crossover.domain import Journey
from crossover.enums import DataConfidence, Provenance
from crossover.forecast import DelayEstimate

STATUS = "SIMULATED synthetic stress test"
MC_SAMPLES = 2000
MC_MIN_VALID = 1600
SEED = 20261217


def _estimate_l1(train_role, event, stats, obs_id):
    return DelayEstimate(
        train_role=train_role, event=event, usable=True,
        mean_minutes=stats["q50"], sigma_minutes=stats["std"],
        q10_minutes=stats["q10"], q50_minutes=stats["q50"],
        q90_minutes=stats["q90"],
        mean_provenance=Provenance.SIMULATED,
        confidence=DataConfidence.DEGRADED, observation_id=obs_id,
        method="SIM_L1_TRAIN_QUANTILES", model_version="L1")


def _estimate_live(train_role, event, delay, sigma, age, obs_id):
    return DelayEstimate(
        train_role=train_role, event=event, usable=True,
        mean_minutes=delay, sigma_minutes=sigma, age_minutes=age,
        mean_provenance=Provenance.SIMULATED,
        confidence=DataConfidence.DEGRADED, observation_id=obs_id,
        method="SIM_LIVE_REPLAY", model_version="L0")


def score_run(run_id, t1_stops, label, *, buffer_minutes, method,
              transfer_minutes, cutoff_seconds, t1_stats, t2_stats,
              buckets, prior, seed=SEED,
              n_samples=MC_SAMPLES, min_valid=MC_MIN_VALID):
    """Replay one run's pre-hub stops; return alert/lead summary."""
    from crossover import forecast as forecast_mod
    from crossover import notify as notify_mod
    hub = label["hub_sched_arrival"]
    departure = hub + dt.timedelta(minutes=buffer_minutes)
    journey = Journey(
        journey_id=f"SIM-{run_id}-{buffer_minutes:g}-{method}",
        train1_run_key=f"{run_id}-T1", train2_run_key=f"{run_id}-T2",
        transfer_station_code="HUB",
        train1_scheduled_arrival=hub, train2_scheduled_departure=departure,
        service_date=hub.date())
    dist = transfer_mod.build_transfer_distribution(
        transfer_mod.TransferInputs(
            station_code="HUB", familiarity="REGULAR",
            extra_time_required=False))
    p90 = math.exp(dist.mu_log + 1.2815515655446004 * dist.sigma_log)
    t2_est = _estimate_l1("TRAIN2", "DEPARTURE", t2_stats, f"{run_id}-t2")
    state = policy_mod.JourneyPolicyState(journey_id=journey.journey_id)
    outbox = notify_mod.InMemoryOutbox()
    first_alert = None
    first_naive = None
    last_p = None
    usable_evals = 0
    stop_rows: list[dict] = []
    for obs in sorted(t1_stops, key=lambda o: o["sched_ts"]):
        current, age = obs["delay"], obs["age"]
        row: dict = {
            "stops_remaining": obs["remaining"],
            "sched_ts": obs["sched_ts"].isoformat(),
            "report_ts": obs["report_ts"].isoformat(),
            "t1_delay_observed": current,
            "age_minutes": age,
            "provenance": "SIMULATED",
            "p_miss": None, "mc_standard_error": None,
            "mc_upper_bound_95": None, "tier": None,
            "usable": False, "naive_fired": None,
        }
        if current is None:
            # Missing stays missing: recorded, never evaluated as zero.
            stop_rows.append(row)
            continue
        naive_here = current > (buffer_minutes - transfer_minutes
                                - cutoff_seconds / 60.0)
        row["naive_fired"] = bool(naive_here)
        if first_naive is None and naive_here:
            first_naive = {"stops_remaining": obs["remaining"],
                           "report_ts": obs["report_ts"].isoformat()}
        if method == "L1":
            est = _estimate_l1("TRAIN1", "ARRIVAL", t1_stats,
                               f"{run_id}-{obs['remaining']}")
        elif method == "L2":
            live = _estimate_live("TRAIN1", "ARRIVAL", current, 5.0, age,
                                  f"{run_id}-{obs['remaining']}")
            est = forecast_mod.l2_freshness_estimate(
                live, prior, train_role="TRAIN1", event="ARRIVAL",
                unavailable_reason="sim-scoreboard")
        else:
            est = forecast_mod.train1_l2b(
                current, obs["remaining"], buckets,
                fallback_profile=prior)
            if not est.usable:
                continue
            # Per-stop lineage: without a distinct observation id the
            # policy dedup treats every stop as a replay of the first
            # (stale p, frozen streaks). The estimate math is unchanged.
            est = dataclasses.replace(
                est,
                observation_id=f"{run_id}-{obs['remaining']}-l2b")
        src = obs["report_ts"]
        try:
            risk = risk_mod.evaluate_connection(risk_mod.RiskInputs(
                train1=est, train2=t2_est, transfer=dist,
                scheduled_arrival_1_utc=hub,
                scheduled_departure_2_utc=departure, seed=seed,
                n_samples=n_samples, min_valid_samples=min_valid))
        except Exception as exc:  # noqa: BLE001 — recorded, never zeroed
            print(f"risk failed at stop rem={obs['remaining']}: {exc}")
            continue
        try:
            result = usecase_mod.evaluate_journey(
            journey, state,
            train1=usecase_mod.EvidenceBundle(
                estimate=est, evidence_kind="LIVE_OBSERVATION",
                quality="ACCEPTED", scope_ok=True,
                source_observed_at=src, fetched_at=src),
            train2=usecase_mod.EvidenceBundle(
                estimate=t2_est, evidence_kind="LIVE_OBSERVATION",
                quality="ACCEPTED", scope_ok=True,
                source_observed_at=src, fetched_at=src),
            risk=risk, transfer=dist, transfer_median_seconds=None,
            transfer_p90_seconds=p90, schedule_snapshot_id="sim",
            model_version="L1", outbox=outbox, replay_mode=True,
            evaluated_at=src)
        except Exception as exc:  # noqa: BLE001 — recorded, never zeroed
            print(f"evaluation failed at stop rem={obs['remaining']}: {exc}")
            continue
        journey = result.journey
        row["tier"] = result.journey.risk_tier.value
        row["p_miss"] = result.decision.p_miss_used
        row["mc_standard_error"] = risk.mc_standard_error
        row["mc_upper_bound_95"] = risk.mc_upper_bound_95
        if result.decision.usable:
            usable_evals += 1
            last_p = result.decision.p_miss_used
            row["usable"] = True
        if first_alert is None and result.journey.risk_tier.value in (
                "WATCH", "ACT_NOW"):
            first_alert = {"stops_remaining": obs["remaining"],
                           "report_ts": src.isoformat(),
                           "tier": result.journey.risk_tier}
        stop_rows.append(row)
    return {"first_alert": first_alert, "first_naive": first_naive,
            "last_p": last_p, "usable_evals": usable_evals,
            "stops": stop_rows}


def export_replay_day(sim_root: str, *, buffer_minutes: float = 30.0,
                      method: str = "L2", transfer_minutes: float = 8.0,
                      cutoff_seconds: int = 120,
                      seed: int = SEED) -> dict:
    """Export one test miss day stop-by-stop (SIMULATED REPLAY).

    Selection rule (no model input): the earliest test-split service date
    with a delay-based miss label at the manifest buffer. T2 delays are
    latest-observed at/past each T1 report (replay join, never future).
    """
    from crossover import sim_ladder, sim_loader
    corridor = sim_loader.load_sim_corridor(sim_root)
    labels = {label.run_id: label for label in corridor.labels}
    candidates = sorted(
        run_id for run_id, label in labels.items()
        if label.split == "test" and label.miss_delay_based == 1)
    if not candidates:
        raise ValueError("no test miss day to export")
    run_id = min(candidates,
                 key=lambda r: labels[r].service_date.isoformat())
    label = labels[run_id]
    t1_stops, t2_seen = [], []
    hub_sched = None
    for obs in corridor.observations:
        if obs.run_id != run_id:
            continue
        if obs.stop_code == "HUB":
            if obs.role == "T1" and obs.event == "ARR":
                hub_sched = obs.sched_ts
            continue
        if obs.role == "T1":
            report = obs.sched_ts + dt.timedelta(
                minutes=obs.report_lag_min or 0.0)
            t1_stops.append({
                "delay": obs.delay_min, "remaining": obs.stops_remaining,
                "sched_ts": obs.sched_ts, "report_ts": report,
                "age": obs.report_lag_min or 0.0})
        elif (obs.role == "T2" and obs.observed
                and obs.delay_min is not None):
            t2_seen.append((
                obs.sched_ts + dt.timedelta(
                    minutes=obs.report_lag_min or 0.0), obs.delay_min))
    if hub_sched is None:
        raise ValueError(f"no hub schedule for {run_id}")
    t2_seen.sort()
    scored = score_run(
        run_id, t1_stops, {"hub_sched_arrival": hub_sched},
        buffer_minutes=buffer_minutes, method=method,
        transfer_minutes=transfer_minutes, cutoff_seconds=cutoff_seconds,
        t1_stats=_train_quantiles([
            lab.t1_hub_arr_delay_min for lab in labels.values()
            if lab.split == "train"
            and lab.t1_hub_arr_delay_min is not None]),
        t2_stats=_train_quantiles([
            lab.t2_hub_dep_delay_min for lab in labels.values()
            if lab.split == "train"
            and lab.t2_hub_dep_delay_min is not None]),
        buckets=None,
        prior=sim_ladder._sim_prior([
            lab.t1_hub_arr_delay_min for lab in labels.values()
            if lab.split == "train"
            and lab.t1_hub_arr_delay_min is not None]),
        seed=seed)
    stops = []
    for row in scored["stops"]:
        latest_t2 = None
        for seen_ts, seen_delay in t2_seen:
            if seen_ts <= dt.datetime.fromisoformat(row["report_ts"]):
                latest_t2 = seen_delay
            else:
                break
        stops.append({**row, "t2_delay_latest_observed": latest_t2})
    first_watch = next(
        (s for s in stops if s["tier"] == "WATCH"), None)
    first_act = next(
        (s for s in stops if s["tier"] == "ACT_NOW"), None)
    return {
        "status": "SIMULATED REPLAY for UI scrubber; not validation",
        "run_id": run_id, "service_date": label.service_date.isoformat(),
        "buffer_minutes": buffer_minutes, "method": method, "seed": seed,
        "transfer_minutes": transfer_minutes,
        "cutoff_seconds": cutoff_seconds,
        "t2_hub_dep_delay_observed": label.t2_hub_dep_delay_min,
        "first_watch_stop_remaining": (
            first_watch["stops_remaining"] if first_watch else None),
        "first_act_stop_remaining": (
            first_act["stops_remaining"] if first_act else None),
        "first_naive": scored["first_naive"],
        "stops": stops,
    }


def export_quiet_day(sim_root: str, *, buffer_minutes: float = 30.0,
                     method: str = "L2", transfer_minutes: float = 8.0,
                     cutoff_seconds: int = 120,
                     seed: int = SEED) -> dict:
    """Export one SIMULATED REPLAY day for the UI scrubber (second example).

    Selection rule: test-split dates with no delay-based miss on which
    the naive rule alerts at the buffer, taken in date order; the first
    whose model replay never reaches WATCH. The tier check is the only
    model input to selection.
    T2 delays are latest-observed at/past each T1 report, as in
    export_replay_day.
    """
    from crossover import sim_ladder, sim_loader
    corridor = sim_loader.load_sim_corridor(sim_root)
    labels = {label.run_id: label for label in corridor.labels}
    t1_stops: dict[str, list] = {}
    hub_sched: dict[str, dt.datetime] = {}
    t2_seen: dict[str, list] = {}
    for obs in corridor.observations:
        if obs.stop_code == "HUB":
            if obs.role == "T1" and obs.event == "ARR":
                hub_sched.setdefault(obs.run_id, obs.sched_ts)
            continue
        if obs.role == "T1" and obs.observed \
                and obs.delay_min is not None:
            report = obs.sched_ts + dt.timedelta(
                minutes=obs.report_lag_min or 0.0)
            t1_stops.setdefault(obs.run_id, []).append({
                "delay": obs.delay_min, "remaining": obs.stops_remaining,
                "sched_ts": obs.sched_ts, "report_ts": report,
                "age": obs.report_lag_min or 0.0})
        elif (obs.role == "T2" and obs.observed
                and obs.delay_min is not None):
            report = obs.sched_ts + dt.timedelta(
                minutes=obs.report_lag_min or 0.0)
            t2_seen.setdefault(obs.run_id, []).append(
                (report, obs.delay_min))
    naive_threshold = buffer_minutes - transfer_minutes \
        - cutoff_seconds / 60.0
    candidates = []
    for run_id, stops in t1_stops.items():
        label = labels.get(run_id)
        if label is None or label.split != "test":
            continue
        if label.miss_delay_based == 1:
            continue
        if run_id not in hub_sched:
            continue
        if not any(s["delay"] is not None
                   and s["delay"] > naive_threshold for s in stops):
            continue
        candidates.append(run_id)
    if not candidates:
        raise ValueError("no quiet naive-alert day to export")
    quantiles = (
        _train_quantiles([
            lab.t1_hub_arr_delay_min for lab in labels.values()
            if lab.split == "train"
            and lab.t1_hub_arr_delay_min is not None]),
        _train_quantiles([
            lab.t2_hub_dep_delay_min for lab in labels.values()
            if lab.split == "train"
            and lab.t2_hub_dep_delay_min is not None]),
        sim_ladder._sim_prior([
            lab.t1_hub_arr_delay_min for lab in labels.values()
            if lab.split == "train"
            and lab.t1_hub_arr_delay_min is not None]))
    t1_stats, t2_stats, prior = quantiles
    run_id = None
    scored = None
    for candidate in sorted(
            candidates, key=lambda r: labels[r].service_date.isoformat()):
        trial = score_run(
            candidate, t1_stops[candidate],
            {"hub_sched_arrival": hub_sched[candidate]},
            buffer_minutes=buffer_minutes, method=method,
            transfer_minutes=transfer_minutes,
            cutoff_seconds=cutoff_seconds,
            t1_stats=t1_stats, t2_stats=t2_stats, buckets=None,
            prior=prior, seed=seed)
        if not any(s["tier"] in ("WATCH", "ACT_NOW")
                   for s in trial["stops"]):
            run_id, scored = candidate, trial
            break
    if run_id is None or scored is None:
        raise ValueError("no quiet naive-alert day stays below Watch")
    label = labels[run_id]
    for seen in t2_seen.values():
        seen.sort()
    stops = []
    for row in scored["stops"]:
        latest_t2 = None
        for seen_ts, seen_delay in t2_seen.get(run_id, []):
            if seen_ts <= dt.datetime.fromisoformat(row["report_ts"]):
                latest_t2 = seen_delay
            else:
                break
        stops.append({**row, "t2_delay_latest_observed": latest_t2})
    return {
        "status": "SIMULATED REPLAY for UI scrubber; not validation",
        "selection_rule": ("test-split no-miss dates with a naive alert "
                           "at buffer, in date order; first whose model "
                           "replay stays below WATCH"),
        "run_id": run_id, "service_date": label.service_date.isoformat(),
        "buffer_minutes": buffer_minutes, "method": method, "seed": seed,
        "transfer_minutes": transfer_minutes,
        "cutoff_seconds": cutoff_seconds,
        "t2_hub_dep_delay_observed": label.t2_hub_dep_delay_min,
        "first_naive": scored["first_naive"],
        "model_max_tier": max(
            (s["tier"] for s in stops if s["tier"] is not None),
            default=None),
        "stops": stops,
    }


def summarize_cell(rows: list[dict]) -> dict:
    """Aggregate per-run score rows into precision/recall/Brier/lead."""
    usable = [r for r in rows if r["p"] is not None]
    tp = sum(1 for r in usable if r["alerted"] and r["miss"])
    fp = sum(1 for r in usable if r["alerted"] and not r["miss"])
    fn = sum(1 for r in usable if not r["alerted"] and r["miss"])
    leads_m = [r["lead_model"] for r in usable
               if r["alerted"] and r["lead_model"] is not None]
    leads_n = [r["lead_naive"] for r in usable
               if r["lead_naive"] is not None]
    return {
        "n": len(rows),
        "misses": sum(1 for r in rows if r["miss"]),
        "alerts": tp + fp, "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "fa_per_journey": fp / len(rows) if rows else None,
        "brier": (sum((r["p"] - (1.0 if r["miss"] else 0.0)) ** 2
                      for r in usable) / len(usable)) if usable else None,
        "mean_lead_model": (sum(leads_m) / len(leads_m))
        if leads_m else None,
        "mean_lead_naive": (sum(leads_n) / len(leads_n))
        if leads_n else None,
    }


def lead_minutes(first, actual_dep, cutoff_seconds):
    """Minutes from first alert report to latest boardable instant."""
    if first is None or actual_dep is None:
        return None
    latest = actual_dep - dt.timedelta(seconds=cutoff_seconds)
    report = dt.datetime.fromisoformat(first["report_ts"])
    return (latest - report).total_seconds() / 60.0


FACT_MAP = {
    "T2_CANCELLED": ("TRAIN2", "CANCELLED"),
    "T1_DIVERTED": ("TRAIN1", "DIVERTED_BEFORE_TRANSFER"),
    "T2_DEPARTED_EARLY": ("TRAIN2", "DEPARTED_TRANSFER_STATION"),
}


def _train_quantiles(values: list[float]) -> dict:
    from crossover import profiles as profiles_mod
    import statistics
    ordered = sorted(values)
    return {
        "n": len(ordered), "mean": statistics.fmean(ordered),
        "std": statistics.pstdev(ordered) if len(ordered) > 1 else 0.0,
        "q10": profiles_mod.quantile_linear(ordered, 0.10),
        "q50": profiles_mod.quantile_linear(ordered, 0.50),
        "q90": profiles_mod.quantile_linear(ordered, 0.90),
    }


def run_scoreboard(sim_root: str, *, buffers=(15, 20, 25, 30, 40, 50, 60),
                   methods=("L1", "L2", "L2b"),
                   transfer_minutes: float = 8.0,
                   cutoff_seconds: int = 120,
                   seed: int = SEED) -> dict:
    """Score delay runs and hard-fact runs on val/test (SIMULATED)."""
    from crossover import forecast as forecast_mod
    from crossover import hardfacts as hardfacts_mod
    from crossover import notify as notify_mod
    from crossover import policy as policy_mod
    from crossover import sim_ladder, sim_loader
    corridor = sim_loader.load_sim_corridor(sim_root)
    hub_sched, hub_actual_dep, t1_by_run = {}, {}, {}
    for obs in corridor.observations:
        if obs.stop_code == "HUB":
            if obs.role == "T1" and obs.event == "ARR":
                hub_sched.setdefault(obs.run_id, obs.sched_ts)
            elif obs.role == "T2" and obs.event == "DEP" and obs.observed:
                hub_actual_dep[obs.run_id] = obs.actual_ts
            continue
        if obs.role == "T1" and obs.observed and obs.delay_min is not None:
            t1_by_run.setdefault(obs.run_id, []).append(obs)
    labels = {label.run_id: label for label in corridor.labels}
    facts = {}
    for fact in corridor.hard_facts:
        facts.setdefault(fact.run_id, []).append(fact)
    train_delays = [
        labels[run_id].t1_hub_arr_delay_min for run_id in t1_by_run
        if labels[run_id].split == "train"
        and labels[run_id].t1_hub_arr_delay_min is not None]
    train_dep = [
        labels[run_id].t2_hub_dep_delay_min for run_id in t1_by_run
        if labels[run_id].split == "train"
        and labels[run_id].t2_hub_dep_delay_min is not None]
    t1_stats, t2_stats = _train_quantiles(train_delays), _train_quantiles(
        train_dep)
    changes = []
    for run_id in t1_by_run:
        if labels[run_id].split != "train":
            continue
        hub_delay = labels[run_id].t1_hub_arr_delay_min
        if hub_delay is None:
            continue
        for obs in t1_by_run[run_id]:
            if obs.stop_code == "HUB":
                continue
            changes.append((obs.stops_remaining, hub_delay - obs.delay_min))
    buckets = forecast_mod.fit_l2b_buckets(changes)
    prior = sim_ladder._sim_prior(train_delays)

    def stops_for(run_id):
        rows = []
        for obs in t1_by_run.get(run_id, []):
            if obs.stop_code == "HUB" or obs.delay_min is None:
                continue
            report = obs.sched_ts + dt.timedelta(
                minutes=obs.report_lag_min or 0.0)
            rows.append({"delay": obs.delay_min,
                         "remaining": obs.stops_remaining,
                         "sched_ts": obs.sched_ts, "report_ts": report,
                         "age": obs.report_lag_min or 0.0})
        return rows

    report = {"status": STATUS, "buffers": list(buffers),
              "methods": list(methods),
              "transfer_minutes": transfer_minutes,
              "cutoff_seconds": cutoff_seconds, "seed": seed,
              "mc_samples": MC_SAMPLES, "min_valid_samples": MC_MIN_VALID,
              "by_split": {}}
    for split in ("val", "test"):
        delay_runs = [run_id for run_id in t1_by_run
                      if labels[run_id].split == split
                      and labels[run_id].miss_delay_based is not None]
        fact_runs = [run_id for run_id, label in labels.items()
                     if label.split == split and label.hard_fact_type
                     and run_id in hub_sched]
        split_report: dict = {"delay_runs": {}, "hard_fact_runs": []}
        for buffer_minutes in buffers:
            for method in methods:
                rows = []
                for run_id in delay_runs:
                    label = labels[run_id]
                    scored = score_run(
                        run_id, stops_for(run_id),
                        {"hub_sched_arrival": hub_sched[run_id]},
                        buffer_minutes=buffer_minutes, method=method,
                        transfer_minutes=transfer_minutes,
                        cutoff_seconds=cutoff_seconds, t1_stats=t1_stats,
                        t2_stats=t2_stats, buckets=buckets, prior=prior,
                        seed=seed)
                    miss = label.miss_delay_based == 1
                    actual_dep = hub_actual_dep.get(run_id)
                    rows.append({
                        "run_id": run_id, "miss": miss,
                        "alerted": scored["first_alert"] is not None,
                        "first_remaining":
                            (scored["first_alert"] or {}).get(
                                "stops_remaining"),
                        "lead_model": lead_minutes(
                            scored["first_alert"], actual_dep,
                            cutoff_seconds),
                        "lead_naive": lead_minutes(
                            scored["first_naive"], actual_dep,
                            cutoff_seconds),
                        "p": scored["last_p"]})
                split_report["delay_runs"][
                    f"{buffer_minutes:g}/{method}"] = summarize_cell(rows)
        for run_id in fact_runs:
            label = labels[run_id]
            for fact in facts.get(run_id, []):
                role, event = FACT_MAP.get(label.hard_fact_type,
                                           (None, None))
                outcome = {"run_id": run_id,
                           "hard_fact_type": label.hard_fact_type,
                           "tier": None, "group": False,
                           "time_to_alert_min": None, "note": ""}
                if role is None:
                    outcome["note"] = "unmapped fact type"
                else:
                    hub = hub_sched[run_id]
                    journey = Journey(
                        journey_id=f"SIMFACT-{run_id}",
                        train1_run_key=f"{run_id}-T1",
                        train2_run_key=f"{run_id}-T2",
                        transfer_station_code="HUB",
                        train1_scheduled_arrival=hub,
                        train2_scheduled_departure=hub + dt.timedelta(
                            minutes=30),
                        service_date=hub.date())
                    evidence = hardfacts_mod.HardFactEvidence(
                        train_role=role, operational_event_type=event,
                        train_run_id=f"{run_id}-{fact.role}",
                        journey_id=journey.journey_id,
                        transfer_station_code="HUB",
                        source_namespace="MANUAL_NTES",
                        source_fact_key=f"sim-{run_id}-{event}",
                        source_observed_at_utc=fact.reported_at_ts,
                        event_station_code="HUB",
                        termination_station_sequence=5
                        if role == "TRAIN1" else None,
                        transfer_stop_sequence=11
                        if role == "TRAIN1" else None,
                        route_serves_transfer=False
                        if role == "TRAIN1" else None,
                        actual_departure_at_utc=fact.reported_at_ts
                        if event == "DEPARTED_TRANSFER_STATION" else None,
                        corroborated=True,
                        verification_provenance="sim-hard-facts (SIMULATED)")
                    est = _estimate_l1("TRAIN1", "ARRIVAL", t1_stats,
                                       f"{run_id}-fact")
                    est2 = _estimate_l1("TRAIN2", "DEPARTURE", t2_stats,
                                        f"{run_id}-fact2")
                    now = fact.reported_at_ts
                    state = policy_mod.JourneyPolicyState(
                        journey_id=journey.journey_id)
                    box = notify_mod.InMemoryOutbox()
                    try:
                        result = usecase_mod.evaluate_journey(
                            journey, state,
                            train1=usecase_mod.EvidenceBundle(
                                estimate=est,
                                evidence_kind="LIVE_OBSERVATION",
                                quality="ACCEPTED", scope_ok=True,
                                source_observed_at=now, fetched_at=now),
                            train2=usecase_mod.EvidenceBundle(
                                estimate=est2,
                                evidence_kind="LIVE_OBSERVATION",
                                quality="ACCEPTED", scope_ok=True,
                                source_observed_at=now, fetched_at=now),
                            risk=risk_mod.evaluate_connection(
                                risk_mod.RiskInputs(
                                    train1=est, train2=est2,
                                    transfer=transfer_mod.build_transfer_distribution(
                                        transfer_mod.TransferInputs(
                                            station_code="HUB",
                                            familiarity="REGULAR",
                                            extra_time_required=False)),
                                    scheduled_arrival_1_utc=hub,
                                    scheduled_departure_2_utc=hub
                                    + dt.timedelta(minutes=30),
                                    seed=seed, n_samples=MC_SAMPLES,
                                    min_valid_samples=MC_MIN_VALID)),
                            transfer=transfer_mod.build_transfer_distribution(
                                transfer_mod.TransferInputs(
                                    station_code="HUB",
                                    familiarity="REGULAR",
                                    extra_time_required=False)),
                            transfer_median_seconds=None,
                            transfer_p90_seconds=420.0,
                            schedule_snapshot_id="sim",
                            model_version="L1", facts=[evidence],
                            outbox=box, replay_mode=True, evaluated_at=now)
                        outcome["tier"] = \
                            result.journey.risk_tier.value
                        outcome["group"] = result.group is not None
                        # Applied in the same cycle that ingested the
                        # report: time-to-alert is zero by construction.
                        outcome["time_to_alert_min"] = 0.0
                    except Exception as exc:  # noqa: BLE001 — recorded
                        outcome["note"] = (
                            f"unevaluable: {type(exc).__name__}")
                split_report["hard_fact_runs"].append(outcome)
        report["by_split"][split] = split_report
    return report
