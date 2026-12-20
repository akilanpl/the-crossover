"""Sim loader, pair config, guards (item B). Provenance: SIMULATED synthetic stress test."""
import csv
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from crossover import alert_backtest as AB
from crossover import calibration as CAL
from crossover import sim_loader
from crossover.config import get_pair

SIM_ROOT = os.path.join(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))),
    "data", "simulated", "corridor_sim_v1")


class SimLoader(unittest.TestCase):
    def test_round_trip_matches_manifest(self):
        corridor = sim_loader.load_sim_corridor(SIM_ROOT)
        expected = corridor.manifest["generator_sanity"]["runs_per_split"]
        actual = {}
        for label in corridor.labels:
            actual[label.split] = actual.get(label.split, 0) + 1
        self.assertEqual(actual, {k: int(v) for k, v in expected.items()})
        self.assertGreater(len(corridor.observations), 0)
        self.assertEqual(corridor.manifest["provenance"], "SIMULATED")
        hub_arr = [o for o in corridor.observations
                   if o.stop_code == "HUB" and o.role == "T1"
                   and o.event == "ARR" and o.observed]
        self.assertGreater(len(hub_arr), 100)

    def test_missing_observations_never_become_zero(self):
        corridor = sim_loader.load_sim_corridor(SIM_ROOT)
        blanks = [o for o in corridor.observations
                  if not o.observed or o.delay_min is None]
        self.assertGreater(len(blanks), 0)
        samples = sim_loader.to_delay_samples(
            [o for o in corridor.observations if o.stop_code == "HUB"])
        self.assertTrue(all(s.reported for s in samples))

    def test_guard_refuses_simulated_profiles(self):
        from crossover import profiles as _profiles
        corridor = sim_loader.load_sim_corridor(SIM_ROOT)
        hub = [o for o in corridor.observations
               if o.train_no == "SIM-T1" and o.stop_code == "HUB"
               and o.event == "ARR"]
        seq = max({o.stop_seq for o in hub},
                  key=lambda s: sum(1 for o in hub if o.stop_seq == s))
        samples = sim_loader.to_delay_samples(
            [o for o in hub if o.stop_seq == seq][:10])
        scope = _profiles.ProfileScope(
            train_number="SIM-T1", operator_namespace="SIM",
            provider_namespace="SIM", station_code="HUB",
            stop_sequence=samples[0].stop_sequence, event="ARRIVAL",
            date_from=dt.date(2024, 6, 1), date_to=dt.date(2026, 2, 28),
            dataset_revision="corridor_sim_v1")
        with self.assertRaises(_profiles.ProfileError):
            _profiles.build_profile(scope, samples)

    def test_generator_truth_unreadable(self):
        with self.assertRaises(ValueError):
            sim_loader._read_csv(SIM_ROOT, "generator_truth.csv")

    def test_calibration_refuses_simulated_labels(self):
        probs = [0.1, 0.9] * 20
        labels = [0, 1] * 20
        with self.assertRaises(ValueError):
            CAL.fit_platt(probs, labels, [{"run": "syn"}],
                          provenance="SIMULATED")
        with self.assertRaises(ValueError):
            CAL.fit_platt(probs, labels, [{"run": "syn"}],
                          provenance="REPLAY")


class PairConfig(unittest.TestCase):
    def test_pairs_registry(self):
        real = get_pair("real")
        sim = get_pair("sim")
        self.assertEqual(
            (real["train1_number"], real["transfer_station_code"]),
            ("12243", "KPD"))
        self.assertEqual(
            (sim["train1_number"], sim["transfer_station_code"]),
            ("SIM-T1", "HUB"))
        with self.assertRaises(ValueError):
            get_pair("nope")

    def test_second_synthetic_pair_end_to_end(self):
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, "pair2.csv")
        with open(path, "w", newline="",
                  encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=[
                "train_number", "start_date", "status", "station_code",
                "scheduled_arrival", "actual_arrival", "arrival_delay_min",
                "arrival_reported", "scheduled_departure",
                "actual_departure", "departure_delay_min",
                "departure_reported"])
            writer.writeheader()
            base = "2026-11-0"
            for day, d1 in (("1", 30.0), ("2", 5.0)):
                writer.writerow({
                    "train_number": "99991", "start_date": base + day,
                    "status": "completed", "station_code": "XYZ",
                    "scheduled_arrival": f"{base}{day}T03:00:00+05:30",
                    "actual_arrival":
                        f"{base}{day}T03:{30 if d1 == 30.0 else 5:02d}:00+05:30",
                    "arrival_delay_min": d1, "arrival_reported": "True",
                    "scheduled_departure": "", "actual_departure": "",
                    "departure_delay_min": "",
                    "departure_reported": "False"})
                writer.writerow({
                    "train_number": "99992", "start_date": base + day,
                    "status": "completed", "station_code": "XYZ",
                    "scheduled_arrival": "", "actual_arrival": "",
                    "arrival_delay_min": "", "arrival_reported": "False",
                    "scheduled_departure": f"{base}{day}T03:40:00+05:30",
                    "actual_departure": f"{base}{day}T03:42:00+05:30",
                    "departure_delay_min": 2.0,
                    "departure_reported": "True"})
        days = AB.load_days(path, train1="99991", train2="99992",
                            station="XYZ")
        self.assertEqual(len(days), 2)
        result = AB.sweep(days, buffers=(30,), transfer_minutes=20.0,
                          cutoff_seconds=180)
        self.assertEqual(result["by_buffer"]["30"]["n_days"], 2)

    def test_cli_sim_pair_runs(self):
        tmp = tempfile.mkdtemp()
        real_buffers, AB.BUFFERS_MINUTES = AB.BUFFERS_MINUTES, (30,)
        try:
            code = AB.main(["--pair", "sim", "--out-dir", tmp])
        finally:
            AB.BUFFERS_MINUTES = real_buffers
        self.assertEqual(code, 0)
        with open(os.path.join(tmp, "alert-backtest.json"),
                  encoding="utf-8") as handle:
            result = json.load(handle)
        self.assertEqual(result["pair"], "sim")
        self.assertEqual(result["provenance"], "SIMULATED")
        self.assertGreater(result["n_days"], 100)


if __name__ == "__main__":
    unittest.main()
