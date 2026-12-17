"""Approved historical dataset adapter (Phase 3, offline).

Source: `pjay-in/indian-railways-delays`, config `2026-10-10_` ONLY, pinned
revision recorded in the profile scope. The older config is never read.

Boundaries (owner-approved for local experimental work):

- Reported actual values are training targets. Estimated or missing
  actuals are NEVER turned into zero; they are excluded by the documented
  filter and counted.
- Train 1 uses the arrival signal, Train 2 the departure signal; the two
  are never interchanged.
- Records key on (train run, station, stop sequence); repeated station
  visits in one run stay distinct.
- Raw Parquet stays in git-ignored local storage. Only aggregate profiles
  (counts, quantiles, lineage) may leave the local directory.
- Publisher CC BY 4.0 attribution and the unconfirmed-upstream caveat
  travel with every profile (see `data-provenance.md`).

Parquet access is an offline development capability: `pyarrow` is imported
lazily inside the reader so the domain core never depends on it. Tests use
in-memory row sources and never touch Parquet or the network.
"""
from __future__ import annotations

import dataclasses
import datetime as dt

from crossover.domain import ensure_utc

DATASET_ID = "pjay-in/indian-railways-delays"
APPROVED_CONFIG = "2026-10-10_"
EXCLUDED_CONFIG = "2025-02-08_2026-02-07"
DATASET_LICENCE = "CC BY 4.0"
TRANSFORM_VERSION = "HISTORY_ADAPTER_V1"

ARRIVAL = "ARRIVAL"
DEPARTURE = "DEPARTURE"


class HistoryError(Exception):
    pass


@dataclasses.dataclass(frozen=True)
class DelaySample:
    """One audited historical event observation (never a raw payload)."""

    train_number: str
    station_code: str
    stop_sequence: int
    event: str
    service_date: dt.date
    delay_minutes: int
    reported: bool
    run_quality: float | None
    source_file: str = ""
    dataset_revision: str = ""

    def __post_init__(self) -> None:
        if self.event not in (ARRIVAL, DEPARTURE):
            raise ValueError("event must be ARRIVAL or DEPARTURE")
        if not self.train_number or not self.station_code:
            raise ValueError("train and station identity required")
        if isinstance(self.service_date, dt.datetime) or not isinstance(
                self.service_date, dt.date):
            raise ValueError("service_date must be a date")
        if isinstance(self.delay_minutes, bool) or not isinstance(
                self.delay_minutes, int):
            raise ValueError("delay_minutes must be an integer")


def coerce_row(row: dict, *, source_file: str = "",
               dataset_revision: str = "") -> DelaySample | None:
    """Map one dataset-shaped mapping to a DelaySample, or None.

    Returns None (excluded, never zeroed) when the actual value is missing
    or the row's reported flag is not an explicit True. Raises HistoryError
    on structurally invalid rows.
    """
    try:
        train = str(row.get("train_number", ""))
        station = str(row.get("station_code", ""))
        seq = row.get("seq")
        start = row.get("start_date")
        event = row.get("event", ARRIVAL)
        delay = row.get("delay_minutes")
        reported = row.get("reported")
        quality = row.get("run_quality")
    except AttributeError as exc:
        raise HistoryError(f"row is not a mapping: {exc}") from exc
    if not train or not station:
        raise HistoryError("row lacks train or station identity")
    if isinstance(seq, bool) or not isinstance(seq, int):
        raise HistoryError("row lacks a valid stop sequence")
    if isinstance(start, dt.datetime):
        start = start.date()
    if not isinstance(start, dt.date):
        raise HistoryError("row lacks a valid service date")
    if event not in (ARRIVAL, DEPARTURE):
        raise HistoryError(f"unknown event: {event}")
    if reported is not True:
        return None
    if delay is None or isinstance(delay, bool) or not isinstance(delay, (int, float)):
        return None
    if quality is not None and not isinstance(quality, (int, float)):
        raise HistoryError("run_quality must be numeric or null")
    return DelaySample(
        train_number=train, station_code=station, stop_sequence=seq,
        event=event, service_date=start, delay_minutes=int(delay),
        reported=True,
        run_quality=None if quality is None else float(quality),
        source_file=source_file, dataset_revision=dataset_revision)


class RowSource:
    """Row port. Parquet and in-memory sources implement `iter_rows`."""

    def iter_rows(self):
        raise NotImplementedError


class ListRowSource(RowSource):
    """In-memory rows for tests and synthetic fixtures (no Parquet)."""

    def __init__(self, rows: list[dict]):
        self._rows = list(rows)

    def iter_rows(self):
        return iter(self._rows)


