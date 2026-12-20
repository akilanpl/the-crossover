"""SIMULATED corridor loader (synthetic stress test only).

Reads `stop_observations.csv`, `journey_labels.csv` and
`hard_facts.csv` from a `corridor_sim_v1` directory into plain
dataclasses. Adapts hub rows to the repo's own `DelaySample`
history structure for tooling reuse — but every adapted sample
carries dataset_revision `corridor_sim_v1`, which the real
`profiles.build_profile` path refuses (see the guard test).

`generator_truth.csv` is never read here: `_read_csv` refuses any
filename containing "truth", so day_stress/fog_day cannot enter
any model input frame.
"""
from __future__ import annotations

import csv
import dataclasses
import datetime as dt
import json
import os

SIM_DATASET_REVISION = "corridor_sim_v1"
SIM_PROVENANCE = "SIMULATED"


@dataclasses.dataclass(frozen=True)
class SimObservation:
    """One stop_event row."""

    run_id: str
    service_date: dt.date
    split: str
    train_no: str
    role: str
    stop_seq: int
    stop_code: str
    event: str
    sched_ts: dt.datetime
    actual_ts: dt.datetime | None
    delay_min: float | None
    observed: bool
    report_lag_min: float | None
    stops_remaining: int
    provenance: str


@dataclasses.dataclass(frozen=True)
class SimLabel:
    """One journey_labels row."""

    run_id: str
    service_date: dt.date
    split: str
    sched_buffer_min: float
    t1_hub_arr_delay_min: float | None
    t2_hub_dep_delay_min: float | None
    delay_gap_min: float | None
    miss_delay_based: int | None
    miss_any: int
    hard_fact_type: str
    assumed_transfer_min: float
    cutoff_min: float


@dataclasses.dataclass(frozen=True)
class SimHardFact:
    """One hard_facts row."""

    run_id: str
    service_date: dt.date
    split: str
    train_no: str
    role: str
    event_type: str
    reported_at_ts: dt.datetime
    source: str
    provenance: str


@dataclasses.dataclass(frozen=True)
class SimCorridor:
    """Everything the stress tests may touch (never generator_truth)."""

    root: str
    manifest: dict
    observations: tuple
    labels: tuple
    hard_facts: tuple


def _read_csv(root: str, name: str) -> list[dict]:
    if "truth" in name:
        raise ValueError("generator truth must never enter model inputs")
    path = os.path.join(root, name)
    if not os.path.exists(path):
        raise FileNotFoundError(f"simulated dataset file missing: {path}")
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _date(value: str) -> dt.date:
    return dt.date.fromisoformat(value)


def _instant(value: str) -> dt.datetime | None:
    if not value:
        return None
    parsed = dt.datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


def _number(value: str):
    if value is None or value == "":
        return None
    return float(value)


def load_sim_corridor(root: str) -> SimCorridor:
    """Load and cross-check the simulated corridor against its manifest."""
    with open(os.path.join(root, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    if manifest.get("provenance") != SIM_PROVENANCE:
        raise ValueError("refusing non-SIMULATED directory as sim input")
    observations = tuple(
        SimObservation(
            run_id=r["run_id"], service_date=_date(r["service_date"]),
            split=r["split"], train_no=r["train_no"], role=r["role"],
            stop_seq=int(r["stop_seq"]), stop_code=r["stop_code"],
            event=r["event"], sched_ts=_instant(r["sched_ts"]),
            actual_ts=_instant(r["actual_ts"]),
            delay_min=_number(r["delay_min"]),
            observed=r["observed"] == "1",
            report_lag_min=_number(r["report_lag_min"]),
            stops_remaining=int(r["stops_remaining"]),
            provenance=r["provenance"])
        for r in _read_csv(root, "stop_observations.csv"))
    labels = tuple(
        SimLabel(
            run_id=r["run_id"], service_date=_date(r["service_date"]),
            split=r["split"], sched_buffer_min=float(r["sched_buffer_min"]),
            t1_hub_arr_delay_min=_number(r["t1_hub_arr_delay_min"]),
            t2_hub_dep_delay_min=_number(r["t2_hub_dep_delay_min"]),
            delay_gap_min=_number(r["delay_gap_min"]),
            miss_delay_based=int(r["miss_delay_based"])
            if r["miss_delay_based"] != "" else None,
            miss_any=int(r["miss_any"]), hard_fact_type=r["hard_fact_type"],
            assumed_transfer_min=float(r["assumed_transfer_min"]),
            cutoff_min=float(r["cutoff_min"]))
        for r in _read_csv(root, "journey_labels.csv"))
    hard_facts = tuple(
        SimHardFact(
            run_id=r["run_id"], service_date=_date(r["service_date"]),
            split=r["split"], train_no=r["train_no"], role=r["role"],
            event_type=r["event_type"],
            reported_at_ts=_instant(r["reported_at_ts"]),
            source=r["source"], provenance=r["provenance"])
        for r in _read_csv(root, "hard_facts.csv"))
    expected = (manifest.get("generator_sanity", {})
                .get("runs_per_split", {}))
    actual: dict = {}
    for label in labels:
        actual[label.split] = actual.get(label.split, 0) + 1
    if expected and actual != {k: int(v) for k, v in expected.items()}:
        raise ValueError(
            f"sim label counts {actual} disagree with manifest {expected}")
    return SimCorridor(root=root, manifest=manifest,
                       observations=observations, labels=labels,
                       hard_facts=hard_facts)


def to_delay_samples(observations: list[SimObservation]) -> list:
    """Adapt hub observations to DelaySample (SIMULATED revision).

    Missing observations (observed=0, blank delay) are dropped here —
    they are never treated as zero delay — and every sample is
    stamped so the real profile path refuses it.
    """
    from crossover.history import ARRIVAL, DEPARTURE, DelaySample
    samples = []
    for obs in observations:
        if not obs.observed or obs.delay_min is None:
            continue
        event = ARRIVAL if obs.event == "ARR" else DEPARTURE
        samples.append(DelaySample(
            train_number=obs.train_no, station_code=obs.stop_code,
            stop_sequence=obs.stop_seq, event=event,
            service_date=obs.service_date,
            delay_minutes=int(round(obs.delay_min)), reported=True,
            run_quality=None, source_file="stop_observations.csv",
            dataset_revision=SIM_DATASET_REVISION))
    return samples
