"""SIMULATED model ladder: fit L2b on sim train, score on val/test.

Synthetic stress test only — every output carries SIMULATED. The
sim history NEVER enters `profiles.build_profile` (guarded): L1
aggregates here are computed locally from the train split, and L2's
prior is a manually built, sim-marked DelayProfile used transiently
for scoring, never persisted or merged into real profiles.

Scored per stops-remaining value (8, 5, 3, 1): MAE, 80% interval
coverage/width (L1 empirical, L2b bucket, L2 normal-approx and
labelled as such; L0 is point-only), and pinball loss. L2b is gated
the way L3 is: bucket support on train AND test-MAE advantage over
L1 and persistence, reported plainly either way.
"""
from __future__ import annotations

import datetime as dt
import math
import statistics

from crossover import calibration as calibration_mod
from crossover import forecast as forecast_mod
from crossover import profiles as profiles_mod
from crossover import sim_loader
from crossover.enums import DataConfidence, Provenance
from crossover.forecast import DelayEstimate

R_VALUES = (8, 5, 3, 1)
LIVE_SIGMA = 5.0
STATUS = "SIMULATED synthetic stress test"


def _quantiles(values: list[float]) -> dict:
    ordered = sorted(values)
    return {
        "n": len(ordered),
        "mean": statistics.fmean(ordered),
        "std": statistics.pstdev(ordered) if len(ordered) > 1 else 0.0,
        "q10": profiles_mod.quantile_linear(ordered, 0.10),
        "q50": profiles_mod.quantile_linear(ordered, 0.50),
        "q90": profiles_mod.quantile_linear(ordered, 0.90),
    }


def _sim_prior(hub_delays: list[float]) -> profiles_mod.DelayProfile:
    """Transient sim-marked prior for scoring only (never persisted)."""
    stats = _quantiles(hub_delays)
    scope = profiles_mod.ProfileScope(
        train_number="SIM-T1", operator_namespace="SIM",
        provider_namespace="SIM", station_code="HUB", stop_sequence=11,
        event="ARRIVAL", date_from=dt.date(2024, 6, 1),
        date_to=dt.date(2026, 2, 28),
        dataset_revision="corridor_sim_v1")
    return profiles_mod.DelayProfile(
        scope=scope, n_observed=stats["n"], n_excluded_unreported=0,
        n_excluded_missing=0, mean_minutes=stats["mean"],
        variance_minutes=stats["std"] ** 2,
        median_minutes=stats["q50"], q10_minutes=stats["q10"],
        q50_minutes=stats["q50"], q90_minutes=stats["q90"],
        min_minutes=None, max_minutes=None,
        profile_id="sim-ladder-prior",
        note="SIMULATED transient scoring prior")


def _runs(corridor) -> dict:
    grouped: dict = {}
    for obs in corridor.observations:
        if obs.train_no != "SIM-T1" or not obs.observed \
                or obs.delay_min is None:
            continue
        grouped.setdefault(obs.run_id, {"split": obs.split, "stops": []})
        grouped[obs.run_id]["stops"].append(obs)
    return grouped


