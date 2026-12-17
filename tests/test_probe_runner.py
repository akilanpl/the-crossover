"""Phase 1 probe-runner tests (mocked network only; never spends live quota)."""
import csv
import json
import os
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import railradar_probe as probe


class FakeHeaders(dict):
    def get(self, key, default=""):
        for existing, value in self.items():
            if existing.lower() == key.lower():
                return value
        return default


class ProbeRunnerTests(unittest.TestCase):
    def test_redact_removes_key_and_key_pattern(self):
        key = "rg_test_secret_123"
        text = f"header Bearer {key} failed"
        redacted = probe.redact(text, key)
        self.assertNotIn(key, redacted)
        self.assertIn("[REDACTED]", redacted)
        self.assertNotIn(
            "rg_test_secret_123", probe.redact("leaked rg_test_secret_123 here")
        )

    def test_next_attempt_counts_existing_rows(self):
        rows = [{"attempt": "1"}, {"attempt": "2"}]
        self.assertEqual(probe.next_attempt_number(rows), 3)
        self.assertEqual(probe.next_attempt_number([]), 1)

    def test_load_rejects_bogus_attempt_without_touching_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            with open(ledger, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=probe.LEDGER_COLUMNS)
                writer.writeheader()
                writer.writerow(
                    {
                        "attempt": "bogus",
                        "timestamp_utc": "2026-12-17T00:00:00Z",
                        "endpoint": "/v1/probe",
                        "purpose": "corrupt",
                        "http_status": "200",
                        "trace_id": "",
                        "limit_month": "",
                        "remaining_month": "",
                        "limit_min": "",
                        "remaining_min": "",
                        "succeeded": "true",
                        "notes": "",
                    }
                )
            with open(ledger, "rb") as fh:
                before = fh.read()
            with self.assertRaises(SystemExit):
                probe.load_ledger_rows(ledger)
            with open(ledger, "rb") as fh:
                self.assertEqual(fh.read(), before)

    def test_quota_budget_enforced_before_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            with open(ledger, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=probe.LEDGER_COLUMNS)
                writer.writeheader()
                for i in range(1, 31):
                    writer.writerow(
                        {
                            "attempt": i,
                            "timestamp_utc": "2026-12-17T00:00:00Z",
                            "endpoint": "/v1/probe",
                            "purpose": "fill",
                            "http_status": "200",
                            "trace_id": "",
                            "limit_month": "500",
                            "remaining_month": "400",
                            "limit_min": "30",
                            "remaining_min": "29",
                            "succeeded": "true",
                            "notes": "",
                        }
                    )
            with self.assertRaises(SystemExit) as ctx:
                probe.reserve_attempt(ledger, "/v1/lookup/search/stations?q=x", "over-budget")
            self.assertIn("quota exhausted", str(ctx.exception))

    def test_extract_quota_reads_all_four_headers(self):
        headers = FakeHeaders(
            {
                "X-RateLimit-Limit-Month": "500",
                "X-RateLimit-Remaining-Month": "499",
                "X-RateLimit-Limit-Min": "30",
                "X-RateLimit-Remaining-Min": "29",
            }
        )
        quota = probe.extract_quota(headers)
        self.assertEqual(
            quota,
            {
                "limit_month": "500",
                "remaining_month": "499",
                "limit_min": "30",
                "remaining_min": "29",
            },
        )

    def test_extract_station_matches_keeps_only_code_and_name(self):
        payload = {
            "data": {
                "count": 2,
                "stations": [
                    {
                        "stationCode": "KPD",
                        "stationName": "Katpadi Jn",
                        "secretField": "must-drop",
                        "platform": "1",
                    },
                    {"code": "KPDX", "name": "Katpadi X", "raw": {"a": 1}},
                ],
            },
            "meta": {"traceId": "t-1"},
        }
        count, matches = probe.extract_station_matches(payload)
        self.assertEqual(count, 2)
        self.assertEqual(
            matches,
            [
                {"code": "KPD", "name": "Katpadi Jn"},
                {"code": "KPDX", "name": "Katpadi X"},
            ],
        )
        self.assertNotIn("secretField", json.dumps(matches))

    def test_run_station_search_reserves_then_finalizes_without_raw_body(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            evidence = os.path.join(tmp, "evidence.json")
            payload = {
                "data": [
                    {"stationCode": "KPD", "stationName": "Katpadi Jn", "extra": "drop-me"}
                ],
                "meta": {"traceId": "trace-abc"},
            }
            headers = FakeHeaders(
                {
                    "X-RateLimit-Limit-Month": "500",
                    "X-RateLimit-Remaining-Month": "499",
                    "X-RateLimit-Limit-Min": "30",
                    "X-RateLimit-Remaining-Min": "29",
                }
            )
            seen = {}

            def fake_do_request(url, api_key):
                # Reservation must already be persisted before network I/O.
                with open(ledger, newline="", encoding="utf-8") as fh:
                    rows = list(csv.DictReader(fh))
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["http_status"], "RESERVED")
                seen["auth_uses_key"] = api_key == "rg_unit_test_key"
                self.assertIn("/v1/lookup/search/stations", url)
                return 200, headers, payload, b'{"raw":"bytes"}'

            with patch.object(probe, "ledger_path", return_value=ledger):
                with patch.object(probe, "do_request", side_effect=fake_do_request):
                    with patch.dict(os.environ, {"RAILRADAR_API_KEY": "rg_unit_test_key"}):
                        rc = probe.run_station_search(
                            "Katpadi", 5, "unit-test", evidence_out=evidence
                        )
            self.assertEqual(rc, 0)
            self.assertTrue(seen.get("auth_uses_key"))
            with open(ledger, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["http_status"], "200")
            self.assertEqual(rows[0]["trace_id"], "trace-abc")
            self.assertEqual(rows[0]["remaining_month"], "499")
            self.assertEqual(rows[0]["succeeded"], "true")
            with open(evidence, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertEqual(saved["station_matches"], [{"code": "KPD", "name": "Katpadi Jn"}])
            blob = json.dumps(saved)
            self.assertNotIn("drop-me", blob)
            self.assertNotIn("rg_unit_test_key", blob)
            self.assertNotIn("raw", blob.split("station_matches")[0])


class HostPinningTests(unittest.TestCase):
    def _assert_rejected_before_network(self, url):
        with patch.object(
            probe.urllib.request.OpenerDirector,
            "open",
            side_effect=AssertionError("network used"),
        ):
            with self.assertRaises(SystemExit):
                probe.do_request(url, "rg_unit_test_key")

    def test_http_scheme_rejected(self):
        self._assert_rejected_before_network(
            "http://api.railradar.in/v1/lookup/search/stations?q=x&limit=1"
        )

    def test_alternate_host_rejected(self):
        self._assert_rejected_before_network("https://evil.example.com/v1/probe")

    def test_suffix_trick_host_rejected(self):
        self._assert_rejected_before_network("https://api.railradar.in.evil.com/v1/probe")

    def test_userinfo_rejected(self):
        self._assert_rejected_before_network("https://user:pass@api.railradar.in/v1/probe")

    def test_unexpected_ports_rejected(self):
        self._assert_rejected_before_network("https://api.railradar.in:8443/v1/probe")
        self._assert_rejected_before_network("https://api.railradar.in:80/v1/probe")

    def test_pinned_host_accepted(self):
        parts = probe.validate_request_url("https://api.railradar.in/v1/probe")
        self.assertEqual(parts.hostname, "api.railradar.in")
        parts = probe.validate_request_url("https://api.railradar.in:443/v1/probe")
        self.assertEqual(parts.port, 443)

    def test_evil_base_url_override_rejected_before_network(self):
        with patch.object(
            probe.urllib.request.OpenerDirector,
            "open",
            side_effect=AssertionError("network used"),
        ):
            with patch.dict(
                os.environ, {"RAILRADAR_API_BASE_URL": "https://evil.example.com"}
            ):
                with self.assertRaises(SystemExit):
                    probe.build_station_search_url("Katpadi", 5)

    def test_http_base_url_override_rejected(self):
        with patch.dict(
            os.environ, {"RAILRADAR_API_BASE_URL": "http://api.railradar.in"}
        ):
            with self.assertRaises(SystemExit):
                probe.resolve_base_url()

    def test_exact_base_url_override_accepted(self):
        with patch.dict(
            os.environ, {"RAILRADAR_API_BASE_URL": "https://api.railradar.in"}
        ):
            self.assertEqual(probe.resolve_base_url(), "https://api.railradar.in")


class LedgerValidationTests(unittest.TestCase):
    def _write_ledger(self, path, header, rows):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            fh.write(",".join(header) + "\n")
            for row in rows:
                fh.write(",".join(row) + "\n")

    def _valid_row(self, attempt):
        return [
            str(attempt),
            "2026-12-17T00:00:00Z",
            "/v1/probe",
            "test",
            "200",
            "",
            "500",
            "499",
            "30",
            "29",
            "true",
            "",
        ]

    def _assert_untouched_and_rejected(self, ledger):
        with open(ledger, "rb") as fh:
            before = fh.read()
        with self.assertRaises(SystemExit):
            probe.load_ledger_rows(ledger)
        with self.assertRaises(SystemExit):
            probe.reserve_attempt(ledger, "/v1/probe", "test")
        with open(ledger, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_legacy_header_rejected_without_rewrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            self._write_ledger(
                ledger,
                ["attempt", "timestamp_utc", "endpoint", "purpose", "http_status",
                 "remaining_month", "remaining_min", "succeeded"],
                [["1", "2026-12-17T00:00:00Z", "/v1/p", "t", "200", "99", "9", "true"]],
            )
            self._assert_untouched_and_rejected(ledger)

    def test_duplicate_attempt_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            self._write_ledger(
                ledger, probe.LEDGER_COLUMNS, [self._valid_row(1), self._valid_row(1)]
            )
            self._assert_untouched_and_rejected(ledger)

    def test_ragged_row_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            self._write_ledger(
                ledger, probe.LEDGER_COLUMNS, [self._valid_row(1)[:-3]]
            )
            self._assert_untouched_and_rejected(ledger)

    def test_missing_file_initializes_header_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            rows = probe.load_ledger_rows(ledger)
            self.assertEqual(rows, [])
            with open(ledger, newline="", encoding="utf-8") as fh:
                self.assertEqual(
                    list(csv.reader(fh))[0], probe.LEDGER_COLUMNS
                )


class LockingTests(unittest.TestCase):
    def test_lock_is_exclusive(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            with probe.hold_ledger_lock(ledger, timeout=5):
                with self.assertRaises(SystemExit):
                    with probe.hold_ledger_lock(ledger, timeout=0.2):
                        pass

    def test_concurrent_reservations_get_unique_attempts(self):
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            probe.load_ledger_rows(ledger)
            results, errors = [], []

            def worker():
                try:
                    results.append(probe.reserve_attempt(ledger, "/v1/probe", "t")[0])
                except Exception as exc:  # noqa: BLE001 - collected for assertion
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(errors, [])
            self.assertEqual(sorted(results), list(range(1, 9)))

    def test_concurrent_probes_serialize_network(self):
        import threading
        import time

        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            headers = {
                "X-RateLimit-Limit-Month": "500",
                "X-RateLimit-Remaining-Month": "499",
                "X-RateLimit-Limit-Min": "30",
                "X-RateLimit-Remaining-Min": "29",
            }
            state = {"in_flight": 0, "max_in_flight": 0}
            guard = threading.Lock()

            def fake_do_request(url, api_key):
                with guard:
                    state["in_flight"] += 1
                    state["max_in_flight"] = max(
                        state["max_in_flight"], state["in_flight"]
                    )
                time.sleep(0.05)
                with guard:
                    state["in_flight"] -= 1
                payload = {"data": [], "meta": {"traceId": "t"}}
                return 200, headers, payload, b"{}"

            with patch.object(probe, "ledger_path", return_value=ledger):
                with patch.object(probe, "do_request", side_effect=fake_do_request):
                    with patch.dict(os.environ, {"RAILRADAR_API_KEY": "rg_unit_test_key"}):
                        threads = [
                            threading.Thread(
                                target=probe.run_station_search,
                                args=("Katpadi", 5, "concurrency-test"),
                            )
                            for _ in range(3)
                        ]
                        for thread in threads:
                            thread.start()
                        for thread in threads:
                            thread.join()
            self.assertEqual(state["max_in_flight"], 1)
            attempts = sorted(
                int(r["attempt"]) for r in probe.load_ledger_rows(ledger)
            )
            self.assertEqual(attempts, [1, 2, 3])


class TransportErrorTests(unittest.TestCase):
    def _run_with_failure(self, failure):
        import urllib.error

        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            with patch.object(probe, "ledger_path", return_value=ledger):
                with patch.object(probe, "do_request", side_effect=failure):
                    with patch.dict(os.environ, {"RAILRADAR_API_KEY": "rg_unit_test_key"}):
                        rc = probe.run_station_search("Katpadi", 5, "failure-test")
            rows = probe.load_ledger_rows(ledger)
            return rc, rows

    def test_url_error_finalizes_attempt_as_counted(self):
        import urllib.error

        rc, rows = self._run_with_failure(
            urllib.error.URLError("connection refused")
        )
        self.assertEqual(rc, 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["http_status"], "REQUEST_FAILED")
        self.assertEqual(rows[0]["succeeded"], "false")
        self.assertNotEqual(rows[0]["attempt"], "RESERVED")

    def test_timeout_finalizes_and_releases_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            with patch.object(probe, "ledger_path", return_value=ledger):
                with patch.object(
                    probe, "do_request", side_effect=TimeoutError("timed out")
                ):
                    with patch.dict(os.environ, {"RAILRADAR_API_KEY": "rg_unit_test_key"}):
                        rc = probe.run_station_search("Katpadi", 5, "failure-test")
            self.assertEqual(rc, 1)
            rows = probe.load_ledger_rows(ledger)
            self.assertEqual(rows[0]["http_status"], "REQUEST_FAILED")
            # The lock must be free again for the next invocation.
            with probe.hold_ledger_lock(ledger, timeout=5):
                self.assertEqual(len(probe.load_ledger_rows(ledger)), 1)

    def test_http_429_finalizes_with_quota_headers(self):
        import urllib.error

        body = b'{"success":false,"error":{"code":"TOO_MANY_REQUESTS"}}'
        headers = {
            "X-RateLimit-Limit-Month": "500",
            "X-RateLimit-Remaining-Month": "0",
            "X-RateLimit-Limit-Min": "30",
            "X-RateLimit-Remaining-Min": "0",
        }
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")

            def fake_do_request(url, api_key):
                return 429, headers, {"error": {"code": "TOO_MANY_REQUESTS"}}, body

            with patch.object(probe, "ledger_path", return_value=ledger):
                with patch.object(probe, "do_request", side_effect=fake_do_request):
                    with patch.dict(os.environ, {"RAILRADAR_API_KEY": "rg_unit_test_key"}):
                        rc = probe.run_station_search("Katpadi", 5, "rate-limit-test")
            self.assertEqual(rc, 1)
            rows = probe.load_ledger_rows(ledger)
            self.assertEqual(rows[0]["http_status"], "429")
            self.assertEqual(rows[0]["remaining_month"], "0")
            self.assertEqual(rows[0]["succeeded"], "false")


class AtomicWriteTests(unittest.TestCase):
    def test_finalize_replaces_atomically_and_preserves_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            attempt, _ = probe.reserve_attempt(ledger, "/v1/a", "first")
            probe.reserve_attempt(ledger, "/v1/b", "second")
            replaced = {}

            real_replace = os.replace

            def spy_replace(src, dst):
                replaced["src"] = src
                replaced["dst"] = dst
                self.assertTrue(src.startswith(dst + ".tmp."))
                self.assertEqual(os.path.dirname(src), os.path.dirname(dst))
                return real_replace(src, dst)

            with patch.object(probe.os, "replace", side_effect=spy_replace):
                probe.finalize_attempt(
                    ledger, attempt, "200", "t", {}, True, "ok"
                )
            self.assertEqual(replaced["dst"], ledger)
            rows = probe.load_ledger_rows(ledger)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["http_status"], "200")
            self.assertEqual(rows[1]["http_status"], "RESERVED")


class GenericProbeTests(unittest.TestCase):
    def test_disallowed_method_rejected_before_network(self):
        with patch.object(
            probe.urllib.request.OpenerDirector,
            "open",
            side_effect=AssertionError("network used"),
        ):
            with self.assertRaises(SystemExit):
                probe.do_request("https://api.railradar.in/v1/probe", "k", method="DELETE")

    def test_do_request_uses_protected_transport(self):
        with patch.object(probe, "_transport") as fake_transport:
            fake_transport.return_value.open.side_effect = AssertionError("stub")
            with self.assertRaises(AssertionError):
                probe.do_request("https://api.railradar.in/v1/probe", "k")
            fake_transport.assert_called_once_with()

    def test_post_sends_json_body_to_pinned_host(self):
        captured = {}

        class FakeResponse:
            status = 200
            headers = {}
            def read(self):
                return b'{"success":true,"data":[],"meta":{"traceId":"t"}}'
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        class FakeOpener:
            def open(self, request, timeout=None):
                captured["url"] = request.full_url
                captured["method"] = request.get_method()
                captured["content_type"] = request.get_header("Content-type")
                captured["auth"] = request.get_header("Authorization")
                captured["body"] = request.data
                return FakeResponse()

        with patch.object(probe, "_transport", return_value=FakeOpener()):
            status, _, payload, _ = probe.do_request(
                "https://api.railradar.in/v1/journeys/plan",
                "rg_unit_test_key",
                method="POST",
                body={"stops": ["MAS", "KPD", "SBC"]},
            )
        self.assertEqual(status, 200)
        self.assertEqual(captured["method"], "POST")
        self.assertIn("application/json", captured["content_type"])
        self.assertEqual(captured["auth"], "Bearer rg_unit_test_key")
        self.assertEqual(json.loads(captured["body"]), {"stops": ["MAS", "KPD", "SBC"]})
        self.assertTrue(payload["success"])

    def test_sanitizer_drops_unknown_and_secret_fields(self):
        payload = {
            "success": True,
            "data": [
                {
                    "stationCode": "KPD",
                    "stationName": "Katpadi Jn",
                    "rawBlob": {"nested": "drop-me"},
                    "apiKey": "drop-me",
                    "delayMinutes": 12,
                    "platform": "2",
                }
            ],
            "meta": {"traceId": "t", "source": "hybrid"},
            "credentials": "drop-me",
        }
        clean = probe.sanitize_payload(payload)
        blob = json.dumps(clean)
        self.assertNotIn("drop-me", blob)
        self.assertNotIn("rawBlob", blob)
        self.assertNotIn("apiKey", blob)
        self.assertIn("KPD", blob)
        self.assertIn("hybrid", blob)

    def test_sanitizer_keeps_itinerary_leg_detail(self):
        payload = {
            "data": {
                "segments": [
                    {
                        "plan": {
                            "itineraries": [
                                {
                                    "legs": [
                                        {
                                            "train": {"number": "12675", "name": "X Express"},
                                            "from": {"code": "MAS", "departure": "06:00"},
                                            "to": {"code": "KPD", "arrival": "08:00"},
                                            "durationMinutes": 120,
                                            "mysteryBlob": {"nested": "drop-me"},
                                        }
                                    ],
                                    "transfers": [
                                        {
                                            "station": {"code": "KPD"},
                                            "waitMinutes": 45,
                                            "risk": "safe",
                                        }
                                    ],
                                }
                            ]
                        }
                    }
                ]
            }
        }
        clean = probe.sanitize_payload(payload)
        blob = json.dumps(clean)
        for keeper in ("12675", "06:00", "08:00", "45", "safe"):
            self.assertIn(keeper, blob)
        self.assertNotIn("drop-me", blob)
        self.assertNotIn("mysteryBlob", blob)

    def test_train_number_walker_reads_train_objects(self):
        payload = {
            "data": {
                "trains": [
                    {"train": {"number": "20607", "name": "Vande Bharat"}},
                    {"train": {"number": "12675", "name": "Kovai"}},
                ]
            }
        }
        self.assertEqual(sorted(probe._walk_train_numbers(payload)), ["12675", "20607"])

    def test_journey_summary_counts_itineraries_and_trains(self):
        payload = {
            "success": True,
            "data": {
                "segments": [
                    {
                        "itineraries": [
                            {"legs": [{"trainNumber": "12675"}, {"trainNumber": "12639"}]},
                            {"legs": [{"trainNumber": "12675"}, {"trainNumber": "22637"}]},
                        ]
                    }
                ]
            },
        }
        summary = probe.summarize_journey_plan(payload)
        self.assertEqual(summary["connecting"], 2)
        self.assertEqual(summary["direct"], 0)
        self.assertEqual(sorted(summary["trains"]), ["12639", "12675", "22637"])

    def test_journey_summary_separates_direct_services(self):
        payload = {
            "data": {
                "segments": [
                    {
                        "plan": {
                            "direct": [{"train": {"number": "20607"}}],
                            "itineraries": [{"legs": [{"trainNumber": "12675"}]}],
                        }
                    }
                ]
            }
        }
        summary = probe.summarize_journey_plan(payload)
        self.assertEqual(summary["connecting"], 1)
        self.assertEqual(summary["direct"], 1)
        self.assertEqual(summary["trains"], ["12675"])
        self.assertNotIn("20607", summary["trains"])

    def test_run_live_probe_records_sanitized_evidence_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            evidence = os.path.join(tmp, "evidence.json")
            payload = {
                "success": True,
                "data": [{"trainNumber": "12675", "secret": "drop-me"}],
                "meta": {"traceId": "trace-j"},
            }
            headers = {
                "X-RateLimit-Limit-Month": "500",
                "X-RateLimit-Remaining-Month": "498",
                "X-RateLimit-Limit-Min": "30",
                "X-RateLimit-Remaining-Min": "29",
            }

            def fake_do_request(url, api_key, method="GET", body=None):
                self.assertEqual(method, "POST")
                self.assertIn("/v1/journeys/plan", url)
                return 200, headers, payload, b"raw"

            with patch.object(probe, "ledger_path", return_value=ledger):
                with patch.object(probe, "do_request", side_effect=fake_do_request):
                    with patch.dict(os.environ, {"RAILRADAR_API_KEY": "rg_unit_test_key"}):
                        rc = probe.run_live_probe(
                            "POST",
                            "/v1/journeys/plan",
                            {"stops": ["A", "B"]},
                            "unit-test",
                            evidence_out=evidence,
                            kind="journey",
                        )
            self.assertEqual(rc, 0)
            rows = probe.load_ledger_rows(ledger)
            self.assertEqual(rows[0]["http_status"], "200")
            self.assertEqual(rows[0]["remaining_month"], "498")
            with open(evidence, encoding="utf-8") as fh:
                saved = json.load(fh)
            self.assertNotIn("drop-me", json.dumps(saved))
            self.assertNotIn("rg_unit_test_key", json.dumps(saved))
            self.assertEqual(saved["connecting_itineraries"], 0)
            self.assertEqual(saved["direct_services"], 0)


class RedirectTests(unittest.TestCase):
    @contextmanager
    def _fresh_opener_no_proxy(self):
        clean = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
        with patch.dict(os.environ, clean, clear=True):
            probe._protected_opener = None
            try:
                yield probe._transport()
            finally:
                probe._protected_opener = None

    def _stub_https(self, code, location, calls):
        import email.message

        def fake_https_open(self, request, timeout=None):
            calls.append(request.full_url)
            msg = email.message.Message()
            msg["Location"] = location

            class FakeRedirect:
                def info(self):
                    return msg

                def read(self):
                    return b""

                def geturl(self):
                    return request.full_url

            FakeRedirect.code = code
            FakeRedirect.msg = "redirect"
            return FakeRedirect()

        return patch.object(
            probe.urllib.request.HTTPSHandler, "https_open", fake_https_open
        )

    def _assert_redirect_refused(self, code, location):
        calls = []
        with self._fresh_opener_no_proxy():
            with self._stub_https(code, location, calls):
                status, _, _, _ = probe.do_request(
                    "https://api.railradar.in/v1/probe", "rg_unit_test_key"
                )
        self.assertEqual(status, code)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0].startswith("https://api.railradar.in/"))
        self.assertNotIn("evil.example.com", " ".join(calls))

    def test_refuse_handler_returns_none(self):
        handler = probe._RefuseRedirect()
        req = probe.urllib.request.Request("https://api.railradar.in/v1/probe")
        for code in (301, 302, 303, 307):
            self.assertIsNone(
                handler.redirect_request(req, None, code, "m", {}, "https://x/")
            )

    def test_301_cross_host_refused(self):
        self._assert_redirect_refused(301, "https://evil.example.com/collect")

    def test_302_cross_host_refused(self):
        self._assert_redirect_refused(302, "https://evil.example.com/collect")

    def test_same_host_redirect_refused(self):
        self._assert_redirect_refused(302, "https://api.railradar.in/v1/other")

    def test_redirect_counts_one_attempt_without_retry(self):
        import tempfile

        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            ledger = os.path.join(tmp, "quota-ledger.csv")
            with self._fresh_opener_no_proxy():
                with self._stub_https(302, "https://evil.example.com/x", calls):
                    with patch.object(probe, "ledger_path", return_value=ledger):
                        with patch.dict(
                            os.environ, {"RAILRADAR_API_KEY": "rg_unit_test_key"}
                        ):
                            rc = probe.run_live_probe(
                                "GET", "/v1/probe", None, "redirect-test"
                            )
                            self.assertEqual(rc, 1)
                            self.assertEqual(len(calls), 1)
                            rows = probe.load_ledger_rows(ledger)
                            self.assertEqual(len(rows), 1)
                            self.assertEqual(rows[0]["http_status"], "302")
                            self.assertEqual(rows[0]["succeeded"], "false")


if __name__ == "__main__":
    unittest.main()
