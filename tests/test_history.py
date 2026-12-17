"""Historical adapter and profile tests (offline, synthetic rows only)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import history as H
from crossover import profiles as P


def stop(train="12243", date=None, seq=2, delay=13,
         reported=True, actual=True, quality=1.0):
    return {
        "train_number": train, "station_code": "KPD", "seq": seq,
        "start_date": date or support.DAY,
        "scheduled_arrival": "2026-12-17T08:43:00+05:30",
        "actual_arrival": "2026-12-17T08:56:00+05:30" if actual else None,
        "arrival_delay_min": delay if actual else None,
        "arrival_reported": reported if actual else None,
        "scheduled_departure": "2026-12-17T08:45:00+05:30",
        "actual_departure": "2026-12-17T08:59:00+05:30" if actual else None,
        "departure_delay_min": (delay + 1) if actual else None,
        "departure_reported": reported if actual else None,
        "run_quality": quality,
    }


def scope(event="ARRIVAL"):
    return P.ProfileScope(
        train_number="12243", operator_namespace="SYN",
        provider_namespace="RAILRADAR", station_code="KPD", stop_sequence=2,
        event=event, date_from=support.DAY, date_to=support.DAY,
        dataset_revision="rev-test")


class CoerceTests(unittest.TestCase):
    def arrival(self, **kw):
        return H.split_event_rows(stop(**kw))[0]

    def test_reported_row_coerces(self):
        sample = H.coerce_row(self.arrival(), dataset_revision="rev-test")
        self.assertEqual((sample.delay_minutes, sample.reported), (13, True))
        self.assertEqual(sample.dataset_revision, "rev-test")

    def test_estimated_and_missing_excluded_never_zero(self):
        self.assertIsNone(H.coerce_row(self.arrival(reported=False)))
        missing = H.split_event_rows(stop(actual=False))[0]
        self.assertIsNone(H.coerce_row(missing))
        self.assertIsNotNone(missing["scheduled_arrival"])

    def test_invalid_rows_raise(self):
        with self.assertRaises(H.HistoryError):
            H.coerce_row({**self.arrival(), "train_number": ""})
        with self.assertRaises(H.HistoryError):
            H.coerce_row({**self.arrival(), "seq": "two"})
        with self.assertRaises(H.HistoryError):
            H.coerce_row({"event": "TELEPORT"})

    def test_split_event_rows_independent(self):
        parts = H.split_event_rows(stop())
        self.assertEqual([p["event"] for p in parts], ["ARRIVAL", "DEPARTURE"])
        self.assertEqual(parts[0]["delay_minutes"], 13)
        self.assertEqual(parts[1]["delay_minutes"], 14)


class SelectTests(unittest.TestCase):
    def rows(self):
        nodata = {**stop(date=dt.date(2026, 12, 15)),
                  "arrival_delay_min": None, "arrival_reported": True,
                  "actual_arrival": "2026-12-17T08:56:00+05:30"}
        return [
            stop(date=dt.date(2026, 12, d), delay=d) for d in (10, 11, 12)
        ] + [stop(date=dt.date(2026, 12, 13), reported=False),
             stop(date=dt.date(2026, 12, 14), actual=False),
             nodata,
             stop(train="12639", date=dt.date(2026, 12, 10)),
             {**stop(date=dt.date(2026, 12, 10)), "start_date": "bad-date"},
        ]

    def test_select_arrival_only_reported(self):
        samples, report = H.select_samples(
            H.ListRowSource(self.rows()), train_number="12243",
            station_code="KPD", event=H.ARRIVAL, dataset_revision="r")
        self.assertEqual([s.delay_minutes for s in samples], [10, 11, 12])
        self.assertEqual(report["kept"], 3)
        self.assertEqual(report["excluded_unreported"], 2)
        self.assertEqual(report["excluded_missing_delay"], 1)
        self.assertEqual(report["excluded_invalid_row"], 1)

    def test_select_departure_signal_separate(self):
        samples, _ = H.select_samples(
            H.ListRowSource(self.rows()), train_number="12243",
            station_code="KPD", event=H.DEPARTURE, dataset_revision="r")
        self.assertEqual([s.delay_minutes for s in samples], [11, 12, 13, 14])

    def test_date_range_filters(self):
        samples, _ = H.select_samples(
            H.ListRowSource(self.rows()), train_number="12243",
            station_code="KPD", event=H.ARRIVAL,
            date_from=dt.date(2026, 12, 11), date_to=dt.date(2026, 12, 12),
            dataset_revision="r")
        self.assertEqual([s.delay_minutes for s in samples], [11, 12])

    def test_repeated_visits_stay_distinct(self):
        rows = [stop(date=support.DAY, seq=2, delay=5),
                stop(date=support.DAY, seq=9, delay=7)]
        samples, _ = H.select_samples(
            H.ListRowSource(rows), train_number="12243",
            station_code="KPD", event=H.ARRIVAL, dataset_revision="r")
        self.assertEqual(len(samples), 2)

    def test_manifest_verification(self):
        good = {"dataset_id": H.DATASET_ID, "config": H.APPROVED_CONFIG,
                "revision_sha": "abc"}
        H.verify_dataset_revision(good, "abc")
        with self.assertRaises(H.HistoryError):
            H.verify_dataset_revision({**good, "config": H.EXCLUDED_CONFIG}, "abc")
        with self.assertRaises(H.HistoryError):
            H.verify_dataset_revision(good, "other")

    def test_parquet_source_refuses_excluded_config(self):
        import tempfile
        with self.assertRaises(H.HistoryError):
            H.ParquetRowSource("/nonexistent-root", dataset_revision="r")


class ProfileTests(unittest.TestCase):
    def samples(self, delays):
        return [H.DelaySample(train_number="12243", station_code="KPD",
                              stop_sequence=2, event="ARRIVAL",
                              service_date=support.DAY, delay_minutes=d,
                              reported=True, run_quality=1.0)
                for d in delays]

    def test_quantile_method_documented(self):
        self.assertEqual(P.quantile_linear([1, 2, 3, 4], 0.5), 2.5)
        self.assertEqual(P.quantile_linear([7], 0.1), 7.0)
        with self.assertRaises(P.ProfileError):
            P.quantile_linear([], 0.5)

    def test_profile_reproducible_identity(self):
        first = P.build_profile(scope(), self.samples([2, 14, 42]))
        second = P.build_profile(scope(), self.samples([2, 14, 42]))
        self.assertEqual(first.profile_id, second.profile_id)
        self.assertTrue(first.profile_id.startswith("hqp-"))
        self.assertEqual((first.min_minutes, first.max_minutes), (2, 42))

    def test_below_support_quantiles_absent(self):
        profile = P.build_profile(scope(), self.samples([5, 9]))
        self.assertFalse(profile.has_quantile_support())
        self.assertIsNone(profile.q10_minutes)
        self.assertEqual(profile.median_minutes, 7.0)

    def test_empty_profile_counts_only(self):
        profile = P.build_profile(scope(), [])
        self.assertEqual(profile.n_observed, 0)
        self.assertIsNone(profile.q50_minutes)

    def test_scope_violations_rejected(self):
        with self.assertRaises(P.ProfileError):
            P.build_profile(scope(), self.samples([5])[:0] + [
                H.DelaySample(train_number="12639", station_code="KPD",
                              stop_sequence=2, event="ARRIVAL",
                              service_date=support.DAY, delay_minutes=5,
                              reported=True, run_quality=1.0)])
        with self.assertRaises(P.ProfileError):
            P.build_profile(scope("DEPARTURE"), self.samples([5]))
        with self.assertRaises(P.ProfileError):
            P.build_profile(scope(), [H.DelaySample(
                train_number="12243", station_code="KPD", stop_sequence=2,
                event="ARRIVAL", service_date=support.DAY, delay_minutes=5,
                reported=False, run_quality=1.0)])

    def test_signed_delays_preserved(self):
        profile = P.build_profile(scope(), self.samples([-4, 0, 6, 8, 10]))
        self.assertEqual(profile.min_minutes, -4)
        self.assertEqual(profile.q10_minutes, P.quantile_linear([-4, 0, 6, 8, 10], 0.1))


if __name__ == "__main__":
    unittest.main()
