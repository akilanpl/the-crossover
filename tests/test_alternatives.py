"""Next-service alternative selection tests (timetable-only feasibility)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import alternatives as A
from crossover.identity import PolicyError

DAY = dt.date(2026, 12, 17)


def cand(number, dep_h, dep_m, dest="SBC", day_off=0, arr=None):
    return A.ServiceCandidate(
        train_number=number, train_run_id=f"R-{number}",
        departure_station_code="KPD", destination_station_code=dest,
        scheduled_departure_utc=dt.datetime(
            2026, 12, 17 + day_off, dep_h, dep_m, tzinfo=dt.timezone.utc),
        scheduled_arrival_utc=arr, route_snapshot_id="snap-1")


class SelectionTests(unittest.TestCase):
    def test_earliest_and_safer(self):
        ready = dt.datetime(2026, 12, 17, 4, 0, tzinfo=dt.timezone.utc)
        out = A.select_alternatives(
            [cand("06577", 4, 50), cand("12640", 4, 20), cand("12639", 5, 5)],
            transfer_station_code="KPD", destination_station_code="SBC",
            ready_at_utc=ready, boarding_cutoff_seconds=180)
        self.assertTrue(out.usable)
        self.assertEqual(out.primary.train_number, "12640")
        self.assertEqual(out.safer.train_number, "06577")
        self.assertEqual(out.primary.feasibility_basis, "TIMETABLE_ONLY")
        self.assertGreater(out.safer.scheduled_departure_utc,
                           out.primary.scheduled_departure_utc)

    def test_past_departure_excluded(self):
        ready = dt.datetime(2026, 12, 17, 4, 0, tzinfo=dt.timezone.utc)
        out = A.select_alternatives(
            [cand("06577", 3, 30)],
            transfer_station_code="KPD", destination_station_code="SBC",
            ready_at_utc=ready, boarding_cutoff_seconds=180)
        self.assertFalse(out.usable)
        self.assertIsNone(out.primary)
        self.assertIn("no_feasible_alternative", out.reasons)

    def test_cutoff_boundary_strict(self):
        ready = dt.datetime(2026, 12, 17, 4, 0, tzinfo=dt.timezone.utc)
        exact = ready + dt.timedelta(seconds=180)
        early = A.ServiceCandidate(
            train_number="X", train_run_id="RX",
            departure_station_code="KPD", destination_station_code="SBC",
            scheduled_departure_utc=exact, scheduled_arrival_utc=None)
        out = A.select_alternatives(
            [early], transfer_station_code="KPD",
            destination_station_code="SBC", ready_at_utc=ready,
            boarding_cutoff_seconds=180)
        self.assertFalse(out.usable)

    def test_wrong_station_or_destination_filtered(self):
        ready = dt.datetime(2026, 12, 17, 4, 0, tzinfo=dt.timezone.utc)
        other_station = A.ServiceCandidate(
            train_number="Y", train_run_id="RY",
            departure_station_code="AJJ", destination_station_code="SBC",
            scheduled_departure_utc=dt.datetime(
                2026, 12, 17, 6, 0, tzinfo=dt.timezone.utc),
            scheduled_arrival_utc=None)
        other_dest = cand("Z9", 6, 0, dest="MAS")
        out = A.select_alternatives(
            [other_station, other_dest],
            transfer_station_code="KPD", destination_station_code="SBC",
            ready_at_utc=ready, boarding_cutoff_seconds=180)
        self.assertFalse(out.usable)

    def test_midnight_rollover(self):
        ready = dt.datetime(2026, 12, 17, 18, 20, tzinfo=dt.timezone.utc)
        out = A.select_alternatives(
            [cand("N1", 0, 10, day_off=1)],
            transfer_station_code="KPD", destination_station_code="SBC",
            ready_at_utc=ready, boarding_cutoff_seconds=180)
        self.assertTrue(out.usable)
        self.assertEqual(out.primary.scheduled_departure_utc.day, 18)

    def test_missing_stations_rejected(self):
        ready = dt.datetime(2026, 12, 17, 4, 0, tzinfo=dt.timezone.utc)
        with self.assertRaises(PolicyError):
            A.select_alternatives(
                [], transfer_station_code="",
                destination_station_code="SBC", ready_at_utc=ready,
                boarding_cutoff_seconds=180)

    def test_duplicate_runs_deduplicated(self):
        ready = dt.datetime(2026, 12, 17, 4, 0, tzinfo=dt.timezone.utc)
        twin = cand("12640", 4, 20)
        out = A.select_alternatives(
            [cand("12640", 4, 50), twin, twin],
            transfer_station_code="KPD", destination_station_code="SBC",
            ready_at_utc=ready, boarding_cutoff_seconds=180)
        self.assertTrue(out.usable)
        self.assertEqual(out.primary.train_number, "12640")
        # One run departs once: the duplicate is not a safer service.
        self.assertIsNone(out.safer)
        self.assertIn("duplicate_candidates_ignored", out.reasons)

    def test_same_run_different_time_keeps_earliest(self):
        ready = dt.datetime(2026, 12, 17, 4, 0, tzinfo=dt.timezone.utc)
        out = A.select_alternatives(
            [cand("12640", 5, 5), cand("12640", 4, 20)],
            transfer_station_code="KPD", destination_station_code="SBC",
            ready_at_utc=ready, boarding_cutoff_seconds=180)
        self.assertEqual(out.primary.scheduled_departure_utc.hour, 4)


class ReadyTimeTests(unittest.TestCase):
    def test_conservative_ready_math(self):
        ready = A.conservative_ready_at(
            scheduled_arrival_1_utc=dt.datetime(
                2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc),
            d1_mean_minutes=10.0, d1_sigma_minutes=5.0,
            transfer_p90_seconds=600.0)
        self.assertEqual(
            ready, dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
            + dt.timedelta(minutes=20, seconds=600))

    def test_early_train_floors_at_zero(self):
        ready = A.conservative_ready_at(
            scheduled_arrival_1_utc=dt.datetime(
                2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc),
            d1_mean_minutes=-30.0, d1_sigma_minutes=2.0,
            transfer_p90_seconds=300.0)
        self.assertEqual(
            ready, dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
            + dt.timedelta(seconds=300))

    def test_invalid_ready_inputs_rejected(self):
        base = dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
        with self.assertRaises(PolicyError):
            A.conservative_ready_at(
                scheduled_arrival_1_utc=base, d1_mean_minutes=float("nan"),
                d1_sigma_minutes=1.0, transfer_p90_seconds=10.0)
        with self.assertRaises(PolicyError):
            A.conservative_ready_at(
                scheduled_arrival_1_utc=base, d1_mean_minutes=1.0,
                d1_sigma_minutes=1.0, transfer_p90_seconds=-5.0)

    def test_unknown_delay_never_defaults_to_zero(self):
        base = dt.datetime(2026, 12, 17, 3, 13, tzinfo=dt.timezone.utc)
        with self.assertRaises(PolicyError):
            A.conservative_ready_at(
                scheduled_arrival_1_utc=base, d1_mean_minutes=None,
                d1_sigma_minutes=2.0, transfer_p90_seconds=300.0)
        with self.assertRaises(PolicyError):
            A.conservative_ready_at(
                scheduled_arrival_1_utc=base, d1_mean_minutes=5.0,
                d1_sigma_minutes=None, transfer_p90_seconds=300.0)


if __name__ == "__main__":
    unittest.main()
