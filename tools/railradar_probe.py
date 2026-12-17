"""RailRadar Phase 1 manual probe runner (stdlib only).

Safety contract (frozen v0.8 + ADR-004):
- One outbound request per invocation, sequential use only.
- No automatic retries, no background polling.
- Outbound requests go only to https://api.railradar.in (pinned host).
  The Bearer key is never attached to any other host.
- Reserve and persist the attempt in docs/phase-1/quota-ledger.csv
  BEFORE any network I/O; every reservation counts (max 30 total).
- A process-exclusive lock spans reservation through finalization so
  concurrent invocations cannot reuse attempt numbers or issue
  simultaneous requests.
- Ledger writes are atomic and validated; a malformed ledger fails
  closed without touching history.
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
import time
import urllib.parse
import urllib.request
import urllib.error
from contextlib import contextmanager
from datetime import datetime, timezone

try:
    import fcntl
except ImportError:  # non-Unix platforms have no flock; fail closed at lock time
    fcntl = None  # type: ignore[assignment]

MAX_ATTEMPTS = 30
REQUEST_TIMEOUT_SECONDS = 15
LOCK_TIMEOUT_SECONDS = 60
ALLOWED_SCHEME = "https"
ALLOWED_HOST = "api.railradar.in"
ALLOWED_PORTS = (None, 443)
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


def _fail_closed(message: str) -> None:
    raise SystemExit(f"probe refused: {message}")


def resolve_base_url() -> str:
    """Return the single permitted base URL, strictly validated.

    The `RAILRADAR_API_BASE_URL` override survives only for backward
    compatibility and must itself resolve to exactly
    https://api.railradar.in (default port, no userinfo, no path).
    Anything else fails closed before any network I/O.
    """
    env_base = os.environ.get("RAILRADAR_API_BASE_URL", "").strip()
    if not env_base or "example.invalid" in env_base:
        return DEFAULT_BASE_URL
    candidate = env_base.rstrip("/")
    validate_request_url(candidate + "/v1/")
    return candidate


def validate_request_url(url: str) -> urllib.parse.SplitResult:
    """Reject any URL that is not https://api.railradar.in[:443]/... .

    Checks scheme, exact hostname (case-insensitive), userinfo absence,
    port allowlist and path scope. Fails closed with SystemExit without
    touching the network, so the Bearer key can never be sent elsewhere.
    """
    try:
        parts = urllib.parse.urlsplit(url)
    except Exception:
        _fail_closed("unparseable request URL")
    if parts.scheme.lower() != ALLOWED_SCHEME:
        _fail_closed(f"request scheme must be https (got {redact(parts.scheme or 'none')})")
    hostname = (parts.hostname or "").lower().rstrip(".")
    if hostname != ALLOWED_HOST:
        _fail_closed(f"request host must be exactly {ALLOWED_HOST}")
    if parts.username or parts.password:
        _fail_closed("request URL must not carry userinfo")
    try:
        port = parts.port
    except ValueError:
        _fail_closed("request URL carries an invalid port")
    if port not in ALLOWED_PORTS:
        _fail_closed(f"request port {port} is not permitted")
    if not parts.path.startswith("/v1/"):
        _fail_closed("request path must stay under /v1/")
    return parts


def build_station_search_url(query: str, limit: int) -> tuple[str, str]:
    params = urllib.parse.urlencode({"q": query, "limit": limit})
    endpoint = f"/v1/lookup/search/stations?{params}"
    url = resolve_base_url() + endpoint
    validate_request_url(url)
    return url, endpoint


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


def _lock_path(ledger: str) -> str:
    return ledger + ".lock"


@contextmanager
def hold_ledger_lock(ledger: str, timeout: float = LOCK_TIMEOUT_SECONDS):
    """Hold an exclusive advisory lock for the ledger's critical section.

    The caller is expected to keep this lock across reservation, network
    I/O and finalization so concurrent invocations serialize fully.
    Fails closed on timeout or when file locking is unavailable.
    """
    if fcntl is None:
        _fail_closed("file locking is unavailable on this platform")
    os.makedirs(os.path.dirname(os.path.abspath(ledger)), exist_ok=True)
    fh = open(_lock_path(ledger), "a+b")
    locked = False
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    _fail_closed("could not acquire the ledger lock; another probe may be running")
                time.sleep(0.05)
        yield
    finally:
        if locked:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()


def _write_header(path: str) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        fh.write(",".join(LEDGER_COLUMNS) + "\n")
        fh.flush()
        try:
            os.fsync(fh.fileno())
        except OSError:
            pass


def load_ledger_rows(path: str) -> list[dict]:
    """Read and strictly validate the ledger; fail closed on any defect.

    The file is never repaired, migrated or truncated here: a header
    mismatch, ragged row, non-integer or duplicate attempt number, or an
    unreadable file aborts the probe so existing history cannot be lost.
    A missing or empty ledger is the only case initialized (header only).
    """
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        _write_header(path)
        return []
    try:
        with open(path, "r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != LEDGER_COLUMNS:
                _fail_closed(
                    "ledger header mismatch; refusing to rewrite history "
                    "(manual inspection required)"
                )
            rows = []
            for raw in reader:
                if (
                    raw is None
                    or None in raw
                    or set(raw.keys()) != set(LEDGER_COLUMNS)
                    or any(value is None for value in raw.values())
                ):
                    _fail_closed("ledger has a ragged row; manual inspection required")
                rows.append({col: raw.get(col, "") for col in LEDGER_COLUMNS})
    except SystemExit:
        raise
    except Exception as exc:
        _fail_closed(f"ledger cannot be read safely ({type(exc).__name__})")
    seen: set[int] = set()
    for row in rows:
        try:
            attempt = int(str(row.get("attempt", "")).strip())
        except (ValueError, AttributeError):
            _fail_closed("ledger has a non-integer attempt number; manual inspection required")
        if attempt <= 0:
            _fail_closed("ledger has a non-positive attempt number; manual inspection required")
        if attempt in seen:
            _fail_closed("ledger has a duplicate attempt number; manual inspection required")
        seen.add(attempt)
        if not str(row.get("timestamp_utc", "")).strip() or not str(
            row.get("http_status", "")
        ).strip():
            _fail_closed("ledger has a row with missing timestamp or status")
    return rows


def read_ledger_rows(path: str) -> list[dict]:
    """Backward-compatible alias for the strict ledger loader."""
    return load_ledger_rows(path)


def next_attempt_number(rows: list[dict]) -> int:
    best = 0
    for row in rows:
        best = max(best, int(str(row.get("attempt", "0")).strip() or "0"))
    return best + 1


def _atomic_write_ledger(path: str, rows: list[dict]) -> None:
    """Replace the ledger atomically: temp file + fsync + os.replace.

    The original file is left untouched until the complete replacement is
    durable, so a crash mid-write cannot truncate attempt history.
    """
    directory = os.path.dirname(os.path.abspath(path))
    tmp_path = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp_path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=LEDGER_COLUMNS, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({col: row.get(col, "") for col in LEDGER_COLUMNS})
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        try:
            os.replace(tmp_path, path)
        except Exception as exc:
            _fail_closed(f"ledger cannot be written safely ({type(exc).__name__})")
        try:
            dir_fd = os.open(directory, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(dir_fd)
        except OSError:
            pass
        finally:
            os.close(dir_fd)
    finally:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass


def _reserve_under_lock(path: str, endpoint: str, purpose: str) -> tuple[int, str]:
    """Append a RESERVED row; the caller must hold the ledger lock."""
    rows = load_ledger_rows(path)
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


def reserve_attempt(path: str, endpoint: str, purpose: str) -> tuple[int, str]:
    """Reserve one attempt under the exclusive ledger lock."""
    with hold_ledger_lock(path):
        return _reserve_under_lock(path, endpoint, purpose)


def _finalize_under_lock(
    path: str,
    attempt: int,
    http_status: str,
    trace_id: str,
    quota: dict,
    succeeded: bool,
    notes: str,
) -> None:
    """Finalize a reserved row via atomic replacement; lock must be held."""
    rows = load_ledger_rows(path)
    updated = False
    for row in rows:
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
    if not updated:
        raise SystemExit(f"ledger update failed: attempt {attempt} not found")
    _atomic_write_ledger(path, rows)


def finalize_attempt(
    path: str,
    attempt: int,
    http_status: str,
    trace_id: str,
    quota: dict,
    succeeded: bool,
    notes: str,
) -> None:
    """Finalize one attempt under the exclusive ledger lock."""
    with hold_ledger_lock(path):
        _finalize_under_lock(path, attempt, http_status, trace_id, quota, succeeded, notes)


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


ALLOWED_METHODS = ("GET", "POST")
MAX_BODY_BYTES = 4096


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every HTTP redirect at the transport layer.

    Returning None makes the error chain raise HTTPError instead of
    opening a follow-up request, so the Bearer credential can never be
    forwarded to a redirect target — same host or otherwise. Callers
    treat the 3xx exactly like any other non-2xx response: one counted
    attempt, no second request, no retry.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_protected_opener = None


def _transport():
    """Opener mirroring urlopen defaults except redirects are refused.

    This is the only network transport the runner may use; there is no
    alternate unprotected urlopen path.
    """
    global _protected_opener
    if _protected_opener is None:
        opener = urllib.request.OpenerDirector()
        for klass in (
            urllib.request.ProxyHandler,
            urllib.request.UnknownHandler,
            urllib.request.HTTPHandler,
            urllib.request.HTTPSHandler,
            urllib.request.HTTPDefaultErrorHandler,
            _RefuseRedirect,
            urllib.request.FTPHandler,
            urllib.request.FileHandler,
            urllib.request.HTTPErrorProcessor,
            urllib.request.DataHandler,
        ):
            opener.add_handler(klass())
        _protected_opener = opener
    return _protected_opener

# Allowlisted response keys (lowercased, underscores removed) kept by the
# sanitizer. Everything else — including unknown provider fields — is
# dropped so raw payloads are never retained.
_SANITIZE_KEEP_KEYS = frozenset(
    [
        "code", "name", "city", "isactive", "haltcount",
        "stationcode", "stationname",
        "trainnumber", "trainname", "number",
        "status", "islive", "trackingmode", "provenance", "source",
        "sequence", "platform", "ishalt",
        "scheduledarrival", "actualarrival", "scheduleddeparture",
        "actualdeparture", "arrivalday", "departureday",
        "delayminutes", "delayarrival", "delaydeparture", "speedkmh",
        "date", "startdate", "lastupdatedat",
        "origin", "destination", "departure", "arrival",
        "durationminutes", "transferminutes", "transfers", "stops",
        "count", "total", "success", "message",
        "type", "category", "waitminutes", "risk",
        "expecteddelayminutes", "delayknown", "reliability",
    ]
)
_SANITIZE_DROP_SUBSTRINGS = ("key", "token", "secret", "auth", "password", "email", "phone")
_SANITIZE_MAX_DEPTH = 10
_SANITIZE_MAX_LIST_ITEMS = 60
_SANITIZE_MAX_SCALARS = 800
_SANITIZE_MAX_STRING = 160


def _sanitize_key(key: str) -> str:
    return str(key).lower().replace("_", "")


def sanitize_payload(payload, _depth: int = 0, _seen: list | None = None):
    """Keep only allowlisted scalar fields; drop everything else.

    Returns a JSON-safe structure with no credentials, no raw provider
    detail and bounded size. Unknown fields are dropped, never retained.
    """
    if _seen is None:
        _seen = [0]
    if isinstance(payload, dict):
        if _depth >= _SANITIZE_MAX_DEPTH:
            return {}
        out: dict = {}
        for key, value in payload.items():
            norm = _sanitize_key(key)
            if any(drop in norm for drop in _SANITIZE_DROP_SUBSTRINGS):
                continue
            if isinstance(value, (dict, list, tuple)):
                # Always descend into containers so allowlisted fields
                # nested under unknown envelope keys are still found;
                # unknown scalar siblings are dropped below.
                kept = sanitize_payload(value, _depth + 1, _seen)
                if kept in ({}, []):
                    continue
                out[str(key)[:64]] = kept
                continue
            if norm not in _SANITIZE_KEEP_KEYS:
                continue
            if _seen[0] >= _SANITIZE_MAX_SCALARS:
                break
            kept = sanitize_payload(value, _depth + 1, _seen)
            if kept is None:
                continue
            out[str(key)[:64]] = kept
        return out
    if isinstance(payload, (list, tuple)):
        return [
            item
            for item in (
                sanitize_payload(v, _depth + 1, _seen)
                for v in payload[: _SANITIZE_MAX_LIST_ITEMS]
            )
            if item is not None
        ]
    if isinstance(payload, bool):
        _seen[0] += 1
        return payload
    if isinstance(payload, (int, float)):
        _seen[0] += 1
        return payload
    if isinstance(payload, str):
        _seen[0] += 1
        return payload[:_SANITIZE_MAX_STRING]
    return None


def _walk_values(payload, key_norm: str) -> list:
    """Collect scalar values stored under an allowlist-normalized key."""
    found: list = []
    stack = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if _sanitize_key(key) == key_norm and isinstance(value, (str, int, float)):
                    found.append(value)
                elif isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    return found


def _walk_train_numbers(payload) -> list[str]:
    """Collect train numbers from `trainNumber` fields and `train.number` objects."""
    numbers: list[str] = []
    for value in _walk_values(payload, "trainnumber"):
        text = str(value)
        if text and text not in numbers:
            numbers.append(text)
    stack = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                if _sanitize_key(key) == "train" and isinstance(value, dict):
                    number = value.get("number", value.get("trainNumber", ""))
                    text = str(number)
                    if text and text not in numbers:
                        numbers.append(text)
                elif isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(node)
    return numbers


def summarize_journey_plan(payload) -> dict:
    """Count connecting itineraries separately from direct services.

    Returns {"connecting": n, "direct": m, "trains": [...]} with sanitized
    leg train numbers. `direct[]` entries are point-to-point trains, not
    connecting itineraries, so the two categories are never merged into a
    single itinerary count.
    """
    connecting: list = []
    direct: list = []
    stack = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                norm = _sanitize_key(key)
                if norm == "itineraries" and isinstance(value, list):
                    connecting.extend(v for v in value if isinstance(v, dict))
                elif norm == "direct" and isinstance(value, list):
                    direct.extend(v for v in value if isinstance(v, dict))
                elif isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(node, list):
            stack.extend(v for v in node if isinstance(v, (dict, list)))
    trains: list[str] = []
    for itinerary in connecting[:10]:
        for number in _walk_values(itinerary, "trainnumber")[:4]:
            text = str(number)
            if text and text not in trains:
                trains.append(text)
    return {"connecting": len(connecting), "direct": len(direct), "trains": trains[:10]}


def do_request(
    url: str, api_key: str, method: str = "GET", body: dict | None = None
) -> tuple[int, object, object, bytes]:
    """Single HTTPS request to the pinned host with finite timeout, no retries.

    The URL is re-validated here so the Bearer key is attached only to
    https://api.railradar.in. Returns (status, headers, parsed_json_or_None,
    raw_bytes_for_parsing_only). Callers must not persist raw bytes.
    Transport errors propagate so the caller can finalize the reservation.
    """
    if method not in ALLOWED_METHODS:
        _fail_closed(f"request method {method} is not permitted")
    validate_request_url(url)
    data = None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": "crossover-phase1-probe/1.0",
    }
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        if len(data) > MAX_BODY_BYTES:
            _fail_closed("request body exceeds the probe size cap")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with _transport().open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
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
    url, endpoint = build_station_search_url(query, limit)
    ledger = ledger_path()

    # One exclusive lock spans reservation, network I/O and finalization:
    # concurrent invocations serialize instead of reusing attempt numbers
    # or issuing simultaneous requests.
    with hold_ledger_lock(ledger):
        attempt, reserved_at = _reserve_under_lock(ledger, endpoint, purpose)
        try:
            status, headers, payload, _raw = do_request(url, api_key)
        except SystemExit:
            raise
        except Exception as exc:
            err = redact(f"{type(exc).__name__}: {exc}", api_key)
            _finalize_under_lock(
                ledger, attempt, "REQUEST_FAILED", "", {}, False, f"transport error {err}"[:500]
            )
            print(redact(f"attempt={attempt} status=REQUEST_FAILED notes=transport error {err}", api_key))
            return 1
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
        _finalize_under_lock(
            ledger, attempt, str(status), redact(trace_id, api_key), quota, ok, notes
        )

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


def run_live_probe(
    method: str,
    endpoint: str,
    body: dict | None,
    purpose: str,
    evidence_out: str = "",
    kind: str = "generic",
) -> int:
    """One hardened live probe of any /v1/ endpoint (single request, no retry).

    Shares the station-search safety contract: pinned host, exclusive lock
    across reservation/request/finalization, atomic crash-safe ledger and
    sanitized allowlisted evidence only. `kind` selects the notes profile:
    `stations`, `journey`, `train` or `generic`.
    """
    api_key = get_api_key()
    if method not in ALLOWED_METHODS:
        _fail_closed(f"request method {method} is not permitted")
    url = resolve_base_url() + endpoint
    validate_request_url(url)
    ledger = ledger_path()

    with hold_ledger_lock(ledger):
        attempt, reserved_at = _reserve_under_lock(ledger, endpoint, purpose)
        try:
            status, headers, payload, _raw = do_request(url, api_key, method, body)
        except SystemExit:
            raise
        except Exception as exc:
            err = redact(f"{type(exc).__name__}: {exc}", api_key)
            _finalize_under_lock(
                ledger, attempt, "REQUEST_FAILED", "", {}, False, f"transport error {err}"[:500]
            )
            print(redact(f"attempt={attempt} status=REQUEST_FAILED notes=transport error {err}", api_key))
            return 1
        quota = extract_quota(headers)
        trace_id = extract_trace_id(payload) if isinstance(payload, dict) else ""
        ok = 200 <= status < 300
        notes = ""
        extra: dict = {}
        if ok:
            if kind == "stations":
                count, matches = extract_station_matches(payload)
                codes = ",".join(m["code"] for m in matches if m["code"]) or "none"
                notes = f"stations count={count} codes={codes}"
                extra = {"station_count": count, "station_matches": matches}
            elif kind == "journey":
                summary = summarize_journey_plan(payload)
                trains = summary["trains"]
                notes = (
                    f"connecting={summary['connecting']} "
                    f"direct={summary['direct']} "
                    f"trains={','.join(trains) or 'none'}"
                )
                extra = {
                    "connecting_itineraries": summary["connecting"],
                    "direct_services": summary["direct"],
                    "leg_trains": trains,
                }
            elif kind == "train":
                numbers = _walk_train_numbers(payload)[:6]
                statuses = [str(v) for v in _walk_values(payload, "status")[:2]]
                delays = [str(v) for v in _walk_values(payload, "delayminutes")[:2]]
                notes = (
                    f"trains={','.join(numbers) or 'none'} "
                    f"status={','.join(statuses) or 'none'} "
                    f"delay={','.join(delays) or 'none'}"
                )
                extra = {"train_numbers": numbers, "statuses": statuses, "delays": delays}
            else:
                count = len(payload.get("data", [])) if isinstance(payload, dict) else -1
                notes = f"status={status} data_len={count}"
        else:
            code = extract_error_code(payload) if isinstance(payload, dict) else ""
            notes = f"error status={status} code={code or 'unknown'}"
        notes = redact(notes, api_key)
        _finalize_under_lock(
            ledger, attempt, str(status), redact(trace_id, api_key), quota, ok, notes
        )

    sanitized = {
        "attempt": attempt,
        "timestamp_utc": reserved_at,
        "endpoint": endpoint,
        "purpose": purpose,
        "http_status": status,
        "trace_id": redact(trace_id, api_key),
        "quota": quota,
        "kind": kind,
        "succeeded": ok,
        "sanitized": sanitize_payload(payload),
    }
    sanitized.update(extra)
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
    parser.add_argument("--method", default="", help="generic probe method (GET/POST); empty selects station search")
    parser.add_argument("--endpoint", default="", help="generic probe endpoint path under /v1/")
    parser.add_argument("--body", default="", help="generic probe JSON body (POST only)")
    parser.add_argument(
        "--kind", default="generic", help="notes profile: stations, journey, train or generic"
    )
    args = parser.parse_args(argv)
    if args.method or args.endpoint:
        if args.method not in ALLOWED_METHODS:
            raise SystemExit("generic probe method must be GET or POST")
        if not args.endpoint.startswith("/v1/"):
            raise SystemExit("generic probe endpoint must stay under /v1/")
        body = None
        if args.body:
            if args.method != "POST":
                raise SystemExit("request body needs POST")
            try:
                body = json.loads(args.body)
            except json.JSONDecodeError:
                raise SystemExit("request body must be valid JSON")
            if not isinstance(body, dict):
                raise SystemExit("request body must be a JSON object")
        if args.kind not in ("stations", "journey", "train", "generic"):
            raise SystemExit("unknown notes kind")
        return run_live_probe(args.method, args.endpoint, body, args.purpose, args.evidence_out, args.kind)
    if not 1 <= args.limit <= 50:
        raise SystemExit("limit must be 1-50")
    return run_station_search(args.q, args.limit, args.purpose, args.evidence_out)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

