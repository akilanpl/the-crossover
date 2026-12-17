"""Chronological backtest tests (offline, synthetic cohorts)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import backtest as B


def cohort(train="12243", start_day=1, n=20, base=10):
    records = []
    for i in range(n):
        records.append(B.BacktestRecord(
            train_number=train, service_date=dt.date(2026, 11, start_day + i),
            stop_sequence=2, event="ARRIVAL",
            delay_minutes=base + (i % 5)))
    return records


class SplitTests(unittest.TestCase):
    def test_expanding_splits_chronological(self):
        dates = [dt.date(2026, 11, d) for d in range(1, 11)]
        splits = B.expanding_splits(dates, 6, 2)
        self.assertEqual(len(splits), 2)
        for train, test in splits:
            self.assertLess(max(train), min(test))
        self.assertEqual(len(splits[0][0]), 6)
        self.assertEqual(len(splits[1][0]), 8)

    def test_too_small_no_split(self):
        with self.assertRaises(B.BacktestError):
            B.run_backtest(cohort(n=3), train_number="12243",
                           event="ARRIVAL", station_code="KPD",
                           stop_sequence=2, min_train_runs=10)
        with self.assertRaises(B.BacktestError):
            B.run_backtest([], train_number="12243", event="ARRIVAL",
                           station_code="KPD", stop_sequence=2)

    def test_duplicate_visits_folded_no_leak(self):
        records = cohort(n=12)
        extra = [B.BacktestRecord(train_number="12243",
                                  service_date=dt.date(2026, 11, d),
                                  stop_sequence=9, event="ARRIVAL",
                                  delay_minutes=99) for d in (3, 5, 7)]
        result = B.run_backtest(records + extra, train_number="12243",
                                event="ARRIVAL", station_code="KPD",
                                stop_sequence=2, min_train_runs=6,
                                test_window=2)
        self.assertEqual(result["n_duplicate_visits_folded"], 3)
        # Earliest visit (seq 2) wins, not the seq-9 outlier.
        for split in result["splits"]:
            self.assertLessEqual(split["method_metrics"]["L1_HISTORICAL_EMPIRICAL_V1"]["mae_median"],
                                 5.0)


class LeakageTests(unittest.TestCase):
    def test_no_run_on_both_sides(self):
        result = B.run_backtest(cohort(n=16), train_number="12243",
                                event="ARRIVAL", station_code="KPD",
                                stop_sequence=2, min_train_runs=8,
                                test_window=2)
        seen_train = set()
        for split in result["splits"]:
            train = set(split["train_dates"])
            test = set(split["test_dates"])
            self.assertTrue(train.isdisjoint(test))
            seen_train.update(train)
        self.assertEqual(result["leakage_audit"]["train_lt_test"], True)

    def test_other_train_never_leaks_in(self):
        mixed = cohort(train="12243", n=12) + cohort(train="12639", n=12)
        result = B.run_backtest(mixed, train_number="12243",
                                event="ARRIVAL", station_code="KPD",
                                stop_sequence=2, min_train_runs=6,
                                test_window=2)
        self.assertEqual(result["n_targets"], 12)


class ScopeTests(unittest.TestCase):
    def test_earliest_visit_sequence_survives(self):
        records = cohort(n=10) + [B.BacktestRecord(
            train_number="12243", service_date=dt.date(2026, 11, 5),
            stop_sequence=9, event="ARRIVAL", delay_minutes=99)]
        targets, folded = B.fold_targets(records, "ARRIVAL")
        by_date = {t.service_date: t for t in targets}
        self.assertEqual(by_date[dt.date(2026, 11, 5)].stop_sequence, 2)
        self.assertEqual(folded, 1)

    def test_mismatched_scope_excluded_not_relabelled(self):
        records = cohort(n=10)
        records += [B.BacktestRecord(
            train_number="12243", service_date=dt.date(2026, 11, 20 + i),
            stop_sequence=1, event="ARRIVAL", delay_minutes=50)
            for i in range(4)]
        result = B.run_backtest(records, train_number="12243",
                                event="ARRIVAL", station_code="KPD",
                                stop_sequence=2, min_train_runs=6,
                                test_window=2)
        self.assertEqual(result["n_scope_mismatched_excluded"], 4)
        self.assertEqual(result["n_targets"], 10)
        # The seq-1 delays (50) never enter the seq-2 profile metrics.
        for split in result["splits"]:
            self.assertLess(
                split["method_metrics"]["L1_HISTORICAL_EMPIRICAL_V1"]["mae_median"],
                20.0)

    def test_all_mismatched_raises(self):
        records = [B.BacktestRecord(
            train_number="12243", service_date=dt.date(2026, 11, d),
            stop_sequence=7, event="ARRIVAL", delay_minutes=10)
            for d in range(1, 12)]
        with self.assertRaises(B.BacktestError):
            B.run_backtest(records, train_number="12243",
                           event="ARRIVAL", station_code="KPD",
                           stop_sequence=2)

    def test_non_integer_sequence_rejected(self):
        with self.assertRaises(ValueError):
            B.BacktestRecord(train_number="12243",
                             service_date=dt.date(2026, 11, 1),
                             stop_sequence=True, event="ARRIVAL",
                             delay_minutes=10)


class MetricTests(unittest.TestCase):
    def test_pinball_and_coverage(self):
        metrics = B.quantile_metrics([10, 20, 30], [8, 18, 28],
                                     [10, 20, 30], [12, 22, 32])
        self.assertEqual(metrics["n"], 3)
        self.assertEqual(metrics["mae_median"], 0.0)
        self.assertEqual(metrics["interval_coverage_q10_q90"], 1.0)
        self.assertEqual(metrics["interval_width_mean"], 4.0)
        self.assertAlmostEqual(metrics["pinball_q50"], 0.0)
        empty = B.quantile_metrics([], [], [], [])
        self.assertEqual(empty, {"n": 0})

    def test_l1_reported_with_lineage(self):
        result = B.run_backtest(cohort(n=16), train_number="12243",
                                event="ARRIVAL", station_code="KPD",
                                stop_sequence=2, min_train_runs=8,
                                test_window=2)
        first = result["splits"][0]
        self.assertEqual(first["n_train_runs"], 8)
        self.assertIn("L1_HISTORICAL_EMPIRICAL_V1", first["method_metrics"])
        self.assertIn("L2_FRESHNESS_ESTIMATOR_V1", first["method_metrics"])
        self.assertIn("PERSISTENCE_PROXY_FOR_L0", first["beaten_by"])
        self.assertIn("L1_HISTORICAL_EMPIRICAL_V1", first["beaten_by"])
        self.assertFalse(result["l3_gate"]["enabled"])
        self.assertEqual(result["backtest_version"], "CHRONOLOGICAL_BACKTEST_V1")

    def test_small_sample_honesty(self):
        # Flat cohort: persistence should match or beat a thin profile.
        flat = [B.BacktestRecord(train_number="12243",
                                 service_date=dt.date(2026, 11, d),
                                 stop_sequence=2, event="ARRIVAL",
                                 delay_minutes=10) for d in range(1, 16)]
        result = B.run_backtest(flat, train_number="12243",
                                event="ARRIVAL", station_code="KPD",
                                stop_sequence=2, min_train_runs=8,
                                test_window=2)
        first = result["splits"][0]
        self.assertEqual(first["method_metrics"]["PERSISTENCE_PROXY_FOR_L0"]["mae_median"], 0.0)


if __name__ == "__main__":
    unittest.main()
