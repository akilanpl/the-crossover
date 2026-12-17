"""Timetable engine tests: routes, slack, cutoffs, timezones (offline)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import timetable as T
from crossover.enums import Provenance


class TransferStopTests(unittest.TestCase):
    def test_halt_confirmed(self):
        ok, reason = T.validate_transfer_stop(support.corridor_snapshot(), "KPD")
        self.assertTrue(ok)
        self.assertEqual(reason, "ok")

    def test_missing_station_rejected(self):
        ok, reason = T.validate_transfer_stop(support.corridor_snapshot(), "XXX")
        self.assertFalse(ok)
        self.assertEqual(reason, "transfer_station_not_on_route")

    def test_pass_through_rejected(self):
        snapshot = support.corridor_snapshot()
        entries = tuple(
            D.StationScheduleEntry(station_code=e.station_code, sequence=e.sequence,
                                   is_halt=False) for e in snapshot.entries)
        flat = D.ScheduleSnapshot("s", "SYN", support.utc(0), support.DAY,
                                  "Asia/Kolkata", "90001", "SYN", entries,
                                  Provenance.SIMULATED)
        ok, reason = T.validate_transfer_stop(flat, "KPD")
        self.assertFalse(ok)
        self.assertEqual(reason, "transfer_station_not_a_halt")


class ConnectionTests(unittest.TestCase):
    def test_valid_connection_reports_slack(self):
        # Phase 1 evidence shape: 08:43 arrival, 09:35 departure = 52 min.
        arrival = T.local_to_utc(support.DAY, "08:43", support.TZ, 1)
        departure = T.local_to_utc(support.DAY, "09:35", support.TZ, 1)
        result = T.validate_connection(arrival, departure)
        self.assertTrue(result.valid)
        self.assertEqual(result.slack_seconds, 52 * 60)
        self.assertEqual(result.usable_buffer_seconds, 52 * 60 - 180)

    def test_reversed_order_invalid(self):
        arrival = T.local_to_utc(support.DAY, "09:35", support.TZ, 1)
        departure = T.local_to_utc(support.DAY, "08:43", support.TZ, 1)
        result = T.validate_connection(arrival, departure)
        self.assertFalse(result.valid)
        self.assertEqual(result.reason, "arrival_not_before_departure")

    def test_buffer_at_cutoff_boundary_invalid(self):
        arrival = support.utc(9, 0)
        departure = support.utc(9, 3)
        result = T.validate_connection(arrival, departure, boarding_cutoff_seconds=180)
        self.assertFalse(result.valid)
        self.assertEqual(result.reason, "insufficient_buffer_for_boarding")

    def test_buffer_just_above_cutoff_valid(self):
        arrival = support.utc(9, 0)
        departure = support.utc(9, 3, 1)
        result = T.validate_connection(arrival, departure, boarding_cutoff_seconds=180)
        self.assertTrue(result.valid)

    def test_stop_order(self):
        snapshot = support.corridor_snapshot()
        self.assertTrue(T.stop_order_ok(snapshot, "MAS", "KPD")[0])
        self.assertFalse(T.stop_order_ok(snapshot, "KPD", "MAS")[0])
        self.assertFalse(T.stop_order_ok(snapshot, "MAS", "XXX")[0])


class TimezoneTests(unittest.TestCase):
    def test_ist_conversion(self):
        # 07:15 IST = 01:45 UTC.
        self.assertEqual(T.local_to_utc(support.DAY, "07:15", support.TZ, 1),
                         support.utc(1, 45))

    def test_overnight_day_offset(self):
        first = T.local_to_utc(support.DAY, "22:10", support.TZ, 1)
        second = T.local_to_utc(support.DAY, "00:40", support.TZ, 2)
        self.assertGreater(second, first)
        self.assertEqual((second - first).total_seconds(), 2.5 * 3600)

    def test_overnight_span(self):
        entries = (
            D.StationScheduleEntry(station_code="A", sequence=1, departure_day_offset=1,
                                   scheduled_departure_utc=support.utc(16, 40)),
            D.StationScheduleEntry(station_code="B", sequence=2, arrival_day_offset=2,
                                   scheduled_arrival_utc=support.utc(19, 10)),
        )
        snapshot = D.ScheduleSnapshot("s", "SYN", support.utc(0), support.DAY,
                                      "Asia/Kolkata", "9", "SYN", entries,
                                      Provenance.SIMULATED)
        self.assertEqual(T.overnight_span_days(snapshot), 2)

    def test_invalid_day_offsets_rejected(self):
        for bad in (0, -1, 2.0, True, False, "2", None):
            with self.assertRaises(ValueError):
                T.local_to_utc(support.DAY, "07:15", support.TZ, bad)

    def test_malformed_times_rejected(self):
        for bad in ("7", "24:00", "12:60", "ab:cd", "07-15", "", None, 715):
            with self.assertRaises(ValueError):
                T.local_to_utc(support.DAY, bad, support.TZ, 1)

    def test_invalid_service_date_and_zone_rejected(self):
        with self.assertRaises(ValueError):
            T.local_to_utc(dt.datetime(2026, 12, 17, 5, 0), "07:15",
                           support.TZ, 1)
        with self.assertRaises(ValueError):
            T.local_to_utc(support.DAY, "07:15", "Mars/Olympus", 1)

    def test_valid_boundaries_preserved(self):
        # 00:00 IST on Dec 17 is 18:30 UTC on Dec 16.
        self.assertEqual(T.local_to_utc(support.DAY, "00:00", support.TZ, 1),
                         dt.datetime(2026, 12, 16, 18, 30,
                                     tzinfo=dt.timezone.utc))
        self.assertEqual(T.local_to_utc(support.DAY, "23:59", support.TZ, 1),
                         dt.datetime(2026, 12, 17, 18, 29,
                                     tzinfo=dt.timezone.utc))


if __name__ == "__main__":
    unittest.main()
