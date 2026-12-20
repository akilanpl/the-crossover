"""Alert backtest: labels, naive rule and CLI behaviour (item 4)."""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import alert_backtest as AB

T = dt.datetime(2026, 11, 1, 3, 13, tzinfo=dt.timezone.utc)


def day(date, d1_delay, d2_delay=0.0):
    return AB.HistoryDay(
        service_date=date, d1_sched_arrival=T,
        d1_actual_arrival=T + dt.timedelta(minutes=d1_delay),
        d1_delay_minutes=d1_delay,
        d2_sched_departure=T + dt.timedelta(minutes=52),
        d2_actual_departure=T + dt.timedelta(minutes=52),
        d2_delay_minutes=d2_delay)


class CounterfactualLabels(unittest.TestCase):
    def test_buffered_label_matches_gap_arithmetic(self):
        # miss iff (d1 delay - d2 delay) > buffer - transfer - cutoff/60.
        days = [day(dt.date(2026, 11, 1), 60.0),
                day(dt.date(2026, 11, 2), 5.0, d2_delay=8.0),
                day(dt.date(2026, 11, 3), 15.0, d2_delay=4.0)]
        for buf in (15, 20, 25, 30, 40, 52):
            for d in days:
                gap = d.d1_delay_minutes - d.d2_delay_minutes
                expected = gap > (buf - 20.0 - 3.0)
                self.assertEqual(
                    AB.label_miss_at_buffer(
                        d, buffer_minutes=buf, transfer_minutes=20.0,
                        cutoff_seconds=180),
                    expected, (buf, gap))

    def test_degenerate_buffers_excluded(self):
        self.assertTrue(AB.is_degenerate_buffer(15, 20.0, 180))
        self.assertTrue(AB.is_degenerate_buffer(20, 20.0, 180))
        self.assertFalse(AB.is_degenerate_buffer(25, 20.0, 180))

    def test_misses_never_increase_with_buffer(self):
        days = [day(dt.date(2026, 11, d), delay)
                for d, delay in enumerate(
                    [60.0, 5.0, 15.0, 30.0, 0.0, 45.0], start=1)]
        counts = []
        for buf in (15, 20, 25, 30, 40, 52, 60):
            res = AB.sweep(days, buffers=(buf,), transfer_minutes=20.0,
                           cutoff_seconds=180, provenance="REPLAY",
                           pair="test")
            cell = res["by_buffer"][str(buf)]
            counts.append(cell["n_miss"])
            if buf < 23:
                self.assertTrue(cell["degenerate"])
                self.assertIsNone(cell["precision"])
                self.assertIsNone(cell["recall"])
            else:
                self.assertFalse(cell["degenerate"])
        self.assertEqual(counts, sorted(counts, reverse=True))


class AlertBacktest(unittest.TestCase):
    def test_labels_and_naive_rule_hand_computed(self):
        days = [day(dt.date(2026, 11, 1), 60.0),
                day(dt.date(2026, 11, 2), 5.0),
                day(dt.date(2026, 11, 3), 15.0)]
        # transfer 20 min, cutoff 180 s: ready=T+d+20 vs latest=T+49.
        self.assertEqual(
            [AB.label_miss(d, transfer_minutes=20.0, cutoff_seconds=180)
             for d in days], [True, False, False])
        # naive at buffer 30: alert iff delay > 10.
        self.assertEqual(
            [AB.naive_alert(d, buffer_minutes=30, transfer_minutes=20.0)
             for d in days], [True, False, True])

    def test_sweep_reports_naive_precision_recall(self):
        days = [day(dt.date(2026, 11, 1), 60.0),
                day(dt.date(2026, 11, 2), 5.0),
                day(dt.date(2026, 11, 3), 15.0)]
        result = AB.sweep(days, buffers=(30,), transfer_minutes=20.0,
                          cutoff_seconds=180)
        self.assertEqual(result["status"], "REPLAY-COUNTERFACTUAL")
        row = result["by_buffer"]["30"]
        self.assertEqual(row["n_days"], 3)
        # counterfactual labels at buffer 30 (gap > 7): days 1 and 3 miss;
        # naive (delay > 10) alerts on days 1 and 3: P = 1, R = 1.
        self.assertEqual(row["n_miss"], 2)
        self.assertEqual(row["naive"]["precision"], 1.0)
        self.assertEqual(row["naive"]["recall"], 1.0)
        self.assertIn("brier", row)
        table = AB.markdown_table(result)
        self.assertIn("| 30 | 3 | 2 |", table)

    def test_cli_missing_dataset_fails_clearly(self):
        code = AB.main(["--csv", "/nonexistent/x.csv",
                        "--out-dir", tempfile.mkdtemp()])
        self.assertEqual(code, 2)

    def test_evaluate_day_deterministic(self):
        first = AB.evaluate_day(day(dt.date(2026, 11, 1), 60.0),
                                buffer_minutes=30, transfer_minutes=20.0)
        second = AB.evaluate_day(day(dt.date(2026, 11, 1), 60.0),
                                 buffer_minutes=30, transfer_minutes=20.0)
        self.assertEqual(first, second)
        self.assertTrue(first["usable"])


if __name__ == "__main__":
    unittest.main()
