# Phase 2 — Independent Verification Report

**Verdict: FAIL — implementation defects found (3 blockers).** No repairs
made in this prompt; no code, test, fixture, spec or ledger bytes changed.
No network, key, AWS or database contact at any point.

## 0. Baseline and scope (all confirmed)

- Workspace `/Users/akilan/projects/the-crossover`, branch `main`.
- HEAD `c1f1febfe449b009ea92f09fe940017b17f98cde`, parent
  `d22c65ea78b0e2ffd150089d7006ec54d94cb68b`; `origin/main` in sync (0/0);
  worktree clean at start.
- Diff `HEAD^..HEAD`: 34 files, +3625/−34 — new `crossover/` (10 modules),
  11 Phase 2 test files + `tests/support.py`, `docs/phase-2/` (10 files),
  1 synthetic fixture, `README.md`, `docs/specification/roadmap.md`.
- Blob-identical to parent: `tools/railradar_probe.py`,
  `tests/test_probe_runner.py`, `docs/phase-1/quota-ledger.csv`, all 13
  `docs/phase-1/probe-*.json`, all frozen spec files and all four ADRs.
  Only modified spec file is the authorized `roadmap.md` reorganization.

## 1. Test reproduction: 150/150 pass, syntax clean

`python3 -B -m unittest discover -s tests` → `Ran 150 tests ... OK`
(41 probe + 109 Phase 2), verified twice. `ast.parse` clean over
`crossover/` and `tests/`. No lint/type/build system is configured in the
repository, so none is claimed. The suite runs offline in <1 s, consistent
with no external connections. Passing tests do not, however, cover the
defects below: quota tests use one manager (never cross-manager races),
registry tests never fail the evaluator, no test feeds non-finite delays,
and the Dynamo fake does not model the documented index.

## 2. Domain, timetable, lifecycle — PASS with minor notes

- Identity (`domain.py` TrainRunId): namespace/number/date key, string
  numbers, UTC discipline — verified incl. malformed inputs.
- Timetable (`timetable.py`): transfer-halt check, order check, slack vs
  usable buffer distinct, exact cutoff boundary tested, IST conversion and
  overnight offsets correct; corridor 52-minute constant reconstructs.
- Lifecycle (`lifecycle.py`): terminal train/journey states sticky,
  UNKNOWN never advances, version conflicts reject, invalid registration
  cannot activate, outcomes close ACTIVE only. Matrix spot-checked
  (NOT_STARTED→ARRIVED refused, DELAYED duplicate no-op, RUNNING→CANCELLED
  accepted). CANCELLED→DIVERTED is refused although the spec text only
  forbids return to ACTIVE — safe direction, noted not defected.
- Minor notes (not blockers): `Journey.__post_init__` (`domain.py:279`)
  validates but does not normalize timestamps to UTC (QuotaReservation and
  TrainObservation do); `local_to_utc` (`timetable.py:37`) coerces day
  offset ≤0 to day 1 silently; the corridor integration test passes one
  boolean for both `order_ok` and `buffer_ok`, leaving the mixed path
  untested at journey level.

## 3. Observations — PASS with one minor finding

Normalize/accept/apply separation verified: missing identity/provenance
rejected, unknown statuses stay UNKNOWN (never RUNNING), absent delay stays
None, stale flagged, duplicates/out-of-order rejected, missing delay never
erases prior delay, fetch fallback auditable. STALE-but-newer evidence still
applying is a defensible estimator semantic (quality travels with it).
- Minor F-OBS-1: non-finite delays (`nan`/`inf`) are accepted as-is
  (`observations.py:62` has no finiteness check); `nan` poisons later
  comparisons and JSON output. Reproduce: normalize `delay_minutes: nan`
  → accepted, delay `nan`.
- Minor F-OBS-2: an UNKNOWN-status observation newer than a terminal state
  overwrites `TrainRun.train_state` (demonstrated CANCELLED → UNKNOWN via
  `apply_observation`, `observations.py:206`). The lifecycle machine itself
  ignores UNKNOWN, so this is transient display-state erosion, not a
  decision error — but it contradicts the hard-state preservation rule at
  entity level and should refuse to regress known→UNKNOWN.

## 4. BLOCKER B1 — quota atomicity and DynamoDB contract broken

The frozen invariant requires one conditional transaction that inserts the
reservation only if absent AND increments the counter only below the hard
cap. The implementation cannot provide it:

