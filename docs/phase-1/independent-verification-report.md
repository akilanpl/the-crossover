# Phase 1 — Independent Verification Report

**Verdict: PASS** (fix-and-retest complete; see §9). The FAIL below was the
original verification outcome; both blockers are now fixed, regressed to
41/41 green, and recorded here. No live quota was spent by any verification
or fix activity.

- Verification commit: `584232a` (`Complete Phase 1 fieldwork ... (15/30)`).
- Workspace: branch `main`, `origin/main` in sync (0/0), tree clean at start.
- History confirmed: `5e8fd5b`, `01793f8`, `34b168b`, `f361c49`, `584232a`.
- Probe 001 record byte-identical; frozen v0.8 specification untouched.
- The API key was never printed, accessed, or needed: every check below uses
  committed evidence and mocked I/O only.

## 1. Test evidence — 41/41 pass after fixes, syntax clean

Original run: 34/34. After both fixes: `Ran 41 tests ... OK`;
`ast.parse` syntax check passes on both source files. Per-check results
(plus 7 new: 6 redirect, 1 planner split):

| Check | Result |
|---|---|
| 30-attempt hard cap enforced | PASS (`test_quota_budget_enforced_before_network`) |
| HTTPS + exact-host validation (incl. userinfo, ports, suffix tricks) | PASS (9 `HostPinningTests`) |
| Bearer built only after host validation | PASS (`do_request` + dedicated no-redirect `_transport`; §2) |
| Reservation→finalization serialized under exclusive lock | PASS (3 `LockingTests`, incl. 3-thread max-in-flight == 1) |
| Malformed ledger rejected without modification | PASS (4 `LedgerValidationTests` + byte-identity assertions) |
| Atomic ledger finalization (temp + `os.replace`) | PASS (`AtomicWriteTests` + inspection, line 261ff) |
| Timeouts/transport errors counted locally, lock released | PASS (3 `TransportErrorTests`) |
| HTTP 429 records returned quota headers | PASS mocked (no live 429 observed) |
| Sanitizer drops unknown/secret fields, keeps allowlisted scalars | PASS + evidence audit (§7) |
| Mocked tests spend no quota | PASS (all network/ledger paths patched to tmp; no `urlopen` of real hosts) |

## 2. Security finding — FIXED: redirect refused at transport (DEFECT-01)

`do_request` calls module-level `urllib.request.urlopen` (line 641) with no
redirect policy. Host pinning (`validate_request_url`, line 627) runs only on
the initial URL. Verified offline with mocked 301/302 responses (scratch
script in `/tmp`, no network): CPython 3.9 `HTTPRedirectHandler` copies **all**
headers except content-length/content-type to the follow-up request, so a
`302 → https://evil.example.com/...` response would receive
`Authorization: Bearer <live key>`. The existing host-pinning tests do not
cover this path. Threat requires a provider-issued cross-host redirect (or
MITM with a valid certificate); likelihood is low but impact is credential
loss, violating the committed "never attach the Bearer key to another host"
contract. **Fix applied:** a dedicated `_transport()` opener
(`tools/railradar_probe.py`) mirrors urlopen defaults except its
`_RefuseRedirect` handler returns None for every redirect, so the error chain
raises HTTPError instead of opening a follow-up request — cross-host and
same-host alike. `do_request` is the sole transport caller; audit confirms no
alternate `urlopen` path remains. A 3xx surfaces as one counted failed attempt
with no second request and no retry. **Tests:** 6 new mocked cases (301/302
cross-host refused with a single pinned-host transport call, same-host 302
refused, refuse-handler unit, protected-transport wiring, redirect counted as
one non-retried attempt). Verified end-to-end with an in-memory stub
transport: the evil hostname is never contacted and no second Request is
built. The original offline finding stands as the pre-fix evidence.

## 3. Quota reconciliation — PASS

15 rows, attempts 1–15 unique, timestamps ordered, 13×`200` + 2×
`REQUEST_FAILED` (attempts 2, 9; both transport timeouts, never retried).
Monthly-remaining runs 499→487 monotonically across successes; limits steady
at 500/30; every success carries a trace ID. Provider counter holds across
failures (493→492 around attempt 9), so no provider spend is claimed without
evidence. 15/30 spent; 15 contingency requests untouched. One disclosed
process deviation: attempt 9 re-requested attempt 8's journey plan for leg
detail after a sanitizer fix — recorded as its own attempt, within budget,
not a hidden retry.

