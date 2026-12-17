# Phase 2 — Implementation Overview

Offline-first data platform and deterministic railway core for The CrossOver
(consolidated roadmap Phase 2 = original Phases 2 + 3). No probabilistic
forecasting, no Monte Carlo and no transfer distributions in this phase.

## What was built

Application code lives in `crossover/` (standard library only):

| Module | Responsibility |
|---|---|
| `enums.py` | Frozen-spec enumerations; risk, lifecycle, confidence and presentation stay separate types |
| `domain.py` | Entities/value objects (`TrainRunId`, `TrainRun`, `TrainObservation`, `ScheduleSnapshot`, `Journey`, `QuotaReservation`, `ProviderUsage`), UTC discipline, `Clock` port |
| `observations.py` | Normalize → accept → apply pipeline; unknown statuses stay unknown; older evidence never overwrites newer state |
| `timetable.py` | Route validation, transfer identification, slack/boarding-cutoff, IST timezone and day offsets |
| `lifecycle.py` | Train operational-state and journey-lifecycle machines; terminal states sticky |
| `registry.py` | One monitoring target per TrainRun, idempotent journey attach with reactivation, retryable fan-out, global due-run sweeper |
| `quota.py` | Atomic quota manager (hard + per-minute caps, in-flight recovery with fresh attempt numbers), in-memory store and DynamoDB contract over an injected client |
| `provider.py` | Provider port, scripted fake, RailRadar normalization honoring Phase 1 evidence, default-disabled exception gate |
| `storage.py` | Default-deny retention policy with guarded repositories, DynamoDB operational contract, replay-fixture access |

Tests (verified total reported in `acceptance-report.md`; includes the untouched 41 probe tests) live in
`tests/test_{domain,observations,timetable,lifecycle,monitoring,quota,provider,storage,engine,security}.py`
with shared builders in `tests/support.py` and synthetic fixtures in
`fixtures/synthetic/`. Every test is offline: mocks, fixtures or in-memory
adapters only.

## Key evidence values reused (historical, not live)

MAS (Chennai Central), KPD (Katpadi Jn), SBC (KSR Bengaluru); Train 1
`12243`, Train 2 `12639`; 52-minute scheduled buffer on 2026-12-17. These
anchor the corridor integration test as fixed constants.

## Gates and limits

- Live provider access stays disabled until the owner supplies the
  billing usage-period identity and authorizes a budget
  (`QuotaManager.enabled` is False by default).
- Retention is default-deny (see `retention-matrix.md`); exception hard
  facts are disabled pending source verification.
- Outstanding external gates: usage-period reset date, permitted history
  source, exception verification (see `limitations.md`).
