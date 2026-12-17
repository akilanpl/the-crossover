"""Railway engine integration over the evidence corridor (offline).

Historical Phase 1 values (MAS/KPD/SBC, 12243/12639, 52-minute buffer on
2026-12-17) are reused here as fixed verification constants, not as live
timetable assertions.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import lifecycle as L
from crossover import observations as O
from crossover import registry as R
from crossover import timetable as T
from crossover.enums import LifecycleStatus, ObservationQuality, TrainState


def arrival_12243():
    return T.local_to_utc(support.DAY, "08:43", support.TZ, 1)


def departure_12639():
    return T.local_to_utc(support.DAY, "09:35", support.TZ, 1)


class CorridorConnectionTests(unittest.TestCase):
    def test_evidence_buffer_is_52_minutes(self):
        result = T.validate_connection(arrival_12243(), departure_12639())
        self.assertTrue(result.valid)
        self.assertEqual(result.slack_seconds, 52 * 60)

    def test_registration_activates_on_evidence(self):
        journey = D.Journey(journey_id="demo", train1_run_key="r12243",
                            train2_run_key="r12639", transfer_station_code="KPD",
                            train1_scheduled_arrival=arrival_12243(),
                            train2_scheduled_departure=departure_12639())
        validity = T.validate_connection(journey.train1_scheduled_arrival,
                                         journey.train2_scheduled_departure,
                                         journey.boarding_cutoff_seconds)
        out = L.activate_journey(journey, order_ok=validity.valid,
                                 buffer_ok=validity.valid, expected_version=0)
        self.assertTrue(out.changed)
        self.assertEqual(journey.lifecycle_status, LifecycleStatus.ACTIVE)

    def test_impossible_connection_rejected(self):
        journey = D.Journey(journey_id="demo", train1_run_key="r1",
                            train2_run_key="r2", transfer_station_code="KPD",
                            train1_scheduled_arrival=departure_12639(),
                            train2_scheduled_departure=arrival_12243())
        validity = T.validate_connection(journey.train1_scheduled_arrival,
                                         journey.train2_scheduled_departure)
        out = L.activate_journey(journey, order_ok=validity.valid,
                                 buffer_ok=validity.valid, expected_version=0)
        self.assertEqual(journey.lifecycle_status, LifecycleStatus.INVALID)

    def test_shared_run_fans_out_to_both_journeys(self):
        clock = D.FixedClock(support.utc(5, 30))
        registry = R.TrainRunRegistry(clock=clock)
        run_id = D.TrainRunId("RAILRADAR", "SYN", "12243", support.DAY)
        registry.get_or_create(run_id)
        registry.attach_journey(run_id.key, "demo-1")
        registry.attach_journey(run_id.key, "demo-2")
        raw = dict(support.raw_obs(), train_run_id=run_id.key,
                   observation_id="obs-live",
                   source_observed_at="2026-12-17T05:28:00+00:00")
        accepted = O.normalize_observation(raw, fetched_at=support.utc(5, 30),
                                           clock=clock)
        self.assertEqual(accepted.quality, ObservationQuality.ACCEPTED)
        run = registry.get_or_create(run_id)
        applied = O.apply_observation(run, accepted.observation, clock=clock)
        self.assertTrue(applied.applied)
        state = L.apply_train_status(TrainState.UNKNOWN,
                                     accepted.observation.status_normalized,
                                     accepted.observation.delay_minutes)
        self.assertTrue(state.changed)
        evaluated = registry.notify_observation(run_id.key, "obs-live",
                                                lambda j, o: None)
        self.assertEqual(evaluated, ("demo-1", "demo-2"))

    def test_unknown_status_never_becomes_running(self):
        raw = support.raw_obs(status_raw="mystery-mode")
        accepted = O.normalize_observation(raw, fetched_at=support.utc(5, 25),
                                           clock=D.FixedClock(support.utc(5, 25)))
        state = L.apply_train_status(TrainState.UNKNOWN,
                                     accepted.observation.status_normalized)
        self.assertFalse(state.changed)


if __name__ == "__main__":
    unittest.main()
