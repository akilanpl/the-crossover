"""Phase 1 probe-runner tests (mocked network only; never spends live quota)."""
import csv
import json
import os
import sys
import tempfile
import unittest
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
        rows = [{"attempt": "1"}, {"attempt": "2"}, {"attempt": "bogus"}]
        self.assertEqual(probe.next_attempt_number(rows), 3)
        self.assertEqual(probe.next_attempt_number([]), 1)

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


if __name__ == "__main__":
    unittest.main()
