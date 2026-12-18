"""Policy engine tests: thresholds, confirmation, hysteresis, cooldown."""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import phase5_support as S
from crossover import policy as P
from crossover.enums import CautionLevel


def run(jrn=None, st=None, ev=None, facts=None, cfg=None, at=None):
    jrn = jrn or S.journey()
    st = st if st is not None else S.state()
    ev = ev or S.evaluation(evaluated_at=at or S.T0)
    cfg = cfg or S.config()
    return P.evaluate(jrn, st, ev, facts or [], cfg, at or S.T0)


def ev_at(p, at, o1, o2, **kw):
    """Evaluation whose evidence timestamps track the evaluation time."""
    return S.evaluation(
        risk=S.fake_risk(p),
        t1=S.live_evidence(obs_id=o1, evaluated_at=at),
        t2=S.live_evidence(obs_id=o2, role="TRAIN2", event="DEPARTURE",
                           evaluated_at=at),
        evaluated_at=at, **kw)


class ThresholdTests(unittest.TestCase):
    def test_frozen_defaults(self):
        cfg = S.config()
        self.assertEqual((cfg.watch_for("CAUTIOUS"), cfg.act_for("CAUTIOUS")),
                         (0.20, 0.45))
        self.assertEqual((cfg.watch_for("BALANCED"), cfg.act_for("BALANCED")),
                         (0.30, 0.60))
        self.assertEqual((cfg.watch_for("RELAXED"), cfg.act_for("RELAXED")),
                         (0.40, 0.70))
        self.assertEqual(cfg.clear_threshold, 0.15)
        for level in ("CAUTIOUS", "BALANCED", "RELAXED"):
            with self.assertRaises(P.PolicyError):
                cfg.watch_for(level.lower())

    def test_single_qualifying_does_not_escalate(self):
        ev = S.evaluation(risk=S.fake_risk(0.35))
        jrn, dec, _ = run(ev=ev)
        self.assertEqual(dec.risk_tier, "FINE")
        self.assertEqual(dec.transition, "")
        self.assertFalse(dec.notify)

    def test_two_consecutive_watch_confirms_once(self):
        st = S.state()
        jrn = S.journey()
        j1, d1, _ = run(jrn, st, S.evaluation(risk=S.fake_risk(0.35)))
        self.assertEqual(d1.transition, "")
        j2, d2, _ = run(j1, st, S.evaluation(
            risk=S.fake_risk(0.35),
            t1=S.live_evidence(obs_id="o1b"),
            t2=S.live_evidence(obs_id="o2b", role="TRAIN2", event="DEPARTURE"),
            evaluated_at=S.T0 + dt.timedelta(minutes=5)))
        self.assertEqual(d2.transition, "FINE_to_WATCH")
        self.assertEqual(j2.risk_tier, "WATCH")
        self.assertTrue(d2.notify)
        self.assertEqual(d2.notify_kind, "RISK_TRANSITION")
        self.assertEqual(j2.state_version, 2)  # one commit per evaluation

    def test_threshold_equality_is_inclusive(self):
        st = S.state()
        jrn = S.journey()
        run(jrn, st, S.evaluation(risk=S.fake_risk(0.30)))
        _, d2, _ = run(jrn, st, S.evaluation(
            risk=S.fake_risk(0.30),
            t1=S.live_evidence(obs_id="x1"),
            t2=S.live_evidence(obs_id="x2", role="TRAIN2", event="DEPARTURE"),
            evaluated_at=S.T0 + dt.timedelta(minutes=5)))
        self.assertEqual(d2.transition, "FINE_to_WATCH")

    def test_intermediate_resets_without_transition(self):
        st = S.state()
        jrn = S.journey()
        run(jrn, st, S.evaluation(risk=S.fake_risk(0.35)))
        j2, d2, _ = run(jrn, st, S.evaluation(
            risk=S.fake_risk(0.20),  # above clear 0.15, below watch 0.30
            t1=S.live_evidence(obs_id="y1"),
            t2=S.live_evidence(obs_id="y2", role="TRAIN2", event="DEPARTURE"),
            evaluated_at=S.T0 + dt.timedelta(minutes=5)))
        self.assertEqual(d2.transition, "")
        self.assertEqual(j2.risk_tier, "FINE")
        self.assertEqual(st.watch_streak, 0)

    def test_act_precedence_over_watch(self):
        st = S.state()
        jrn = S.journey()
        run(jrn, st, S.evaluation(risk=S.fake_risk(0.65)))
        _, d2, _ = run(jrn, st, S.evaluation(
            risk=S.fake_risk(0.65),
            t1=S.live_evidence(obs_id="z1"),
            t2=S.live_evidence(obs_id="z2", role="TRAIN2", event="DEPARTURE"),
            evaluated_at=S.T0 + dt.timedelta(minutes=5)))
        self.assertEqual(d2.transition, "FINE_to_ACT_NOW")
        self.assertEqual(st.act_streak, 0)  # reset after firing

    def test_unusable_resets_streaks(self):
        st = S.state()
        jrn = S.journey()
        run(jrn, st, S.evaluation(risk=S.fake_risk(0.35)))
        self.assertEqual(st.watch_streak, 1)
        run(jrn, st, S.evaluation(risk=S.fake_risk(None, usable=False),
                                  t1=S.live_evidence(obs_id="u1"),
                                  t2=S.live_evidence(obs_id="u2", role="TRAIN2", event="DEPARTURE")))
        self.assertEqual((st.watch_streak, st.act_streak, st.clear_streak),
                         (0, 0, 0))

    def test_duplicate_evaluation_is_noop(self):
        st = S.state()
        jrn = S.journey()
        ev = S.evaluation(risk=S.fake_risk(0.35))
        _, d1, _ = run(jrn, st, ev)
        j2, d2, _ = run(jrn, st, ev)
        self.assertTrue(d2.duplicate)
        self.assertEqual(d2.transition, "")
        self.assertFalse(d2.notify)
        self.assertEqual(st.watch_streak, 1)  # not double-counted
        self.assertEqual(j2.state_version, jrn.state_version)


