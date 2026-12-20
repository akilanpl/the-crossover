#!/usr/bin/env python3
"""
Synthetic two-train corridor for The CrossOver.

PROVENANCE: SIMULATED. Every value here comes from a seeded random process, not from
real trains or passengers. Use it to exercise and stress-test the pipeline (model fitting,
alert backtest, reliability tooling, demo replay). It is NOT evidence about real-world
accuracy and must never be merged into real profiles or used to promote calibration.

Usage:  python3 make_synthetic_corridor.py --out corridor_sim_v1
"""
import argparse, hashlib, json, os
from datetime import date, datetime, timedelta
import numpy as np
import pandas as pd

SEED = 20261220
START, END = date(2024, 6, 1), date(2026, 2, 28)
TRAIN_END, VAL_END = date(2025, 7, 31), date(2025, 10, 31)   # time-ordered split

T1, T2 = "SIM-T1", "SIM-T2"
# (stop_code, minutes after origin departure). T1 leaves 06:00, T2 leaves 11:47.
T1_STOPS = [("S1A", 0), ("S1B", 38), ("S1C", 74), ("S1D", 119), ("S1E", 161), ("S1F", 203),
            ("S1G", 247), ("S1H", 290), ("S1I", 331), ("S1J", 372), ("S1K", 411), ("HUB", 455)]
T2_STOPS = [("S2A", 0), ("S2B", 29), ("S2C", 71), ("S2D", 98), ("HUB", 118)]
T1_START_MIN, T2_START_MIN = 6 * 60, 11 * 60 + 47
T2_HUB_DWELL = 20                 # scheduled dwell at the hub (arr 13:45, dep 14:05)
T2_ABSORB_MIN = 3                 # arrival lateness the dwell can absorb
SCHED_BUFFER = 30                 # T2 scheduled departure minus T1 scheduled arrival
ASSUMED_TRANSFER_MIN, CUTOFF_MIN = 8, 2
SWEEP_BUFFERS = [15, 20, 25, 30, 40, 50, 60]


def month_fog_prob(d):
    return {12: 0.32, 1: 0.32, 2: 0.12, 11: 0.12}.get(d.month, 0.02)


def ts(d, minutes):
    return (datetime.combine(d, datetime.min.time()) + timedelta(minutes=int(minutes))).isoformat()


