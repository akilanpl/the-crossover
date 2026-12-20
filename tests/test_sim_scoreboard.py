"""Tests for crossover/sim_scoreboard.py (SIMULATED stress-test scoring).

All fixtures are hand-built or read from the git-ignored synthetic
corridor; no real provider data is involved.
"""

import csv
import datetime as dt
import unittest

from crossover import sim_scoreboard as board

SIM_ROOT = "data/simulated/corridor_sim_v1"

TINY_STATS = {"n": 60, "mean": 5.0, "std": 8.0,
              "q10": -4.0, "q50": 4.0, "q90": 16.0}
TINY_T2 = {"n": 60, "mean": 6.0, "std": 7.0,
           "q10": -2.0, "q50": 5.0, "q90": 15.0}


def _stops():
    base = dt.datetime(2026, 1, 5, 6, 0, tzinfo=dt.timezone.utc)
    return [
        {"delay": 5.0, "remaining": 8,
         "sched_ts": base, "report_ts": base + dt.timedelta(minutes=2),
         "age": 2.0},
        {"delay": 25.0, "remaining": 5,
         "sched_ts": base + dt.timedelta(minutes=40),
         "report_ts": base + dt.timedelta(minutes=42), "age": 2.0},
    ]


def _label(base):
    return {"hub_sched_arrival": base}


class NaiveRuleTest(unittest.TestCase):
    def test_threshold_math(self):
        # buffer 30, transfer 8, cutoff 120s -> naive fires above 20.
        base = dt.datetime(2026, 1, 5, 6, 0, tzinfo=dt.timezone.utc)
        out = board.score_run(
            "FIXT", _stops(), _label(base + dt.timedelta(hours=7)),
            buffer_minutes=30, method="L1", transfer_minutes=8.0,
            cutoff_seconds=120, t1_stats=TINY_STATS, t2_stats=TINY_T2,
            buckets=None, prior=None, seed=99)
        self.assertIsNotNone(out["first_naive"])
        self.assertEqual(out["first_naive"]["stops_remaining"], 5)
        self.assertEqual(
            out["first_naive"]["report_ts"],
            (base + dt.timedelta(minutes=42)).isoformat())

    def test_no_naive_below_threshold(self):
        base = dt.datetime(2026, 1, 5, 6, 0, tzinfo=dt.timezone.utc)
        stops = [_stops()[0]]
        out = board.score_run(
            "FIXT", stops, _label(base + dt.timedelta(hours=7)),
            buffer_minutes=30, method="L1", transfer_minutes=8.0,
            cutoff_seconds=120, t1_stats=TINY_STATS, t2_stats=TINY_T2,
            buckets=None, prior=None, seed=99)
        self.assertIsNone(out["first_naive"])


class DeterminismAndGateTest(unittest.TestCase):
    def test_same_seed_same_p(self):
        base = dt.datetime(2026, 1, 5, 6, 0, tzinfo=dt.timezone.utc)
        kwargs = dict(
            buffer_minutes=30, method="L1", transfer_minutes=8.0,
            cutoff_seconds=120, t1_stats=TINY_STATS, t2_stats=TINY_T2,
            buckets=None, prior=None, seed=99)
        first = board.score_run(
            "FIXT", _stops(), _label(base + dt.timedelta(hours=7)),
            **kwargs)
        second = board.score_run(
            "FIXT", _stops(), _label(base + dt.timedelta(hours=7)),
            **kwargs)
        self.assertEqual(first["last_p"], second["last_p"])
        self.assertIsNotNone(first["last_p"])

    def test_sub_minimum_draws_unusable(self):
        # The frozen 1600-minimum-valid rule applies to stress-test
        # replay too: 100 draws can never yield a usable probability.
        base = dt.datetime(2026, 1, 5, 6, 0, tzinfo=dt.timezone.utc)
        out = board.score_run(
            "FIXT", _stops(), _label(base + dt.timedelta(hours=7)),
            buffer_minutes=30, method="L1", transfer_minutes=8.0,
            cutoff_seconds=120, t1_stats=TINY_STATS, t2_stats=TINY_T2,
            buckets=None, prior=None, seed=99,
            n_samples=100, min_valid=1600)
        self.assertIsNone(out["last_p"])
        self.assertEqual(out["usable_evals"], 0)