class HysteresisTests(unittest.TestCase):
    def watch(self, st, jrn, tag=""):
        run(jrn, st, S.evaluation(risk=S.fake_risk(0.35),
                                  t1=S.live_evidence(obs_id="w1" + tag),
                                  t2=S.live_evidence(obs_id="w2" + tag, role="TRAIN2", event="DEPARTURE"),
                                  evaluated_at=S.T0))
        return run(jrn, st, S.evaluation(risk=S.fake_risk(0.35),
                                         t1=S.live_evidence(obs_id="w3" + tag),
                                         t2=S.live_evidence(obs_id="w4" + tag, role="TRAIN2", event="DEPARTURE"),
                                         evaluated_at=S.T0 + dt.timedelta(minutes=5)))

    def test_recovery_needs_two_clears(self):
        st = S.state()
        jrn = S.journey()
        jrn, _, _ = self.watch(st, jrn)
        self.assertEqual(jrn.risk_tier, "WATCH")
        _, d, _ = run(jrn, st, S.evaluation(
            risk=S.fake_risk(0.10),
            t1=S.live_evidence(obs_id="c1"),
            t2=S.live_evidence(obs_id="c2", role="TRAIN2", event="DEPARTURE"),
            evaluated_at=S.T0 + dt.timedelta(minutes=10)))
        self.assertEqual(d.transition, "")
        self.assertEqual(st.clear_streak, 1)
        jrn2, d2, _ = run(jrn, st, S.evaluation(
            risk=S.fake_risk(0.10),
            t1=S.live_evidence(obs_id="c3"),
            t2=S.live_evidence(obs_id="c4", role="TRAIN2", event="DEPARTURE"),
            evaluated_at=S.T0 + dt.timedelta(minutes=15)))
        self.assertEqual(d2.transition, "WATCH_to_CLEARED")
        self.assertEqual(jrn2.risk_tier, "CLEARED")

    def test_intermediate_does_not_oscillate(self):
        st = S.state()
        jrn = S.journey()
        jrn, _, _ = self.watch(st, jrn)
        _, d, _ = run(jrn, st, S.evaluation(
            risk=S.fake_risk(0.20),
            t1=S.live_evidence(obs_id="m1"),
            t2=S.live_evidence(obs_id="m2", role="TRAIN2", event="DEPARTURE"),
            evaluated_at=S.T0 + dt.timedelta(minutes=10)))
        self.assertEqual(d.transition, "")
        self.assertEqual(jrn.risk_tier, "WATCH")

    def test_reescalation_after_cleared(self):
        st = S.state()
        jrn = S.journey()
        jrn, _, _ = self.watch(st, jrn, tag="a")
        for i, obs in enumerate(("c1", "c3")):
            at = S.T0 + dt.timedelta(minutes=10 + i * 5)
            jrn, _, _ = run(jrn, st, ev_at(0.10, at, obs, "c%d" % (i * 2 + 2)), at=at)
        self.assertEqual(jrn.risk_tier, "CLEARED")
        at1 = S.T0 + dt.timedelta(minutes=25)
        run(jrn, st, ev_at(0.40, at1, "r1", "r2"), at=at1)
        at2 = S.T0 + dt.timedelta(minutes=30)
        jrn2, d2, _ = run(jrn, st, ev_at(0.40, at2, "r3", "r4"), at=at2)
        self.assertEqual(d2.transition, "CLEARED_to_WATCH")
        self.assertEqual(jrn2.risk_tier, "WATCH")