def simulate(out):
    rng = np.random.default_rng(SEED)
    days = [START + timedelta(days=i) for i in range((END - START).days + 1)]
    obs, labels, facts, truth = [], [], [], []
    stress, fog_prev = 0.0, False

    for d in days:
        run_id = f"SIM-{d.isoformat()}"
        split = "train" if d <= TRAIN_END else ("val" if d <= VAL_END else "test")
        stress = 0.45 * stress + np.sqrt(1 - 0.45 ** 2) * rng.normal()
        p_fog = min(0.7, month_fog_prob(d) * (1.8 if fog_prev else 1.0))
        fog = bool(rng.random() < p_fog); fog_prev = fog
        truth.append(dict(run_id=run_id, service_date=d.isoformat(), day_stress=round(stress, 3),
                          fog_day=int(fog), note="GENERATOR INTERNALS - NOT A MODEL FEATURE"))
        s_pos = max(stress, 0.0)
        # shared network disruption that hits both trains the same day (drives T1/T2 dependence)
        common = rng.exponential(14) if rng.random() < 0.10 + 0.40 * fog + 0.04 * s_pos else 0.0
        h1, h2 = int(rng.integers(1, len(T1_STOPS) - 1)), int(rng.integers(1, len(T2_STOPS)))

        # ---- Train 1 delay walk ----
        d1 = max(-2.0, rng.normal(0, 1.5))
        if rng.random() < 0.18 + 0.05 * s_pos + 0.25 * fog:
            d1 += rng.exponential(12)
        t1_delays = [d1]
        for hop in range(1, len(T1_STOPS)):
            rec = min(0.07 * max(d1, 0), 4.0)
            eps = rng.normal(0.35 * stress + (1.0 if fog else 0.0), 1.6)
            jump = rng.exponential(9 + 8 * fog) if rng.random() < 0.035 + 0.02 * s_pos + 0.11 * fog else 0.0
            d1 = max(-3.0, d1 - rec + eps + jump + (0.8 * common if hop == h1 else 0.0))
            t1_delays.append(d1)
        t1_delays = [int(round(x)) for x in t1_delays]

        # ---- Train 2 delay walk to the hub ----
        d2 = rng.normal(0, 1.5)
        if rng.random() < 0.15 + 0.35 * fog + 0.06 * s_pos:
            d2 += rng.exponential(9)
        t2_delays = [d2]
        for hop in range(1, len(T2_STOPS)):
            rec = min(0.15 * max(d2, 0), 3.0)
            jump = rng.exponential(7) if rng.random() < 0.03 + 0.10 * fog + 0.02 * s_pos else 0.0
            d2 = max(-3.0, d2 - rec + rng.normal(0.5 * stress + (0.8 if fog else 0.0), 1.2) + jump + (1.0 * common if hop == h2 else 0.0))
            t2_delays.append(d2)
        t2_arr_hub = int(round(t2_delays[-1]))
        t2_dep_hub = int(round(max(t2_arr_hub - T2_ABSORB_MIN, 0) + rng.exponential(1.8)))
        t2_delays = [int(round(x)) for x in t2_delays]

        # ---- Hard facts (rare) ----
        t2_cancelled = rng.random() < (0.04 if fog else 0.012)
        t1_diverted_at = int(rng.integers(3, 9)) if rng.random() < 0.006 else None
        t2_early = (not t2_cancelled) and rng.random() < 0.015
        if t2_early:
            t2_dep_hub = -int(rng.integers(2, 6))
        sched_t2_dep = T2_START_MIN + T2_STOPS[-1][1] + T2_HUB_DWELL - 0  # clock minute
        # T2 hub arrival clock = start + 118 ; departure = arrival + dwell

        # ---- Emit Train 1 rows ----
        n1 = len(T1_STOPS)
        for k, ((code, off), dl) in enumerate(zip(T1_STOPS, t1_delays)):
            if t1_diverted_at is not None and k > t1_diverted_at:
                break
            is_hub = k == n1 - 1
            sched = T1_START_MIN + off
            missing = (not is_hub) and k > 0 and rng.random() < (0.14 if fog else 0.08)
            lag = (int(rng.integers(20, 61)) if rng.random() < 0.10 else int(round(rng.exponential(3)))) if not missing else None
            obs.append(dict(run_id=run_id, service_date=d.isoformat(), split=split, train_no=T1, role="T1",
                            stop_seq=k, stop_code=code, event="DEP" if k == 0 else "ARR",
                            sched_ts=ts(d, sched), actual_ts=None if missing else ts(d, sched + dl),
                            delay_min=None if missing else dl, observed=0 if missing else 1,
                            report_lag_min=lag, stops_remaining=n1 - 1 - k, provenance="SIMULATED"))

        # ---- Emit Train 2 rows ----
        n2 = len(T2_STOPS)
        for k, ((code, off), dl) in enumerate(zip(T2_STOPS, t2_delays)):
            is_hub = k == n2 - 1
            sched = T2_START_MIN + off
            missing = (not is_hub) and k > 0 and rng.random() < (0.14 if fog else 0.08)
            lag = (int(rng.integers(20, 61)) if rng.random() < 0.10 else int(round(rng.exponential(3)))) if not missing else None
            obs.append(dict(run_id=run_id, service_date=d.isoformat(), split=split, train_no=T2, role="T2",
                            stop_seq=k, stop_code=code, event="DEP" if k == 0 else "ARR",
                            sched_ts=ts(d, sched), actual_ts=None if missing else ts(d, sched + dl),
                            delay_min=None if missing else dl, observed=0 if missing else 1,
                            report_lag_min=lag, stops_remaining=n2 - 1 - k, provenance="SIMULATED"))
        hub_arr_sched = T2_START_MIN + T2_STOPS[-1][1]
        if not t2_cancelled:
            obs.append(dict(run_id=run_id, service_date=d.isoformat(), split=split, train_no=T2, role="T2",
                            stop_seq=n2 - 1, stop_code="HUB", event="DEP",
                            sched_ts=ts(d, hub_arr_sched + T2_HUB_DWELL),
                            actual_ts=ts(d, hub_arr_sched + T2_HUB_DWELL + t2_dep_hub), delay_min=t2_dep_hub,
                            observed=1, report_lag_min=int(round(rng.exponential(2))), stops_remaining=0,
                            provenance="SIMULATED"))

        # ---- Hard fact rows ----
        def fact(train, role, etype, lead_before_dep):
            facts.append(dict(run_id=run_id, service_date=d.isoformat(), split=split, train_no=train, role=role,
                              event_type=etype,
                              reported_at_ts=ts(d, hub_arr_sched + T2_HUB_DWELL - lead_before_dep),
                              source="MANUAL_NTES_SIMULATED", provenance="SIMULATED"))
        if t2_cancelled: fact(T2, "T2", "CANCELLED", int(rng.integers(40, 150)))
        if t1_diverted_at is not None: fact(T1, "T1", "DIVERTED", int(rng.integers(60, 200)))
        if t2_early: fact(T2, "T2", "DEPARTED_EARLY", -int(rng.integers(0, 3)))

        # ---- Journey label ----
        t1_hub = None if t1_diverted_at is not None else t1_delays[-1]
        t2_hub = None if t2_cancelled else t2_dep_hub
        hf = ("T2_CANCELLED" if t2_cancelled else "T1_DIVERTED" if t1_diverted_at is not None
              else "T2_DEPARTED_EARLY" if t2_early else "")
        eligible = t1_hub is not None and t2_hub is not None
        miss_delay = int((t1_hub - t2_hub) > SCHED_BUFFER - ASSUMED_TRANSFER_MIN - CUTOFF_MIN) if eligible else None
        labels.append(dict(run_id=run_id, service_date=d.isoformat(), split=split, sched_buffer_min=SCHED_BUFFER,
                           t1_hub_arr_delay_min=t1_hub, t2_hub_dep_delay_min=t2_hub,
                           delay_gap_min=(t1_hub - t2_hub) if eligible else None,
                           miss_delay_based=miss_delay,
                           miss_any=1 if (t2_cancelled or t1_diverted_at is not None) else miss_delay,
                           hard_fact_type=hf, assumed_transfer_min=ASSUMED_TRANSFER_MIN, cutoff_min=CUTOFF_MIN,
                           label_basis="SIMULATED: fixed assumed transfer time; not a passenger outcome",
                           provenance="SIMULATED"))

    os.makedirs(out, exist_ok=True)
    files = {"stop_observations.csv": pd.DataFrame(obs), "journey_labels.csv": pd.DataFrame(labels),
             "hard_facts.csv": pd.DataFrame(facts), "generator_truth.csv": pd.DataFrame(truth)}
    for name, df in files.items():
        for c in ("delay_min", "t1_hub_arr_delay_min", "t2_hub_dep_delay_min", "delay_gap_min",
                  "miss_delay_based", "miss_any", "report_lag_min"):
            if c in df.columns:
                df[c] = df[c].astype("Int64")
        df.to_csv(os.path.join(out, name), index=False)
    return files