class L2bLineageTest(unittest.TestCase):
    def test_l2b_per_stop_probabilities_vary(self):
        # Regression: L2b estimates once carried no per-stop observation
        # id, so the policy dedup replayed the first stop's p forever.
        import datetime as dt
        from crossover import forecast as forecast_mod
        base = dt.datetime(2026, 1, 5, 6, 0, tzinfo=dt.timezone.utc)
        stops = [
            {"delay": -2.0, "remaining": 8,
             "sched_ts": base, "report_ts": base, "age": 1.0},
            {"delay": 45.0, "remaining": 1,
             "sched_ts": base + dt.timedelta(hours=6),
             "report_ts": base + dt.timedelta(hours=6), "age": 1.0},
        ]
        buckets = {bucket: {"n": 100, "q10": -5.0, "q50": 0.0,
                             "q90": 8.0, "std": 8.0}
                   for bucket in ((0, 2), (3, 5), (6, 10), (11, None))}
        out = board.score_run(
            "FIXT", stops, {"hub_sched_arrival":
                            base + dt.timedelta(hours=7)},
            buffer_minutes=30, method="L2b", transfer_minutes=8.0,
            cutoff_seconds=120, t1_stats=TINY_STATS, t2_stats=TINY_T2,
            buckets=buckets, prior=None, seed=99)
        seen = [s["p_miss"] for s in out["stops"]
                if s["p_miss"] is not None]
        self.assertEqual(len(seen), 2)
        self.assertNotEqual(seen[0], seen[1])
        self.assertGreater(seen[1], seen[0])


class SummarizeCellTest(unittest.TestCase):
    def test_hand_computed_metrics(self):
        rows = [
            {"alerted": True, "miss": True, "p": 0.8,
             "lead_model": 60.0, "lead_naive": 40.0},
            {"alerted": True, "miss": False, "p": 0.6,
             "lead_model": 30.0, "lead_naive": 20.0},
            {"alerted": False, "miss": True, "p": 0.2,
             "lead_model": None, "lead_naive": 10.0},
            {"alerted": False, "miss": False, "p": 0.1,
             "lead_model": None, "lead_naive": None},
            {"alerted": False, "miss": False, "p": None,
             "lead_model": None, "lead_naive": None},
        ]
        cell = board.summarize_cell(rows)
        self.assertEqual(cell["n"], 5)
        self.assertEqual(cell["misses"], 2)
        self.assertEqual((cell["tp"], cell["fp"], cell["fn"]), (1, 1, 1))
        self.assertAlmostEqual(cell["precision"], 0.5)
        self.assertAlmostEqual(cell["recall"], 0.5)
        self.assertAlmostEqual(cell["fa_per_journey"], 0.2)
        # Brier over the 4 usable rows: (0.04+0.36+0.64+0.01)/4.
        self.assertAlmostEqual(cell["brier"], 0.2625)
        self.assertAlmostEqual(cell["mean_lead_model"], 45.0)
        self.assertAlmostEqual(cell["mean_lead_naive"], 70.0 / 3.0)

    def test_empty_cell(self):
        cell = board.summarize_cell([])
        self.assertIsNone(cell["precision"])
        self.assertIsNone(cell["recall"])
        self.assertIsNone(cell["brier"])


class ScoreboardCliTest(unittest.TestCase):
    def test_scoreboard_rejects_real_pair(self):
        from crossover import alert_backtest
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()):
            code = alert_backtest.main(
                ["--pair", "real", "--scoreboard", "--out-dir", "/tmp"])
        self.assertEqual(code, 2)

    def test_scoreboard_writes_report(self):
        import json
        import os
        import tempfile
        from unittest import mock
        from crossover import alert_backtest
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch(
                    "crossover.sim_scoreboard.run_scoreboard",
                    return_value={"by_split": {"val": {}},
                                  "transfer_minutes": 8.0,
                                  "cutoff_seconds": 120}) as mocked:
                with redirect_stdout(io.StringIO()):
                    code = alert_backtest.main(
                        ["--pair", "sim", "--scoreboard",
                         "--out-dir", tmp])
                self.assertEqual(code, 0)
                self.assertTrue(os.path.exists(
                    os.path.join(tmp, "sim_alert_scoreboard.json")))
        mocked.assert_called_once()