## 4. Connection evidence — PASS (reconstructed from committed records)

Thursday 2026-12-17; both demo trains list Thursday in `runDays`.
Train 1 `12243` (MAS→CBE): MAS dep 07:15, KPD sched arr 08:43 (seq 42),
actual arr 08:56:42 (`delayArrival` 14), platform 1, `observed`.
Train 2 `12639` (MAS→SBC): KPD sched arr 09:33 / dep 09:35 (seq 42),
actual dep 09:52:08 (`delayDeparture` 17), platform 1, `observed`.
Scheduled buffer 52 min; both `running`/real-time with ~1 min freshness
(`lastUpdatedAt` 10:52–10:53 IST). Transfer-station delays are cleanly
distinct from top-level current-location delays (4 and 19). Platform-change
detection is poll-diff only (no flag field exists) — correctly documented.

## 5. Planner evidence limitation — FIXED wording + split summary (DEFECT-02)

`summarize_journey_plan` aggregates `direct[]` **and** `itineraries[]` dicts,
so `itinerary_count: 70` (Probe 008) mixes point-to-point trains with
connecting itineraries; the committed sanitized record retains only 26
entries (19 direct + 7 connecting). The "70 itineraries" phrasing in the
acceptance report, corridor decision, matrix and ledger notes overstates what
is retained and mislabels the mix. The corridor conclusion is unaffected —
the pair is independently verified by Probes 010/011. **Fix applied:**
`summarize_journey_plan()` now returns `{connecting, direct, trains}` and
ledger notes use `connecting=/direct=`; the four doc wordings (acceptance
report ×2, corridor decision, matrix) now state the mixed-entry count with
the retained 19+7 breakdown. Probe records and the ledger row are untouched.

## 6. Gap classification

| Gap | Class |
|---|---|
| DEFECT-01 redirect credential leak | **Fixed + regressed** — redirects refused at transport, 6 mocked tests green |
| DEFECT-02 "70 itineraries" overclaim | **Fixed** — split summary + 4 wording corrections; probe/ledger records untouched |
| Exception coverage (`exceptions` absent; global endpoint unprobed) | Limitation w/ fallback (unmapped = non-hard evidence per spec) + Phase 2 prerequisite; hard-fact handling is unsafe to enable until verified |
| Station board, delay history | Phase 2 prerequisites; spec baselines cover the demo |
| Jolarpettai code, `isLive=false`, `authoritative`, full enums | Documented limitations; non-blocking |
| Billing reset date | Limitation; **Phase 2 entry condition** (needed before quota-managed polling) |
| Retention/ML default-deny | Stands; Phase 2 needs a grant or an approved alternative history source |

## 7. Permissions and Phase 2 readiness — PASS (position verified, entry gated)

Audited all `probe-*.json`: allowlisted scalars only, no raw bodies, no
credentials, no key material. No historical collection, no training data, no
AWS provisioning. Permitted now: ephemeral sanitized field observations and
the quota ledger. Prohibited: raw-payload archival, retention for training,
limit bypass. Unresolved: cache window, derived-delay retention, ML
permission (questions stand). Phase 2 entry conditions: (1) DEFECT-01 fix +
full retest, (2) DEFECT-02 rewording, (3) reset date from dashboard,
(4) retention grant or approved alternative history source,
(5) exception-verification path before enabling hard facts.

## 8. Corrections applied (fix prompt)

- "70 itineraries" reworded in acceptance report §1/§2, corridor decision
  §3 and the matrix planner row; Probe 008 records and ledger notes kept
  byte-identical as historical evidence.
- Runner summary semantics split (`connecting` vs `direct`); redirect
  policy fixed at the transport layer with mocked proof.

## 9. Verdict — PASS

All mandatory gates hold: baseline integrity, 41/41 mocked tests (syntax
clean), quota accounting at 15/30 with contingency intact, corridor/pair
verification on Probes 010/011 (+012–015), field mappings, permission
posture, and both former blockers fixed and regressed without spending
quota. Documented limitations (§6) remain explicitly non-blocking with
frozen-spec fallbacks and Phase 2 entry conditions. Phase 1 is accepted;
no fourth prompt is needed.
