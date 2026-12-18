# Phase 5 — Next-Service Alternatives

Deterministic timetable selection over caller-supplied candidates.
The engine never invents a train, time, platform, or probability.

## Ready time

`conservative_ready_at` = scheduled Train 1 arrival + `max(mean +
2σ, 0)` + transfer P90. Mean-only and sigma-only inputs are
handled; non-finite inputs are rejected, never defaulted.

## Selection

- Candidates filter on transfer station and destination; a service
  is feasible only when its departure is strictly after ready time
  plus the boarding cutoff. Timezones and midnight rollover compare
  on instants.
- Earliest feasible service is PRIMARY; the next later one is the
  optional SAFER alternative, ranked by departure and buffer.
- Feasibility basis is `TIMETABLE_ONLY` unless a candidate carries
  its own validated delay evidence (recorded as metadata, never
  converted into a P(make)).
- No candidate or no feasible candidate returns an explicit
  no-alternative result with reasons.

## Use

Alternatives attach to ACT_NOW and MISSED presentations when the
caller supplies candidates and a destination; otherwise the
passenger message omits them rather than guessing. Route and
stopping-pattern correctness remains the timetable caller's
responsibility and is stated as such.

## Unknown inputs and duplicates

- A missing Train 1 delay mean or sigma never defaults to zero: no
  late-side ready time can be formed, so the result is explicitly
  unavailable (`train1_delay_unknown_for_ready_time`) instead of a
  falsely feasible candidate. A missing transfer P90 falls back to
  the versioned configured P90, which is the documented conservative
  assumption.
- Candidates are deduplicated by train run after a stable
  departure-time sort: one run departs once, so repeats are data
  errors and never a second distinct service
  (`duplicate_candidates_ignored`).
