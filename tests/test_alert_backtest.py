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
        self.assertEqual(row["naive"]["precision"], 0.5)
        self.assertEqual(row["naive"]["recall"], 1.0)
        self.assertIn("brier", row)
        table = AB.markdown_table(result)
        self.assertIn("| 30 | 3 | 1 |", table)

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