- `DynamoQuotaStore.insert_reservation` (`quota.py:227`) and the counter
  update inside `save_usage` (`quota.py:211`, unconditional last-writer-wins
  put) are two independent writes. Across workers this permits hard-cap
  overshoot and lost counter updates; `complete()` (`quota.py:378`) pairs a
  conditional state change with an unconditional tally with the same
  divergence. Demonstrated structurally; the fake table cannot refute it
  because it models no concurrency.
- The per-minute query (`quota.py:274`) assumes a
  `provider-period-time-index` on a `provider_period` attribute that
  `_reservation_item` never writes (verified: stored keys lack it), so the
  window count is unprovable and would return empty on a real table — while
  the fake ignores `IndexName` and scans everything, masking the defect.
  Per-minute enforcement is therefore unproven on the Dynamo path.
- `InMemoryQuotaStore` + single `QuotaManager` is atomic in practice
  (manager RLock; 150 racing threads held cap in stress runs), but there is
  no shared atomic primitive across manager instances — check-then-act
  spans separate store calls (`quota.py:332`). The prompt's cross-manager
  case is untested and unprovable by construction.
- Required fix direction (fix prompt, not here): make cap-check, insert
  and counter increment one atomic unit (store-level conditional primitive;
  DynamoDB TransactWriteItems), write the index keys the query assumes, and
  add cross-manager/duplicate-identity/concurrency-overspend tests that
  assert totals never exceed caps.

## 5. BLOCKER B2 — registry fan-out silently loses journeys (×2, demonstrated)

`notify_observation` (`registry.py:84`) marks every attached journey
notified *before* invoking the evaluator, and `attach_journey`
(`registry.py:44`) never reactivates a run:

- Evaluator throws on journey 1 of 2 → journey 2 is never evaluated, the
  exception propagates, and a retry is a no-op: **j2's reevaluation is
  silently lost forever**. Reproduced: evaluated `['j1']`, retry `()`.
  This is exactly the marker-before-work failure the requirements name,
  violating ADR-001 ("re-evaluates every active journey") and the
  documented exact-once claim (actual guarantee: at-most-once per process).
- Detach-all → `deactivate_if_unused` → reattach → run stays inactive and
  `DueRunSweeper` never returns it again. Reproduced: `active after
  reattach: False`, sweeper `()`. A reattached journey is silently never
  polled. The brief explicitly requires reattach not to strand a run.
- Required fix direction: mark-after-success (or per-journey error capture
  with surfaced failures and retryable markers) and reactivation on attach
  of a live journey, plus tests for throwing evaluators, reattach, and
  concurrent same-observation fan-out.

## 6. BLOCKER B3 — persistent provider writes share the ephemeral default

`RetentionPolicy.allow_operational_state` defaults True (`storage.py:27`)
and governs the in-memory facade and the DynamoDB adapter identically:
`DynamoOperationalStore.put_run/put_journey` (`storage.py:166`) persist
provider-derived current state (delays, statuses) under the default
policy. The build permits *ephemeral in-memory* processing, but persistent
provider-derived operational retention is an unresolved rights gate — and
the implementation makes no ephemeral/persistent distinction. Counter-case
recorded fairly: the frozen architecture mandates a DynamoDB operational
store, so the *interface* must exist; but default-allowing persistent
provider writes preempts the owner's permission decision. Required fix:
default-deny (or a separate persistent-state capability defaulting deny)
for the DynamoDB adapter path; keep in-memory ephemeral processing
allowed. Raw-body refusal, denied cache/history/archive/ML/exception paths,
fixture provenance checks and the `DENY_ALL` profile all verified working.

## 7. Provider gate, security, docs — PASS with minor notes

- Arrival/departure delay keys distinct and sequence-tied; top-level
  `delayMinutes` never auto-mapped; missing delays None; unknown statuses
  UNKNOWN; missing `exceptions` → UNAVAILABLE (never `[]`); all 10
  hard-fact pairs match alert-policy §5 exactly; gate defaults disabled
  with nothing in Phase 2 consuming `interpret()` — sufficient for the
  present boundary. Enablement remains a one-boolean flip with no evidence
  linkage; that flip must cite verification when it happens.
- Security: no network/cloud/credential imports or key reads anywhere in
  `crossover/`; no raw bodies in fixtures/docs; no background workers;
  no import-time side effects; no mutable globals; probe redirect refusal
  intact (41/41 green). Review notes, not violations: the import scan does
  not cover `subprocess`-launched networking (none present), and the
  fixture store does not confine `load()` to its directory (reads before
  the provenance check; test-only surface, local files only).