def run_ladder(sim_root: str) -> dict:
    """Fit on train, score val/test. Returns a JSON-safe report."""
    corridor = sim_loader.load_sim_corridor(sim_root)
    runs = _runs(corridor)
    by_split: dict = {"train": [], "val": [], "test": []}
    for run_id, run in runs.items():
        hub = [o for o in run["stops"] if o.stop_code == "HUB"
               and o.event == "ARR"]
        if not hub:
            continue
        by_split[run["split"]].append((run_id, run, hub[0].delay_min))

    train_hub = [h for _, _, h in by_split["train"]]
    changes = []
    for _, run, hub_delay in by_split["train"]:
        for obs in run["stops"]:
            if obs.stop_code == "HUB" or obs.stops_remaining is None:
                continue
            changes.append((obs.stops_remaining, hub_delay - obs.delay_min))
    buckets = forecast_mod.fit_l2b_buckets(changes)
    bucket_support = {f"{k[0]}-{k[1]}": v["n"] for k, v in buckets.items()}
    fallback_reasons: dict = {}
    l1_stats = _quantiles(train_hub)
    prior = _sim_prior(train_hub)

    def score(split: str) -> dict:
        rows = sorted(by_split[split], key=lambda t: t[0])
        per_r: dict = {}
        persist_errs: dict = {}
        prev_hub = None
        for r_value in R_VALUES:
            errs: dict = {"L0": [], "L1": [], "L2": [], "L2b": []}
            cover: dict = {"L1": [], "L2": [], "L2b": []}
            width: dict = {"L1": [], "L2": [], "L2b": []}
            pin: dict = {"L0": [], "L1": [], "L2": [], "L2b": []}
            for _, run, hub_delay in rows:
                stops = [o for o in run["stops"]
                         if o.stops_remaining == r_value
                         and o.stop_code != "HUB"]
                if not stops:
                    continue
                obs = stops[0]
                current = obs.delay_min
                age = obs.report_lag_min or 0.0
                # L0: carry forward.
                errs["L0"].append(abs(current - hub_delay))
                pin["L0"].append(calibration_mod.pinball_loss(
                    0.5, current, hub_delay))
                # L1: train empirical quantiles.
                errs["L1"].append(abs(l1_stats["q50"] - hub_delay))
                cover["L1"].append(
                    l1_stats["q10"] <= hub_delay <= l1_stats["q90"])
                width["L1"].append(l1_stats["q90"] - l1_stats["q10"])
                for q, key in ((0.1, "q10"), (0.5, "q50"), (0.9, "q90")):
                    pin["L1"].append(calibration_mod.pinball_loss(
                        q, l1_stats[key], hub_delay))
                # L2: existing blend over stale-aware live estimate.
                live = DelayEstimate(
                    train_role="TRAIN1", event="ARRIVAL", usable=True,
                    mean_minutes=current, sigma_minutes=LIVE_SIGMA,
                    age_minutes=age, mean_provenance=Provenance.SIMULATED,
                    confidence=DataConfidence.DEGRADED,
                    observation_id=f"{obs.run_id}-{r_value}")
                blended = forecast_mod.l2_freshness_estimate(
                    live, prior, train_role="TRAIN1", event="ARRIVAL",
                    unavailable_reason="sim-ladder")
                if blended.usable:
                    errs["L2"].append(
                        abs(blended.mean_minutes - hub_delay))
                    half = 1.2815515655446004 * blended.sigma_minutes
                    cover["L2"].append(
                        blended.mean_minutes - half <= hub_delay
                        <= blended.mean_minutes + half)
                    width["L2"].append(2 * half)
                    pin["L2"].append(calibration_mod.pinball_loss(
                        0.5, blended.mean_minutes, hub_delay))
                # L2b: horizon-aware estimate.
                l2b = forecast_mod.train1_l2b(
                    current, r_value, buckets, fallback_profile=prior)
                if not l2b.usable:
                    for reason in l2b.reasons:
                        fallback_reasons[reason] = \
                            fallback_reasons.get(reason, 0) + 1
                    continue
                errs["L2b"].append(abs(l2b.mean_minutes - hub_delay))
                if l2b.q10_minutes is not None:
                    cover["L2b"].append(
                        l2b.q10_minutes <= hub_delay <= l2b.q90_minutes)
                    width["L2b"].append(
                        l2b.q90_minutes - l2b.q10_minutes)
                    for q, key in ((0.1, "q10_minutes"), (0.5, "q50_minutes"),
                                   (0.9, "q90_minutes")):
                        pin["L2b"].append(calibration_mod.pinball_loss(
                            q, getattr(l2b, key), hub_delay))
                else:
                    pin["L2b"].append(calibration_mod.pinball_loss(
                        0.5, l2b.mean_minutes, hub_delay))
            table = {}
            for method in ("L0", "L1", "L2", "L2b"):
                entry = {
                    "n": len(errs[method]),
                    "mae": (sum(errs[method]) / len(errs[method])
                            if errs[method] else None),
                    "pinball_mean": (sum(pin[method]) / len(pin[method])
                                     if pin[method] else None),
                }
                if method in cover and cover[method]:
                    entry["coverage_80"] = sum(cover[method]) / len(
                        cover[method])
                    entry["width_mean"] = sum(width[method]) / len(
                        width[method])
                else:
                    entry["coverage_80"] = None
                    entry["width_mean"] = None
                table[method] = entry
            per_r[str(r_value)] = table
            persist_errs[str(r_value)] = None
        # Persistence baseline: previous run's hub delay, same split.
        for r_value in R_VALUES:
            hub_series = [h for _, _, h in rows]
            errs = [abs(hub_series[i - 1] - hub_series[i])
                    for i in range(1, len(hub_series))]
            persist_errs[str(r_value)] = (
                sum(errs) / len(errs)) if errs else None
        return {"per_stops_remaining": per_r,
                "persistence_mae": persist_errs}

    val = score("val")
    test = score("test")
    required = [(0, 2), (3, 5), (6, 10), (11, None)]
    gate = {"support_ok": all(
        k in buckets and buckets[k]["n"]
        >= forecast_mod.L2B_MIN_BUCKET_RUNS for k in required),
            "margins": {}, "pass": False}
    margins = {}
    for r_value in R_VALUES:
        key = str(r_value)
        l2b = test["per_stops_remaining"][key]["L2b"]["mae"]
        l1 = test["per_stops_remaining"][key]["L1"]["mae"]
        persist = test["persistence_mae"][key]
        margins[key] = {
            "l2b_mae": l2b, "l1_mae": l1, "persistence_mae": persist,
            "beats_l1": l2b is not None and l1 is not None and l2b < l1,
            "beats_persistence": l2b is not None and persist is not None
            and l2b < persist,
        }
    gate["margins"] = margins
    gate["pass"] = gate["support_ok"] and all(
        m["beats_l1"] and m["beats_persistence"] for m in margins.values())
    return {
        "status": STATUS,
        "buckets": bucket_support,
        "fallback_reasons": fallback_reasons,
        "l1_train_stats": {k: v for k, v in l1_stats.items()},
        "val": val, "test": test, "gate": gate,
    }