class CooldownTests(unittest.TestCase):
    def test_same_tier_suppressed_then_reminded(self):
        st = S.state()
        jrn = S.journey()
        t0 = S.T0
        jrn, _, _ = run(jrn, st, ev_at(0.35, t0, "q0a", "q0b"), at=t0)
        jrn, d2, _ = run(jrn, st, ev_at(0.36, t0 + dt.timedelta(minutes=5), "q1", "q2"),
                         at=t0 + dt.timedelta(minutes=5))
        self.assertEqual(d2.transition, "FINE_to_WATCH")
        self.assertTrue(d2.notify)
        # 5 minutes later, same tier: suppressed, no new transition.
        _, d3, _ = run(jrn, st, ev_at(0.37, t0 + dt.timedelta(minutes=10), "q3", "q4"),
                       at=t0 + dt.timedelta(minutes=10))
        self.assertEqual(d3.transition, "")
        self.assertFalse(d3.notify)
        self.assertIn("cooldown_suppressed_same_tier", d3.suppressed_reasons)
        # After cooldown: reminder, tier unchanged.
        _, d4, _ = run(jrn, st, ev_at(0.38, t0 + dt.timedelta(minutes=25), "q5", "q6"),
                       at=t0 + dt.timedelta(minutes=25))
        self.assertTrue(d4.notify)
        self.assertEqual(d4.notify_kind, "COOLDOWN_REMINDER")
        self.assertEqual(d4.transition, "")

    def test_terminal_journey_preserved(self):
        from crossover.enums import LifecycleStatus
        st = S.state()
        jrn = S.journey(lifecycle_status=LifecycleStatus.MISSED,
                        risk_tier="ACT_NOW")
        _, dec, _ = run(jrn, st, S.evaluation(risk=S.fake_risk(0.9)))
        self.assertFalse(dec.usable)
        self.assertIn("journey_terminal", dec.unusable_reasons)
        self.assertEqual(dec.risk_tier, "ACT_NOW")


class CalibrationTests(unittest.TestCase):
    def test_raw_probability_never_calibrated(self):
        _, dec, _ = run(ev=S.evaluation(risk=S.fake_risk(0.42)))
        self.assertEqual(dec.p_miss_used, 0.42)
        self.assertEqual(dec.calibration_status, "NOT_CALIBRATED")