- Docs: `docs/phase-2/` matches implementation (150-test claim reproduced,
  no Phase 3/MC/forecasting code — grep clean, no AWS/live claims, gates
  explicit). Roadmap retains every original deliverable/gate (spot-checked:
  idempotency, observability, backtest/held-out, calibration, least
  privilege); the original "permitted replayable history" gate item now
  lives as open gate B rather than a Phase 2 claim — accepted as honest
  reorganization, though naming the trace explicitly would help.
- External prerequisites A/B/C remain correctly open; synthetic fixtures
  are not presented as performance evidence.

## 8. Verdict — FAIL (3 blockers, minors listed, nothing else to redo)

- B1 quota/Dynamo atomicity (§4), B2 registry silent loss ×2 (§5), B3
  persistent-write default (§6) must be fixed and regressed. Minors
  F-OBS-1/2 and §2/§7 notes should ride the same fix prompt; none alone
  blocks acceptance.
- Preserved as verified: domain/timetable/lifecycle semantics, observation
  pipeline, provider vocabulary and gate posture, security isolation,
  documentation accuracy, frozen-spec and Phase 1 evidence integrity.
- Fix-prompt scope: the three blockers (+ bundled minors) with new tests
  that fail before and pass after — cross-manager overspend asserts,
  throwing-evaluator and reattach tests, index-attribute and conditional
  tests against a faithful fake, persistent-deny default tests. No new
  quota spend, no live calls, no Phase 3 work.
- Git: this report is intentionally left uncommitted per FAIL stop rules;
  the worktree otherwise matches `c1f1feb`. No implementation, test,
  fixture, spec or ledger byte was changed in this run.

---

## 9. Fix-and-retest addendum (third and final Phase 2 prompt, 2026-12-17)

The FAIL above is preserved verbatim as the original finding. Every
defect it names was fixed in one coordinated pass with no live calls, no
key access, no AWS contact and no Phase 1/frozen-spec modification
(blob-identical to `d22c65e`, verified by `git hash-object` comparison).

### B1 — quota atomicity (fixed)

- Atomicity moved into the storage contract (`crossover/quota.py`):
  `reserve_atomically` / `complete_atomically` / `fail_lease_atomically`
  are single all-or-nothing operations. The manager is a thin
  validation/mapping layer; no read-then-write spans manager calls.
- `InMemoryQuotaStore` holds one store-level lock across duplicate
  detection, both cap checks, insertion and both counter updates, shared
  by all manager instances.
- `DynamoQuotaStore` issues one `transact_write_items` per operation:
  conditional reservation `Put`, conditional usage-counter `Update`
  (hard cap), conditional minute-bucket `Update` (per-minute cap).
  Cancellation reasons map to duplicate/exhausted/rate-limited; anything
  else fails closed without claiming.
- Per-minute semantics reconciled to the provider's UTC clock-minute
  bucket (`minute_bucket_id`); every reservation/bucket item writes the
  `provider_period` / `bucket_id` attributes the transaction relies on.
  No enforcement path uses a GSI COUNT.
- New tests (`tests/test_quota.py`, 27 tests): cross-manager races on a
  shared store, duplicate-identity races, hard-cap and per-minute
  collisions on small caps, completion/recovery single-winner races, a
  condition-evaluating all-or-nothing transaction fake, and serialized
  item-shape asserts. 27/27 pass.

### B2 — fan-out loss + reactivation (fixed)

- `notify_observation` (`crossover/registry.py`) now claims each
  journey/observation pair before the callback and marks it delivered
  only after success, returning a structured `FanoutResult`
  (completed/failed/skipped/pending). A throw records failure, releases
  the claim and never blocks siblings; repeats retry failures, skip
  delivered pairs and report in-flight pairs as pending. Documented
  guarantee: retryable at-least-once with per-process dedup; distributed
  exactly-once explicitly deferred, not claimed.
- `attach_journey` reactivates an inactive non-terminal run with an
  immediately-due poll slot; terminal runs stay inactive.
- New tests (`tests/test_monitoring.py`, `FanoutRetryTests` +
  `ReactivationTests`, 11 tests): first-fails-second-still-runs,
  retry-after-failure, partial-work same-identity retry, no-reevaluation,
  concurrent-duplicate single-callback with pending probe, concurrent
  distinct journeys, reattach-reactivation with sweeper proof,
  idempotent reattach, terminal safety, detach/deactivate sequence,
  single-target preservation. All pass.

