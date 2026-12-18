# Phase 4 — Frozen Scenario Traceability

Frozen source: `docs/specification/case-catalogue.md` (v0.8, 16 cases).
"Covered" means a Phase 4 test asserts the required Phase 4 behaviour;
selection, alerting and integration behaviours belong to other phases.

## Applicable to Phase 4

| Case | Frozen behaviour relevant to Phase 4 | Phase 4 test(s) |
|---|---|---|
| 2 — Late / On time | Buffer shrinks; joint P(miss) rises | `test_train1_delay_increases_risk`, `test_mid_case_strictly_between` |
| 3 — Late / Late by less | Sample both delay distributions; Train 1 lateness alone is not a miss | `test_delayed_train2_can_rescue`, `test_mid_case_strictly_between`, `test_l1_quantiles_sampled` |
| 5 — On time / Late | Train 2 delay widens buffer; risk falls | `test_train2_delay_decreases_risk` |
| 8 — Platform change | Update platform path or widen transfer distribution; recompute risk | `test_platform_cases`, `test_unknown_widens_sigma`, transfer platform tests |
| 10 — Stale feed + prior substitution | Validated Train 2 prior yields ESTIMATED/DEGRADED usable evaluation | `test_stale_train2_is_unusable` (unavailable branch), `test_l1_quantiles_sampled` (prior-stats sampling) |
| 12 — Train 2 dark + prior window | Prior may substitute as ESTIMATED within window | `test_stale_train2_is_unusable`, `test_l1_quantiles_sampled` |
| 14 — Not started → ESTIMATED | Provenance stays ESTIMATED until live evidence | `test_assumption_lineage`, provenance assertions in risk summaries |
| Boundary subfixtures (10–12) | Missing-mean observations → unusable with `TRAIN1/2_*_UNAVAILABLE` reasons, null probability, no zero inference, no older-observation fallback; strict miss boundary | `test_missing_train1_is_unusable_not_zero`, `test_stale_train2_is_unusable`, `test_boundary_is_strict`, `test_forced_miss_is_exactly_one` |

## Deferred / out of scope for Phase 4

| Case | Reason |
|---|---|
| 1 — duplicate poll/evaluation idempotency | Phase 2 registry ownership |
| 4 — recovery distribution update | Phase 3 evidence selection ownership; Phase 4 consumes updated estimates |
| 6, 7 — Train 1 / Train 2 hard facts | Hard-fact handling explicitly outside Phase 4; never inferred from delays |
| 9 — Train 2 already departed | Lifecycle/hard-fact handling (later deterministic work) |
| 10, 11 — NOT_SURE / slack fallback presentation | Phase 5 alert-policy ownership |
| 13 — implausible-jump quarantine | Phase 2/3 observation acceptance ownership |
| 15 — provider/send failure | Quota/infrastructure ownership |
| 16 — outcome logging | Later-phase outcome work |

Cases 10–12 are split: the prior-substitution sampling half is Phase 4
and tested; thresholds, counters, slack fallbacks and presentation are
Phase 5. No Phase 5 alert policy, thresholds, hysteresis, cooldown,
notifications or alternatives are implemented here.