class StreakSemanticsTests(unittest.TestCase):
    """Frozen §10: dual qualification starts only the ACT streak."""

    def test_dual_then_watch_only_remains_fine(self):
        st = S.state()
        jrn = S.journey()
        jrn, d1, _ = run(jrn, st, ev_at(0.65, S.T0, "h1", "h2"))
        self.assertEqual(jrn.risk_tier, "FINE")
        self.assertEqual((st.act_streak, st.watch_streak), (1, 0))
        at = S.T0 + dt.timedelta(minutes=5)
        jrn2, d2, _ = run(jrn, st, ev_at(0.34, at, "h3", "h4"), at=at)
        self.assertEqual(d2.transition, "")
        self.assertEqual(jrn2.risk_tier, "FINE")
        self.assertEqual((st.act_streak, st.watch_streak), (0, 1))

    def test_dual_then_dual_confirms_act_directly(self):
        st = S.state()
        jrn = S.journey()
        jrn, d1, _ = run(jrn, st, ev_at(0.65, S.T0, "k1", "k2"))
        self.assertEqual(jrn.risk_tier, "FINE")
        at = S.T0 + dt.timedelta(minutes=5)
        jrn2, d2, _ = run(jrn, st, ev_at(0.72, at, "k3", "k4"), at=at)
        self.assertEqual(d2.transition, "FINE_to_ACT_NOW")
        self.assertEqual(jrn2.risk_tier, "ACT_NOW")

    def test_non_qualifying_first_never_counts(self):
        st = S.state()
        jrn = S.journey()
        run(jrn, st, ev_at(0.25, S.T0, "m1", "m2"))
        at = S.T0 + dt.timedelta(minutes=5)
        _, d2, _ = run(jrn, st, ev_at(0.34, at, "m3", "m4"), at=at)
        self.assertEqual(d2.transition, "")
        self.assertEqual(st.watch_streak, 1)


class DepartedPredicateTests(unittest.TestCase):
    """Frozen §5 ready-time predicate unit coverage."""

    def t1(self, mean=60.0, at=None):
        return S.live_evidence(obs_id="p1", mean=mean, evaluated_at=at or S.T0)

    def t2(self):
        return S.live_evidence(obs_id="p2", mean=12.0, sigma=5.0,
                               role="TRAIN2", event="DEPARTURE",
                               evaluated_at=S.T0)

    def evaluation(self):
        return S.evaluation(t1=self.t1(), t2=self.t2(),
                            transfer_median=330.0,
                            evaluated_at=S.T0)

    def test_late_departure_proves_missed(self):
        ev = self.evaluation()
        ok, reason = P.departed_proves_missed(ev, S.D2, S.config(), S.T0)
        self.assertTrue(ok)
        self.assertEqual(reason, "departed_predicate_satisfied")

    def test_late_departure_does_not_prove_missed(self):
        # Train 1 is 60 minutes late (ready 04:20); a 04:28 departure
        # leaves the passenger able to make the boarding cutoff.
        ev = self.evaluation()
        late = S.A1 + dt.timedelta(minutes=75)
        ok, reason = P.departed_proves_missed(ev, late, S.config(), S.T0)
        self.assertFalse(ok)
        self.assertEqual(reason, "departed_predicate_passenger_could_board")

    def test_exact_cutoff_boundary_is_not_missed(self):
        ev = self.evaluation()
        # ready_at = A1 + 60min + 429s; departure - 180s == ready_at.
        ready_at = S.A1 + dt.timedelta(minutes=60, seconds=429)
        boundary = ready_at + dt.timedelta(seconds=180)
        ok, _ = P.departed_proves_missed(ev, boundary, S.config(), S.T0)
        self.assertFalse(ok)

    def test_missing_train1_median_is_unevaluable(self):
        ev = self.evaluation()
        ev = P.dataclasses.replace(
            ev, train1=P.dataclasses.replace(ev.train1,
                                             delay_mean_minutes=None,
                                             delay_median_minutes=None))
        ok, reason = P.departed_proves_missed(ev, S.D2, S.config(), S.T0)
        self.assertFalse(ok)
        self.assertEqual(reason, "departed_predicate_train1_unusable")

    def test_missing_transfer_p90_is_unevaluable(self):
        ev = P.dataclasses.replace(self.evaluation(), transfer_p90_seconds=None)
        ok, reason = P.departed_proves_missed(ev, S.D2, S.config(), S.T0)
        self.assertFalse(ok)
        self.assertEqual(reason, "departed_predicate_no_transfer_p90")


