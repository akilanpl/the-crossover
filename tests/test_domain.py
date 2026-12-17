"""Phase 2 domain entity tests (offline, synthetic)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover.enums import LifecycleStatus, Provenance, RiskTier, TrainState


class IdentityTests(unittest.TestCase):
    def test_run_key_format(self):
        run = support.run_id("01234")
        self.assertEqual(run.key, "RAILRADAR|SYN|01234|2026-12-17")

    def test_train_number_keeps_leading_zero(self):
        self.assertEqual(support.run_id("01234").train_number, "01234")

    def test_distinct_service_dates_are_distinct_runs(self):
        a = support.run_id("90001", support.DAY)
        b = support.run_id("90001", dt.date(2026, 12, 18))
        self.assertNotEqual(a.key, b.key)

    def test_blank_namespace_rejected(self):
        with self.assertRaises(ValueError):
            support.run_id("90001", support.DAY, provider="")

    def test_non_string_train_number_rejected(self):
        with self.assertRaises(ValueError):
            D.TrainRunId("R", "O", 90001, support.DAY)


class InstantTests(unittest.TestCase):
    def test_naive_datetime_rejected(self):
        with self.assertRaises(ValueError):
            D.ensure_utc(dt.datetime(2026, 12, 17, 5, 0), "f")

    def test_unavailable_delay_is_none(self):
        run = D.TrainRun(run_id=support.run_id())
        self.assertIsNone(run.latest_delay_minutes)

    def test_journey_defaults(self):
        journey = D.Journey(journey_id="j1", train1_run_key="a", train2_run_key="b",
                            transfer_station_code="KPD")
        self.assertEqual(journey.lifecycle_status, LifecycleStatus.PENDING_VALIDATION)
        self.assertEqual(journey.risk_tier, RiskTier.FINE)
        self.assertEqual(journey.boarding_cutoff_seconds, 180)
        self.assertIsNone(journey.last_confirmed_risk_tier)

    def test_journey_timestamps_normalized_to_utc(self):
        kolkata = dt.timezone(dt.timedelta(hours=5, minutes=30))
        local_arrival = dt.datetime(2026, 12, 17, 8, 43, tzinfo=kolkata)
        journey = D.Journey(journey_id="j1", train1_run_key="a", train2_run_key="b",
                            transfer_station_code="KPD",
                            train1_scheduled_arrival=local_arrival,
                            last_evaluated_at=dt.datetime(2026, 12, 17, 5, 30,
                                                          tzinfo=dt.timezone.utc))
        self.assertEqual(journey.train1_scheduled_arrival,
                         dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc))
        for field in ("train1_scheduled_arrival", "last_evaluated_at",
                      "created_at", "updated_at"):
            value = getattr(journey, field)
            self.assertIsNotNone(value.tzinfo)
            self.assertEqual(value.utcoffset(), dt.timedelta(0))

    def test_snapshot_requires_ordered_entries(self):
        entries = (
            D.StationScheduleEntry(station_code="B", sequence=2),
            D.StationScheduleEntry(station_code="A", sequence=1),
        )
        with self.assertRaises(ValueError):
            D.ScheduleSnapshot("s", "SYN", support.utc(0), support.DAY, "Asia/Kolkata",
                               "90001", "SYN", entries, Provenance.SIMULATED)

    def test_fixed_clock(self):
        clock = D.FixedClock(support.utc(5))
        self.assertEqual(clock.now(), support.utc(5))
        clock.advance(dt.timedelta(minutes=10))
        self.assertEqual(clock.now(), support.utc(5, 10))


if __name__ == "__main__":
    unittest.main()