def sanity(files):
    lab, obs = files["journey_labels.csv"], files["stop_observations.csv"]
    el = lab.dropna(subset=["delay_gap_min"]).copy()
    el["delay_gap_min"] = el["delay_gap_min"].astype(float)
    res = {"runs_per_split": lab["split"].value_counts().to_dict(),
           "hard_fact_runs_per_split": lab[lab.hard_fact_type != ""].groupby("split").size().to_dict()}
    q = lambda s: {k: float(np.percentile(s, p)) for k, p in (("q10", 10), ("q50", 50), ("q90", 90), ("max", 100))}
    res["t1_hub_arr_delay_quantiles"] = {s: q(g.t1_hub_arr_delay_min.astype(float)) for s, g in el.groupby("split")}
    res["t2_hub_dep_delay_quantiles"] = {s: q(g.t2_hub_dep_delay_min.astype(float)) for s, g in el.groupby("split")}
    res["t1_t2_hub_delay_correlation_all"] = float(np.corrcoef(el.t1_hub_arr_delay_min.astype(float),
                                                                el.t2_hub_dep_delay_min.astype(float))[0, 1])
    res["t1_t2_hub_delay_spearman_all"] = float(el.t1_hub_arr_delay_min.astype(float).corr(el.t2_hub_dep_delay_min.astype(float), method="spearman"))
    sweep = {}
    for b in SWEEP_BUFFERS:
        thr = b - ASSUMED_TRANSFER_MIN - CUTOFF_MIN
        sweep[str(b)] = {s: dict(n=int(len(g)), misses=int((g.delay_gap_min > thr).sum()),
                                 miss_rate=round(float((g.delay_gap_min > thr).mean()), 4))
                         for s, g in el.groupby("split")}
    res["counterfactual_buffer_sweep_misses"] = sweep

    # Learnability check only (NOT validation): do horizon-aware intervals beat a fixed spread?
    t1 = obs[(obs.role == "T1") & (obs.observed == 1)].copy()
    t1["delay_min"] = t1.delay_min.astype(float)
    hub = t1[t1.stop_code == "HUB"].set_index("run_id").delay_min.rename("hub")
    t1 = t1.join(hub, on="run_id").dropna(subset=["hub"])
    t1["chg"] = t1.hub - t1.delay_min
    tr, te = t1[t1.split == "train"], t1[t1.split == "test"]
    q10 = tr.groupby("stops_remaining").chg.quantile(0.10)
    q90 = tr.groupby("stops_remaining").chg.quantile(0.90)
    learn = {}
    for sr in (8, 5, 3, 1):
        g = te[te.stops_remaining == sr]
        if not len(g):
            continue
        fx_lo, fx_hi = g.delay_min - 12.8, g.delay_min + 12.8          # fixed sigma 10 min, 80% band
        hz_lo, hz_hi = g.delay_min + q10[sr], g.delay_min + q90[sr]    # horizon-aware empirical band
        learn[str(sr)] = dict(
            n=int(len(g)),
            fixed_sigma_coverage=round(float(((g.hub >= fx_lo) & (g.hub <= fx_hi)).mean()), 3),
            fixed_sigma_width=round(25.6, 1),
            horizon_coverage=round(float(((g.hub >= hz_lo) & (g.hub <= hz_hi)).mean()), 3),
            horizon_width=round(float((q90[sr] - q10[sr])), 1))
    res["learnability_check_test_split_not_validation"] = learn

    # Naive rule lead: first stop where observed delay > (buffer - transfer - cutoff) among test misses at 30 min
    thr = SCHED_BUFFER - ASSUMED_TRANSFER_MIN - CUTOFF_MIN
    miss_ids = set(el[(el.split == "test") & (el.delay_gap_min > thr)].run_id)
    first = []
    for rid in miss_ids:
        g = t1[(t1.run_id == rid) & (t1.delay_min > thr)]
        first.append(int(g.stops_remaining.max()) if len(g) else -1)
    res["naive_rule_test_misses_at_30min_buffer"] = dict(
        n_misses=len(miss_ids), never_fired_before_hub=int(sum(1 for x in first if x < 0)),
        median_stops_remaining_at_first_fire=float(np.median([x for x in first if x >= 0])) if any(x >= 0 for x in first) else None)
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default="corridor_sim_v1")
    a = ap.parse_args()
    files = simulate(a.out)
    san = sanity(files)
    h = hashlib.sha256()
    for n in sorted(files):
        h.update(open(os.path.join(a.out, n), "rb").read())
    manifest = dict(
        dataset_id="corridor_sim_v1", provenance="SIMULATED", seed=SEED, generator="make_synthetic_corridor.py",
        date_range=[START.isoformat(), END.isoformat()],
        split_rule=dict(train=f"<= {TRAIN_END}", val=f"{TRAIN_END} < d <= {VAL_END}", test=f"> {VAL_END}",
                        note="time-ordered; test deliberately covers a winter (fog-heavy) season"),
        trains=dict(T1=T1, T2=T2, hub="HUB", t1_stops=len(T1_STOPS), t2_stops=len(T2_STOPS),
                    scheduled_buffer_min=SCHED_BUFFER),
        label_parameters=dict(assumed_transfer_min=ASSUMED_TRANSFER_MIN, cutoff_min=CUTOFF_MIN,
                              rule="miss if T1 hub arrival delay - T2 hub departure delay > buffer - transfer - cutoff"),
        sweep_buffers=SWEEP_BUFFERS, content_sha256=h.hexdigest(), generator_sanity=san,
        allowed_use="pipeline testing, model-ladder mechanics, alert-backtest mechanics, demo replay (label SIMULATED)",
        forbidden_use="real-world accuracy claims; calibration fitting or promotion; merging into real profiles",
    )
    json.dump(manifest, open(os.path.join(a.out, "manifest.json"), "w"), indent=2)
    print(json.dumps(san, indent=2))