class HardFactLockTests(unittest.TestCase):
    """A proven inability cannot be cleared by estimated probability."""

    def test_probability_cannot_reverse_hard_fact_act_now(self):
        from crossover import hardfacts as H
        fact = H.HardFactEvidence(
            train_role="TRAIN1", operational_event_type="CANCELLED",
            train_run_id="R1", journey_id="J1",
            transfer_station_code="KPD", source_namespace="MANUAL_NTES",
            source_fact_key="K-lock", source_observed_at_utc=S.T0,
            event_station_code="KPD", corroborated=True,
            verification_provenance="v")
        st = S.state()
        jrn = S.journey()
        jrn, dec, _ = run(jrn, st, S.evaluation(risk=S.fake_risk(0.02)),
                          facts=[fact])
        self.assertEqual(jrn.risk_tier, "ACT_NOW")
        self.assertTrue(st.hard_fact_lock)
        for i in range(2):
            at = S.T0 + dt.timedelta(minutes=5 * (i + 1))
            jrn, dec, _ = run(jrn, st, ev_at(0.05, at, f"l{i}", f"m{i}"),
                              at=at)
        self.assertEqual(jrn.risk_tier, "ACT_NOW")
        self.assertEqual(dec.transition, "")
        self.assertEqual((st.watch_streak, st.act_streak, st.clear_streak),
                         (0, 0, 0))


class BoundaryInputTests(unittest.TestCase):
    def test_naive_evaluated_at_rejected_as_policy_error(self):
        with self.assertRaises(P.PolicyError):
            P.evaluate(S.journey(), S.state(), S.evaluation(),
                       [], S.config(),
                       dt.datetime(2026, 12, 17, 2, 0))

    def test_naive_source_timestamp_rejected_as_policy_error(self):
        import dataclasses
        t1 = S.live_evidence(obs_id="nv")
        t1 = dataclasses.replace(
            t1, source_observed_at=dt.datetime(2026, 12, 17, 2, 0))
        with self.assertRaises(P.PolicyError):
            P.evaluate(S.journey(), S.state(),
                       S.evaluation(t1=t1), [], S.config(), S.T0)

    def test_naive_schedule_rejected_as_policy_error(self):
        import dataclasses
        ev = S.evaluation(schedule=False,
                          evaluated_at=S.T0)
        ev = dataclasses.replace(
            ev,
            scheduled_arrival_1_utc=dt.datetime(2026, 12, 17, 8, 0),
            scheduled_departure_2_utc=dt.datetime(2026, 12, 17, 8, 52))
        with self.assertRaises(P.PolicyError):
            P.evaluate(S.journey(), S.state(), ev, [], S.config(), S.T0)

    def test_message_context_carries_decision_lineage(self):
        _, dec, _ = run(ev=S.evaluation(risk=S.fake_risk(0.35)))
        ctx = dec.message_context
        self.assertEqual(ctx["evaluation_id"], dec.evaluation_id)
        self.assertEqual(ctx["policy_version"], "POLICY_V1")
        self.assertTrue(ctx["policy_config_hash"])
        self.assertEqual(ctx["prediction_status"], "AVAILABLE")
        self.assertEqual(ctx["train1"]["observation_id"], "o1")
        self.assertIsNotNone(ctx["train1"]["age_minutes"])
        self.assertEqual(ctx["train2"]["event"], "DEPARTURE")


if __name__ == "__main__":
    unittest.main()
