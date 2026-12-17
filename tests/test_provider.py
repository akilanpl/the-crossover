"""Provider boundary tests: mapping, gates, unknown handling (offline)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import observations as O
from crossover import provider as P
from crossover.enums import TrainState


class StationDelayTests(unittest.TestCase):
    def test_arrival_and_departure_are_distinct_signals(self):
        entry = {"delayArrival": 14, "delayDeparture": 16}
        self.assertEqual(P.station_delay(entry, event="arrival"), 14)
        self.assertEqual(P.station_delay(entry, event="departure"), 16)

    def test_missing_delay_never_zero(self):
        self.assertIsNone(P.station_delay({}, event="arrival"))
        self.assertIsNone(P.station_delay({"delayDeparture": 5}, event="arrival"))

    def test_live_like_route_entry(self):
        # Shape mirrors Phase 1 Probes 014-015 (values synthetic here).
        entry = {"stationCode": "KPD", "sequence": 42,
                 "scheduledArrival": "2026-12-17T08:43:00+05:30",
                 "actualArrival": "2026-12-17T08:56:42+05:30",
                 "delayArrival": 14, "delayDeparture": 16,
                 "platform": "1", "provenance": "observed"}
        self.assertEqual(P.station_delay(entry, event="arrival"), 14)
        raw = dict(support.raw_obs(), delay_minutes=None, status_raw="running")
        result = O.normalize_observation(raw, fetched_at=support.utc(5, 25),
                                         clock=D.FixedClock(support.utc(5, 25)))
        self.assertTrue(result.accepted)


class ExceptionCoverageTests(unittest.TestCase):
    def test_missing_key_is_unavailable(self):
        coverage = P.exception_coverage({"data": {"trainNumber": "90001"}})
        self.assertFalse(coverage.available)
        self.assertEqual(coverage.reason, "exceptions_key_absent")

    def test_present_list_is_available(self):
        coverage = P.exception_coverage({"data": {"exceptions": []}})
        self.assertTrue(coverage.available)

    def test_malformed_flagged(self):
        coverage = P.exception_coverage({"data": {"exceptions": {}}})
        self.assertFalse(coverage.available)


class HardFactGateTests(unittest.TestCase):
    def test_disabled_by_default(self):
        gate = P.ExceptionCapabilityGate()
        self.assertFalse(gate.enabled)
        with self.assertRaises(P.CapabilityDisabled):
            gate.interpret("TRAIN1", "CANCELLED")

    def test_valid_pairs_accepted_when_enabled(self):
        gate = P.ExceptionCapabilityGate(enabled=True)
        self.assertTrue(gate.validate_pair("TRAIN2", "DEPARTED_TRANSFER_STATION"))
        record = gate.interpret("TRAIN1", "CANCELLED")
        self.assertTrue(record["accepted"])

    def test_invalid_pairs_rejected_even_when_enabled(self):
        gate = P.ExceptionCapabilityGate(enabled=True)
        self.assertFalse(gate.validate_pair("TRAIN1", "DEPARTED_TRANSFER_STATION"))
        self.assertFalse(gate.validate_pair("TRAIN9", "CANCELLED"))
        with self.assertRaises(P.ProviderError):
            gate.interpret("TRAIN1", "DEPARTED_TRANSFER_STATION")


class StatusVocabularyTests(unittest.TestCase):
    def test_known_statuses_map(self):
        self.assertEqual(P.normalize_provider_status("running"), TrainState.RUNNING)
        self.assertEqual(P.normalize_provider_status("Running"), TrainState.RUNNING)

    def test_unverified_status_stays_unknown(self):
        self.assertEqual(P.normalize_provider_status("hyperlooping"), TrainState.UNKNOWN)
        self.assertEqual(P.normalize_provider_status(""), TrainState.UNKNOWN)

    def test_fake_provider_scripted(self):
        provider = P.FakeProvider()
        provider.script("get_live", {"trainNumber": "90001"})
        self.assertEqual(provider.get_live("90001", "2026-12-17")["trainNumber"], "90001")
        self.assertEqual(provider.calls, [("get_live", "90001", "2026-12-17")])
        with self.assertRaises(P.ProviderError):
            provider.get_schedule("90001")


if __name__ == "__main__":
    unittest.main()