### B3 — persistent data-rights bypass (fixed)

- `apply_observation` marks runs `provider_derived=True` (sticky) with
  `provider_source` on LIVE/ESTIMATED evidence (`crossover/domain.py`,
  `crossover/observations.py`).
- `DynamoOperationalStore.put_run` denies provider-derived runs by
  default; persistence additionally requires an explicit
  `ProviderDataGrant` (identity/issuer/timestamp, covering scope,
  unexpired). No valid grant exists or was created; denial precedes any
  client call. In-memory `GuardedStore` remains available for ephemeral
  offline processing — the distinction is explicit and documented.
- New tests (`tests/test_storage.py`,
  `ProviderDerivedPersistenceTests`, 9 tests): LIVE marking, SIMULATED
  non-marking, stickiness, ephemeral allowance, Dynamo default denial
  with a client that must never be called, non-provider Dynamo
  allowance, malformed/expired/wrong-scope grant rejection,
  missing-grant denial. All pass.

### Minors M1–M6 (all fixed with tests)

- M1: `_parse_delay` rejects NaN/±inf with `delay_non_finite` (None,
  never zero); finite zero/negative values preserved.
- M2: `apply_observation` folds state through `apply_train_status`:
  UNKNOWN cannot downgrade known state, terminal states sticky, delay
  fold matches the lifecycle machine. Direct-`apply_observation`
  regression tests added.
- M3: `Journey.__post_init__` stores UTC-normalized datetimes; tested
  with a +05:30 offset asserting the identical UTC instant.
- M4: `local_to_utc` strictly validates day offset (positive int, no
  bools), HH:MM shape and 00–23/00–59 ranges, date type and zone name;
  no silent coercion. IST and overnight behavior preserved.
- M5: `ReplayFixtureStore.load` confines to the fixture root
  (realpath): absolute paths, `..` traversal, symlink escapes,
  directories and missing files refused; provenance check intact.
- M6: corridor test derives `order_ok` from route checks
  (`validate_transfer_stop` + `stop_order_ok` on independently built
  12243/12639 snapshots) and `buffer_ok` from `validate_connection`
  (52-minute slack + usable buffer); new tests cover invalid-order,
  insufficient-buffer and non-halting-transfer rejections. The 52-minute
  evidence constant is unchanged.

### Regression evidence

- `python3 -B -m unittest discover -s tests` → `Ran 198 tests ... OK`
  (41 Phase 1 probe tests unmodified + 157 Phase 2; net +48 over the
  original 150, including the rewritten quota file).
- `ast.parse` clean over `crossover/`, `tests/`, `tools/` (24 files).
- Security scans: no network/cloud/credential imports in `crossover/`;
  banned-substring scan clean; probe redirect refusal intact (41/41).
- Secret scan: only pre-existing Phase 1 test references to the env var
  name with a fake value; no key material anywhere.
- Ledger: 16 lines (header + attempts 1–15), hash unchanged,
  `git diff` empty under `docs/phase-1/`; all probe JSON blobs and all
  frozen specs except the authorized roadmap identical to `d22c65e`.
- Note on counts: the original suite was 150 (41 + 109). This pass
  rewrote `test_quota.py` (27 tests incl. new races), added 11
  monitoring, 9 storage-persistence, 2 normalization, 3 apply, 1 domain,
  4 timetable, 5 fixture-path and 3 engine tests while updating 2 tests
  to corrected APIs, for a final 198. No test was weakened to pass:
  API changes (structured fan-out result, strict timetable validation,
  lifecycle-guarded apply) are the specified fixes, and updated tests
  assert the corrected semantics.

### Remaining limitations (unchanged, still explicit)

Exception coverage, station-board and delay-history endpoints,
Jolarpettai lookup, edge enums, quota-reset date and retention/ML
rights remain UNVERIFIED/default-deny per §§2/7 and `limitations.md`.
External gates A (usage-period reset date), B (permitted history
source) and C (exception verification) are still open.

### Final technical verdict

**TECHNICAL PASS WITH EXTERNAL BLOCKERS** — all three blockers and all
six minors are fixed and regression-tested (198/198 offline). Phase 2
remains externally blocked on gates A–C and is not fully closed. No
Phase 3 work started.
