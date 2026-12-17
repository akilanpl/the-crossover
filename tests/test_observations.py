"""Observation ingestion tests: normalize, accept, apply (offline)."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import support
from crossover import domain as D
from crossover import observations as O
from crossover.enums import ObservationQuality, Provenance, TrainState


def accept(raw, **kw):
    fetched = kw.pop("fetched_at", support.utc(5, 25))
    clock = kw.pop("clock", D.FixedClock(support.utc(5, 25)))
    return O.normalize_observation(raw, fetched_at=fetched, clock=clock, **kw)


class NormalizeTests(unittest.TestCase):
    def test_valid_observation_accepted(self):
        result = accept(support.raw_obs())
        self.assertTrue(result.accepted)
        obs = result.observation
        self.assertEqual(obs.quality, ObservationQuality.ACCEPTED)
        self.assertEqual(obs.delay_minutes, 5)
        self.assertEqual(obs.status_normalized, TrainState.RUNNING)
        self.assertEqual(obs.status_raw, "running")
        self.assertFalse(obs.source_timestamp_fallback)
        self.assertTrue(obs.payload_hash)

    def test_missing_delay_stays_none(self):
        raw = support.raw_obs()
        del raw["delay_minutes"]
        result = accept(raw)
        self.assertTrue(result.accepted)
        self.assertIsNone(result.observation.delay_minutes)

    def test_non_finite_delays_rejected_not_zero(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            result = accept(support.raw_obs(delay_minutes=bad))
            self.assertTrue(result.accepted)
            self.assertIsNone(result.observation.delay_minutes)
            self.assertIn("delay_non_finite", result.reasons)

    def test_finite_delays_preserved(self):
        for value in (0, 0.0, -3, 7.5):
            result = accept(support.raw_obs(delay_minutes=value))
            self.assertTrue(result.accepted)
            self.assertEqual(result.observation.delay_minutes, float(value))
            self.assertNotIn("delay_non_finite", result.reasons)

    def test_missing_source_time_uses_fetch_fallback(self):
        raw = support.raw_obs()
        del raw["source_observed_at"]
        result = accept(raw)
        self.assertTrue(result.accepted)
        self.assertTrue(result.observation.source_timestamp_fallback)
        age, basis = O.source_age_seconds(result.observation, support.utc(5, 30))
        self.assertEqual(basis, "FETCHED_AT")
        self.assertEqual(age, 5 * 60)

    def test_missing_identity_rejected(self):
        raw = support.raw_obs(train_run_id="")
        result = accept(raw)
        self.assertFalse(result.accepted)
        self.assertEqual(result.quality, ObservationQuality.MISSING_FIELDS)

    def test_bad_provenance_rejected(self):
        result = accept(support.raw_obs(provenance="LIVEISH"))
        self.assertFalse(result.accepted)

    def test_unknown_status_preserved_not_running(self):
        result = accept(support.raw_obs(status_raw="teleporting"))
        self.assertTrue(result.accepted)
        self.assertEqual(result.observation.status_normalized, TrainState.UNKNOWN)
        self.assertEqual(result.observation.status_raw, "teleporting")

    def test_explicit_enum_status_honored(self):
        result = accept(support.raw_obs(status_normalized="DELAYED",
                                        status_raw="running"))
        self.assertEqual(result.observation.status_normalized, TrainState.DELAYED)

    def test_stale_observation_flagged(self):
        raw = support.raw_obs(source_observed_at="2026-12-17T04:00:00+00:00")
        result = accept(raw)
        self.assertTrue(result.accepted)
        self.assertEqual(result.quality, ObservationQuality.STALE)

    def test_invalid_timestamp_auditable(self):
        result = accept(support.raw_obs(source_observed_at="not-a-time"))
        self.assertTrue(result.accepted)
        self.assertEqual(result.quality, ObservationQuality.MISSING_FIELDS)
        self.assertIn("source_observed_at_unparseable", result.reasons)

    def test_platforms_kept_separate(self):
        result = accept(support.raw_obs(arrival_platform="1", departure_platform="2"))
        self.assertEqual(result.observation.arrival_platform, "1")
        self.assertEqual(result.observation.departure_platform, "2")

    def test_provenance_preserved(self):
        result = accept(support.raw_obs(provenance="SIMULATED"))
        self.assertEqual(result.observation.provenance, Provenance.SIMULATED)


class ApplyTests(unittest.TestCase):
    def _run(self):
        return D.TrainRun(run_id=support.run_id())

    def test_newer_applies(self):
        run = self._run()
        out = O.apply_observation(run, accept(support.raw_obs()).observation,
                                  clock=D.FixedClock(support.utc(5, 25)))
        self.assertTrue(out.applied)
        self.assertEqual(run.latest_delay_minutes, 5)
        self.assertEqual(run.current_station_code, "KPD")

    def test_older_never_overwrites(self):
        run = self._run()
        O.apply_observation(run, accept(support.raw_obs()).observation)
        old = support.raw_obs(observation_id="obs-old",
                              source_observed_at="2026-12-17T05:10:00+00:00",
                              delay_minutes=99)
        out = O.apply_observation(run, accept(old).observation)
        self.assertFalse(out.applied)
        self.assertEqual(out.outcome, "out_of_order")
        self.assertEqual(run.latest_delay_minutes, 5)

    def test_duplicate_is_noop(self):
        run = self._run()
        obs = accept(support.raw_obs()).observation
        O.apply_observation(run, obs)
        out = O.apply_observation(run, obs)
        self.assertFalse(out.applied)
        self.assertEqual(out.outcome, "duplicate")

    def test_missing_delay_preserves_previous(self):
        run = self._run()
        O.apply_observation(run, accept(support.raw_obs()).observation)
        newer = support.raw_obs(observation_id="obs-2",
                                source_observed_at="2026-12-17T05:22:00+00:00")
        del newer["delay_minutes"]
        out = O.apply_observation(run, accept(newer).observation)
        self.assertTrue(out.applied)
        self.assertEqual(run.latest_delay_minutes, 5)

    def test_implausible_jump_detected(self):
        obs = accept(support.raw_obs(delay_minutes=120)).observation
        self.assertTrue(O.check_implausible(obs, 5, max_jump_minutes=60))
        self.assertFalse(O.check_implausible(obs, None, max_jump_minutes=60))
        calm = accept(support.raw_obs(delay_minutes=8)).observation
        self.assertFalse(O.check_implausible(calm, 5, max_jump_minutes=60))

    def test_unknown_observation_cannot_overwrite_known_state(self):
        run = self._run()
        O.apply_observation(run, accept(support.raw_obs()).observation,
                            clock=D.FixedClock(support.utc(5, 25)))
        self.assertEqual(run.train_state, TrainState.DELAYED)
        unknown = accept(support.raw_obs(
            observation_id="obs-unknown", status_raw="mystery-mode",
            source_observed_at="2026-12-17T05:26:00+00:00")).observation
        self.assertEqual(unknown.status_normalized, TrainState.UNKNOWN)
        out = O.apply_observation(run, unknown,
                                  clock=D.FixedClock(support.utc(5, 26)))
        self.assertTrue(out.applied)
        self.assertEqual(run.train_state, TrainState.DELAYED)

    def test_terminal_state_sticky_through_apply(self):
        run = self._run()
        cancelled = accept(support.raw_obs(
            status_raw="cancelled",
            source_observed_at="2026-12-17T05:20:00+00:00")).observation
        O.apply_observation(run, cancelled,
                            clock=D.FixedClock(support.utc(5, 25)))
        self.assertEqual(run.train_state, TrainState.CANCELLED)
        later = accept(support.raw_obs(
            observation_id="obs-later", status_raw="running",
            source_observed_at="2026-12-17T05:26:00+00:00")).observation
        out = O.apply_observation(run, later,
                                  clock=D.FixedClock(support.utc(5, 26)))
        self.assertTrue(out.applied)
        self.assertEqual(run.train_state, TrainState.CANCELLED)
        unknown = accept(support.raw_obs(
            observation_id="obs-unknown", status_raw="mystery-mode",
            source_observed_at="2026-12-17T05:27:00+00:00")).observation
        O.apply_observation(run, unknown,
                            clock=D.FixedClock(support.utc(5, 27)))
        self.assertEqual(run.train_state, TrainState.CANCELLED)

    def test_delay_fold_matches_lifecycle(self):
        run = self._run()
        out = O.apply_observation(
            run, accept(support.raw_obs(delay_minutes=9)).observation,
            clock=D.FixedClock(support.utc(5, 25)))
        self.assertTrue(out.applied)
        self.assertEqual(run.train_state, TrainState.DELAYED)
        calm = accept(support.raw_obs(
            observation_id="obs-calm", status_raw="running", delay_minutes=0,
            source_observed_at="2026-12-17T05:26:00+00:00")).observation
        O.apply_observation(run, calm, clock=D.FixedClock(support.utc(5, 26)))
        self.assertEqual(run.train_state, TrainState.RUNNING)


if __name__ == "__main__":
    unittest.main()