class SimDependenceTest(unittest.TestCase):
    def test_sim_pairs_match_manifest_correlation(self):
        import statistics as st
        pairs = []
        with open(f"{SIM_ROOT}/journey_labels.csv", newline="") as handle:
            for row in csv.DictReader(handle):
                if (row["split"] == "train"
                        and row["t1_hub_arr_delay_min"] not in ("", None)
                        and row["t2_hub_dep_delay_min"] not in ("", None)):
                    pairs.append((float(row["t1_hub_arr_delay_min"]),
                                  float(row["t2_hub_dep_delay_min"])))
        n = len(pairs)
        self.assertGreater(n, 100)
        mx = sum(p[0] for p in pairs) / n
        my = sum(p[1] for p in pairs) / n
        cov = sum((p[0] - mx) * (p[1] - my) for p in pairs) / n
        corr = cov / (st.pstdev([p[0] for p in pairs])
                      * st.pstdev([p[1] for p in pairs]))
        # Manifest records 0.3790 across all splits; the train split
        # used for fitting must agree within tolerance.
        self.assertAlmostEqual(corr, 0.3790, delta=0.02)

    def test_sim_modes_differ_and_paired_deterministic(self):
        import datetime as dt
        from crossover import risk as risk_mod
        from crossover import transfer as transfer_mod
        from crossover.enums import DataConfidence, Provenance
        from crossover.forecast import DelayEstimate

        def est(role, event, mean, sigma, oid):
            return DelayEstimate(
                train_role=role, event=event, usable=True,
                mean_minutes=mean, sigma_minutes=sigma,
                mean_provenance=Provenance.SIMULATED,
                confidence=DataConfidence.DEGRADED, observation_id=oid)

        pairs = tuple([(10.0, 0.0)] * 25 + [(50.0, 30.0)] * 24)
        paired = risk_mod.PairedDelaySamples(
            train1_number="SIM-T1", train2_number="SIM-T2",
            station_code="HUB", date_from=dt.date(2025, 8, 1),
            date_to=dt.date(2025, 9, 30), pairs=pairs,
            provenance="SIMULATED",
            source_description="test-only synthetic pairs")
        dist = transfer_mod.build_transfer_distribution(
            transfer_mod.TransferInputs(
                station_code="HUB", familiarity="REGULAR",
                extra_time_required=False))
        hub = dt.datetime(2025, 9, 1, 13, 35, tzinfo=dt.timezone.utc)
        dep = hub + dt.timedelta(minutes=30)
        kwargs = dict(train1=est("TRAIN1", "ARRIVAL", 8.8, 13.7, "s1"),
                      train2=est("TRAIN2", "DEPARTURE", 4.8, 7.2, "s2"),
                      transfer=dist, scheduled_arrival_1_utc=hub,
                      scheduled_departure_2_utc=dep, seed=20261217)
        first = risk_mod.evaluate_connection(
            risk_mod.RiskInputs(**kwargs, dependence="PAIRED_EMPIRICAL",
                                paired=paired))
        repeat = risk_mod.evaluate_connection(
            risk_mod.RiskInputs(**kwargs, dependence="PAIRED_EMPIRICAL",
                                paired=paired))
        solo = risk_mod.evaluate_connection(
            risk_mod.RiskInputs(**kwargs))
        self.assertTrue(first.usable and solo.usable)
        self.assertEqual(first.p_miss, repeat.p_miss)
        self.assertNotEqual(first.p_miss, solo.p_miss)


class ReplayDayExportTest(unittest.TestCase):
    def test_earliest_miss_day_selected(self):
        doc = board.export_replay_day(SIM_ROOT)
        self.assertEqual(doc["run_id"], "SIM-2025-11-24")
        self.assertEqual(doc["service_date"], "2025-11-24")
        self.assertEqual(doc["buffer_minutes"], 30.0)
        self.assertEqual(doc["method"], "L2")
        self.assertIn("SIMULATED", doc["status"])

    def test_missing_stays_blank(self):
        doc = board.export_replay_day(SIM_ROOT)
        blank = [s for s in doc["stops"]
                 if s["t1_delay_observed"] is None]
        self.assertTrue(blank)
        for row in blank:
            self.assertIsNone(row["p_miss"])
            self.assertIsNone(row["tier"])
            self.assertIsNone(row["naive_fired"])

    def test_stop_rows_carry_range_tier_and_age(self):
        doc = board.export_replay_day(SIM_ROOT)
        evaluated = [s for s in doc["stops"]
                     if s["t1_delay_observed"] is not None]
        self.assertTrue(evaluated)
        for row in evaluated:
            for key in ("p_miss", "mc_standard_error", "tier",
                        "age_minutes", "provenance", "naive_fired",
                        "t2_delay_latest_observed"):
                self.assertIn(key, row)
            self.assertEqual(row["provenance"], "SIMULATED")
            self.assertIsNotNone(row["tier"])


class QuietDayExportTest(unittest.TestCase):
    def test_quiet_day_conditions(self):
        doc = board.export_quiet_day(SIM_ROOT)
        self.assertIn("SIMULATED", doc["status"])
        self.assertIn("selection_rule", doc)
        # Naive fires but the model never reaches Watch.
        self.assertIsNotNone(doc["first_naive"])
        self.assertNotIn(doc["model_max_tier"], ("WATCH", "ACT_NOW"))
        for row in doc["stops"]:
            self.assertNotIn(row["tier"], ("WATCH", "ACT_NOW", None)
                             if row["t1_delay_observed"] is None
                             else ("WATCH", "ACT_NOW"))
        # No miss: cross-check against the journey labels.
        import csv
        with open(f"{SIM_ROOT}/journey_labels.csv", newline="") as handle:
            labels = {r["run_id"]: r for r in csv.DictReader(handle)}
        self.assertNotEqual(
            labels[doc["run_id"]]["miss_delay_based"], "1")


class FactMapCoverageTest(unittest.TestCase):
    def test_every_manifest_fact_type_mapped(self):
        seen = set()
        with open(f"{SIM_ROOT}/journey_labels.csv", newline="") as handle:
            for row in csv.DictReader(handle):
                if row["hard_fact_type"]:
                    seen.add(row["hard_fact_type"])
        self.assertTrue(seen)
        for fact_type in seen:
            self.assertIn(fact_type, board.FACT_MAP)


if __name__ == "__main__":
    unittest.main()