class ParquetRowSource(RowSource):
    """Offline Parquet reader over the approved local directory.

    Only files under `data/` (the newer config layout) are read; anything
    resembling the excluded config path raises HistoryError.
    """

    def __init__(self, dataset_root: str, *, dataset_revision: str,
                 columns: tuple | None = None):
        import os
        self._root = dataset_root
        self._revision = dataset_revision
        self._columns = columns
        data_dir = os.path.join(dataset_root, "data")
        if not os.path.isdir(data_dir):
            raise HistoryError(f"approved data/ layout missing under {dataset_root}")
        for here, _dirs, files in os.walk(dataset_root):
            rel = os.path.relpath(here, dataset_root)
            if rel.split(os.sep)[0] == EXCLUDED_CONFIG or any(
                    EXCLUDED_CONFIG in f for f in files):
                raise HistoryError("excluded dataset config present: refusing to read")
        self._os = os

    def _parquet(self):
        try:
            import pyarrow.parquet as pq
        except ImportError as exc:
            raise HistoryError(
                "pyarrow is required for Parquet reads (offline dev only)") from exc
        return pq

    def files(self) -> list[str]:
        out = []
        for here, _dirs, files in self._os.walk(self._os.path.join(self._root, "data")):
            for name in sorted(files):
                if name.endswith(".parquet"):
                    out.append(self._os.path.join(here, name))
        return sorted(out)

    def iter_rows(self):
        pq = self._parquet()
        for path in self.files():
            table = pq.read_table(path, columns=self._columns)
            for row in table.to_pylist():
                yield {"source_file": path, **row}


def split_event_rows(row: dict) -> list[dict]:
    """Expand one dataset stop row into arrival and/or departure candidates.

    Train 1 consumes the arrival candidate, Train 2 the departure
    candidate; candidates are independent and never merged. A candidate
    is emitted whenever the scheduled event exists, so missing actuals
    are counted as exclusions downstream instead of vanishing silently.
    """
    out = []
    if (row.get("scheduled_arrival") is not None
            or row.get("actual_arrival") is not None
            or row.get("arrival_delay_min") is not None):
        out.append({**row, "event": ARRIVAL,
                    "delay_minutes": row.get("arrival_delay_min"),
                    "reported": row.get("arrival_reported")})
    if (row.get("scheduled_departure") is not None
            or row.get("actual_departure") is not None
            or row.get("departure_delay_min") is not None):
        out.append({**row, "event": DEPARTURE,
                    "delay_minutes": row.get("departure_delay_min"),
                    "reported": row.get("departure_reported")})
    return out


def select_samples(source: RowSource, *, train_number: str, station_code: str,
                   event: str, date_from: dt.date | None = None,
                   date_to: dt.date | None = None,
                   dataset_revision: str = "") -> tuple[list[DelaySample], dict]:
    """Select audited samples for one train/station/event scope.

    Keys records by (run, station, stop sequence); repeated visits stay
    distinct. Returns (samples, filter_report) with exclusion counts.
    """
    if event not in (ARRIVAL, DEPARTURE):
        raise HistoryError(f"unknown event: {event}")
    samples: list[DelaySample] = []
    report = {"scanned": 0, "kept": 0, "excluded_unreported": 0,
              "excluded_missing_delay": 0, "excluded_invalid_row": 0}
    for row in source.iter_rows():
        if (str(row.get("train_number", "")) != train_number
                or str(row.get("station_code", "")) != station_code):
            continue
        start = row.get("start_date")
        if isinstance(start, dt.datetime):
            start = start.date()
        if not isinstance(start, dt.date):
            report["excluded_invalid_row"] += 1
            continue
        if date_from is not None and start < date_from:
            continue
        if date_to is not None and start > date_to:
            continue
        report["scanned"] += 1
        for candidate in split_event_rows(row):
            if candidate["event"] != event:
                continue
            if candidate.get("reported") is not True:
                report["excluded_unreported"] += 1
                continue
            if candidate.get("delay_minutes") is None:
                report["excluded_missing_delay"] += 1
                continue
            try:
                sample = coerce_row(candidate,
                                    source_file=str(row.get("source_file", "")),
                                    dataset_revision=dataset_revision)
            except HistoryError:
                report["excluded_invalid_row"] += 1
                continue
            if sample is None:
                report["excluded_missing_delay"] += 1
                continue
            samples.append(sample)
            report["kept"] += 1
    samples.sort(key=lambda s: (s.service_date, s.stop_sequence))
    return samples, report


def verify_dataset_revision(manifest: dict, expected_revision: str,
                            expected_config: str = APPROVED_CONFIG) -> None:
    """Confirm a manifest describes the approved pinned configuration."""
    if manifest.get("dataset_id") != DATASET_ID:
        raise HistoryError("manifest is for an unexpected dataset")
    if manifest.get("config") != expected_config:
        raise HistoryError("manifest config is not the approved configuration")
    if manifest.get("revision_sha") != expected_revision:
        raise HistoryError("manifest revision does not match the pinned revision")
