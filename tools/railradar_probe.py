"""RailRadar Phase 1 manual probe runner (stdlib only).

Safety contract (frozen v0.8 + ADR-004):
- One outbound request per invocation, sequential use only.
- No automatic retries, no background polling.
- Reserve and persist the attempt in docs/phase-1/quota-ledger.csv
  BEFORE any network I/O; every reservation counts (max 30 total).
- Bearer auth from RAILRADAR_API_KEY; never log or persist the key.
- Finite timeout (15s). Never store raw response bodies or credentials.
- Record endpoint, timestamp, status, trace ID, sanitized observations
  and all four X-RateLimit-* headers.

Tests must mock the network layer; live quota is never spent in tests.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import urllib.parse
import urllib.request
import urllib.error
from datetime import datetime, timezone

MAX_ATTEMPTS = 30
REQUEST_TIMEOUT_SECONDS = 15
DEFAULT_BASE_URL = "https://api.railradar.in"
LEDGER_COLUMNS = [
    "attempt",
    "timestamp_utc",
    "endpoint",
    "purpose",
    "http_status",
    "trace_id",
    "limit_month",
    "remaining_month",
    "limit_min",
    "remaining_min",
    "succeeded",
    "notes",
]

_API_KEY_PATTERN = re.compile(r"rg_[A-Za-z0-9_\-]+")


def utc_now_z() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def get_api_key() -> str:
    key = os.environ.get("RAILRADAR_API_KEY", "")
    if not key or not key.strip():
        raise SystemExit("missing RAILRADAR_API_KEY (set it in the environment; never commit it)")
    return key.strip()


def base_url() -> str:
    env_base = os.environ.get("RAILRADAR_API_BASE_URL", "").strip()
    if env_base and "example.invalid" not in env_base:
        return env_base.rstrip("/")
    return DEFAULT_BASE_URL


def redact(text: str, key: str = "") -> str:
    out = text
    if key and key in out:
        out = out.replace(key, "[REDACTED]")
    out = _API_KEY_PATTERN.sub("[REDACTED]", out)
    return out


def ledger_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    repo = os.path.dirname(here)
    return os.path.join(repo, "docs", "phase-1", "quota-ledger.csv")


def read_ledger_rows(path: str) -> list[dict]:
    if not os.path.exists(path):
        return []
    with open(path, "r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return [dict(r) for r in reader]


def next_attempt_number(rows: list[dict]) -> int:
    best = 0
    for row in rows:
        try:
            best = max(best, int(str(row.get("attempt", "0")).strip() or "0"))
        except ValueError:
            continue
    return best + 1


def ensure_ledger_header(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        with open(path, "w", newline="", encoding="utf-8") as fh:
            fh.write(",".join(LEDGER_COLUMNS) + "\n")
        return
    with open(path, "r", newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        existing = reader.fieldnames or []
    if existing != LEDGER_COLUMNS:
        rows = read_ledger_rows(path)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=LEDGER_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({col: row.get(col, "") for col in LEDGER_COLUMNS})


def reserve_attempt(path: str, endpoint: str, purpose: str) -> tuple[int, str]:
    ensure_ledger_header(path)
    rows = read_ledger_rows(path)
    attempt = next_attempt_number(rows)
    if attempt > MAX_ATTEMPTS:
        raise SystemExit(f"quota exhausted: attempt {attempt} exceeds Phase 1 budget of {MAX_ATTEMPTS}")
    timestamp = utc_now_z()
    with open(path, "a", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=LEDGER_COLUMNS, extrasaction="ignore")
        writer.writerow(
            {
                "attempt": attempt,
                "timestamp_utc": timestamp,
                "endpoint": endpoint,
                "purpose": purpose,
                "http_status": "RESERVED",
                "trace_id": "",
                "limit_month": "",
                "remaining_month": "",
                "limit_min": "",
                "remaining_min": "",
                "succeeded": "",
                "notes": "reserved before network I/O",
            }
        )
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass
    return attempt, timestamp


def finalize_attempt(
    path: str,
    attempt: int,
    http_status: str,
    trace_id: str,
    quota: dict,
    succeeded: bool,
    notes: str,
) -> None:
    rows = read_ledger_rows(path)
    updated = False
    for row in rows:
        try:
            if int(str(row.get("attempt", "")).strip()) == attempt:
                row["http_status"] = http_status
                row["trace_id"] = trace_id or ""
                row["limit_month"] = quota.get("limit_month", "")
                row["remaining_month"] = quota.get("remaining_month", "")
                row["limit_min"] = quota.get("limit_min", "")
                row["remaining_min"] = quota.get("remaining_min", "")
                row["succeeded"] = "true" if succeeded else "false"
                row["notes"] = notes[:500]
                updated = True
                break
        except ValueError:
            continue
    if not updated:
        raise SystemExit(f"ledger update failed: attempt {attempt} not found")
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=LEDGER_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in LEDGER_COLUMNS})


def extract_quota(headers) -> dict:
    def get(name: str) -> str:
        try:
            value = headers.get(name, "")
        except Exception:
            value = ""
        return str(value).strip() if value is not None else ""

    return {
        "limit_month": get("X-RateLimit-Limit-Month"),
        "remaining_month": get("X-RateLimit-Remaining-Month"),
        "limit_min": get("X-RateLimit-Limit-Min"),
        "remaining_min": get("X-RateLimit-Remaining-Min"),
    }


def extract_trace_id(payload) -> str:
    try:
        if isinstance(payload, dict):
            meta = payload.get("meta") or {}
            if isinstance(meta, dict) and meta.get("traceId"):
                return str(meta["traceId"])[:200]
    except Exception:
        pass
    return ""


def extract_error_code(payload) -> str:
    try:
        if isinstance(payload, dict):
            error = payload.get("error") or {}
            if isinstance(error, dict) and error.get("code"):
                return str(error["code"])[:200]
    except Exception:
        pass
    return ""


def _station_item(code: str, name: str) -> dict:
    return {"code": str(code)[:32], "name": str(name)[:128]}


def extract_station_matches(payload) -> tuple[int, list[dict]]:
    """Return (count, sanitized [{code, name}]) without keeping raw fields."""
    matches: list[dict] = []
    count = -1
    try:
        if not isinstance(payload, dict):
            return -1, []
        data = payload.get("data", payload)
        items: list = []
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            for key in ("stations", "results", "items", "data"):
                value = data.get(key)
                if isinstance(value, list):
                    items = value
                    break
            if isinstance(data.get("count"), int):
                count = int(data["count"])
            elif isinstance(data.get("total"), int):
                count = int(data["total"])
        for item in items[:5]:
            if not isinstance(item, dict):
                continue
            code = item.get("stationCode", item.get("code", item.get("station_code", "")))
            name = item.get("stationName", item.get("name", item.get("station_name", "")))
            if code or name:
                matches.append(_station_item(code or "", name or ""))
        if count < 0:
            count = len(matches) if items else 0
    except Exception:
        return -1, []
    return count, matches


def do_request(url: str, api_key: str) -> tuple[int, object, object, bytes]:
    """Single HTTP GET with finite timeout and no retries.

    Returns (status, headers, parsed_json_or_None, raw_bytes_for_parsing_only).
    Callers must not persist raw bytes.
    """
    request = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "crossover-phase1-probe/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            status = int(response.status)
            headers = response.headers
            raw = response.read()
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read()
        except Exception:
            raw = b""
        return int(exc.code), exc.headers, _try_parse_json(raw), raw
    parsed = _try_parse_json(raw)
    return status, headers, parsed, raw


def _try_parse_json(raw: bytes):
    try:
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def run_station_search(query: str, limit: int, purpose: str, evidence_out: str = "") -> int:
    api_key = get_api_key()
    params = urllib.parse.urlencode({"q": query, "limit": limit})
    endpoint = f"/v1/lookup/search/stations?{params}"
    url = base_url() + endpoint
    ledger = ledger_path()

    attempt, reserved_at = reserve_attempt(ledger, endpoint, purpose)
    status, headers, payload, _raw = do_request(url, api_key)
    quota = extract_quota(headers)
    trace_id = extract_trace_id(payload) if isinstance(payload, dict) else ""
    ok = 200 <= status < 300
    count, matches = extract_station_matches(payload) if ok else (-1, [])
    if ok:
        codes = ",".join(m["code"] for m in matches if m["code"]) or "none"
        notes = f"stations count={count} codes={codes}"
    else:
        code = extract_error_code(payload) if isinstance(payload, dict) else ""
        notes = f"error status={status} code={code or 'unknown'}"
    notes = redact(notes, api_key)
    finalize_attempt(ledger, attempt, str(status), redact(trace_id, api_key), quota, ok, notes)

    sanitized = {
        "attempt": attempt,
        "timestamp_utc": reserved_at,
        "endpoint": endpoint,
        "purpose": purpose,
        "http_status": status,
        "trace_id": redact(trace_id, api_key),
        "quota": quota,
        "station_query": query,
        "station_count": count,
        "station_matches": matches,
        "succeeded": ok,
    }
    if evidence_out:
        with open(evidence_out, "w", encoding="utf-8") as fh:
            json.dump(sanitized, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    summary = (
        f"attempt={attempt} status={status} "
        f"trace={redact(trace_id, api_key) or 'none'} "
        f"month={quota.get('limit_month', '')}/{quota.get('remaining_month', '')} "
        f"min={quota.get('limit_min', '')}/{quota.get('remaining_min', '')} "
        f"notes={notes}"
    )
    print(redact(summary, api_key))
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="RailRadar Phase 1 manual probe (one request, no retries).")
    parser.add_argument("--q", default="Katpadi", help="station search query")
    parser.add_argument("--limit", type=int, default=5, help="station search limit (1-50)")
    parser.add_argument("--purpose", default="Phase1-Probe001 station code resolution Katpadi")
    parser.add_argument("--evidence-out", default="", help="optional sanitized JSON evidence path")
    args = parser.parse_args(argv)
    if not 1 <= args.limit <= 50:
        raise SystemExit("limit must be 1-50")
    return run_station_search(args.q, args.limit, args.purpose, args.evidence_out)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

