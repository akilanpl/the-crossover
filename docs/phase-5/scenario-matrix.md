# Phase 5 — 16-Case Scenario Matrix

Maps each frozen catalogue case to its regression test(s) in
`tests/test_usecase.py` (end-to-end) plus focused unit suites.
Catalogue subfixtures are listed under their parent case.

| Case | Behaviour | Tests |
|---|---|---|
| 1 | On-time stays FINE/quiet | `CorridorCases.test_case1_on_time_quiet` |
| 2 | Train 1 delay confirms WATCH after two evaluations; single hit does not escalate; ACT precedence; exact §10 streak sequences | `test_case2_train1_delay_confirms_watch`, `test_policy` threshold/precedence/duplicate tests, `StreakSemanticsTests` (dual→watch-only, dual→dual, non-qualifying-first) |
| 3 | Train 2 delay preserves connection; no Train-1-alone assumption | `test_case3_train2_delay_preserves_connection` |
| 4 | Recovery clears only after two sub-clear evaluations | `test_case4_recovery_clears` |
| 5 | Train 2 delay reduces risk | `test_case5_train2_delay_reduces_risk` |
| 6 | Accepted Train 1 hard fact → immediate ACT_NOW; lock permanence; run/date scope | `test_case6_train1_cancel_immediate`, `test_probability_cannot_reverse_hard_fact_act_now`, `ScopeTests` (wrong run/date/station, missing scope), vocabulary/route-proof tests |
| 7 | Accepted Train 2 hard fact → immediate ACT_NOW; terminal-at-transfer subfixture | `test_case7_train2_cancel_immediate`, `test_hardfacts` terminal/diversion/skip/scope tests |
| 8 | Platform change is not a hard fact; recompute via probability path | `test_case8_platform_change_is_not_a_hard_fact` |
| 9 | Departed Train 2 → predicate-gated MISSED + ACT_NOW, two events, one message, frozen GROUP, alternatives | `test_case9_departed_missed_with_alternatives` (single-message + GROUP assertions), `test_departed_predicate_false_downgrades_without_missed`, `DepartedPredicateTests` (satisfied/could-board/boundary/unevaluable), `test_departed_wrong_station_rejected` |
| 10 | Stale + thin buffer → NOT_SURE; fresh-but-undistributable → UNAVAILABLE + TRAIN1 code | `test_case10_stale_thin_buffer_not_sure`, `test_fresh_but_undistributable_means_are_unavailable`, `test_estimate_none_is_unavailable_not_sure_on_thin_buffer` |
| 11 | Stale + loose buffer stays quiet with stale badge | `test_case11_stale_loose_buffer_quiet` |
| 12 | Train 2 stale/dark; validated-prior substitution path (mechanism version-gated; Train 1 priors denied by default per catalogue; validation version + window enforced for both trains) | `test_case12_validated_prior_usable_degraded`, Train 2 missing-mean subfixture in `test_fresh_but_undistributable_means_are_unavailable` |
| 13 | Implausible spike quarantined, then corroborated | `test_case13_implausible_spike_quarantined_then_corroborated`, `test_policy` plausibility tests |
| 14 | ESTIMATED pre-start inputs stay labelled, policy-eligible only via explicit prior path | `test_case14_pre_start_estimated_labelled` |
| 15 | Replay idempotent; group claim/ack; no duplicate logical event; probability transitions survive seen facts | `test_case15_replay_is_idempotent_and_claimable`, `test_probability_transition_survives_seen_fact`, `test_notify` store + golden-vector tests |
| 16 | Outcome contract: stable join keys exposed, no outcome store in Phase 5 | `test_case16_outcome_contract_exposed_not_implemented` |

Cross-cutting: `test_simulated_*` (provenance gating), `test_real_phase4_output_flows_through` (Phase 4 contract wiring), `test_alternatives` (12 selection/ready-time/dedupe tests), `test_missing_schedule_never_crashes_slack`, `test_stale_only_median_uses_safe_direction_slack`, `test_wrong_run_fact_never_applies`, `test_postdating_fact_rejected_for_dated_journey`, `test_unknown_train1_delay_yields_no_feasible_alternative`, `test_transfer_object_median_used_when_argument_absent`, `HardFactLockTests`, `BoundaryInputTests` (naive datetimes, message context).

Deferred to Phase 6: outcome ingestion and error logging (16),
transport/DLQ recovery (15), deployed outbox transactions.
