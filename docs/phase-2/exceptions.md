# Phase 2 — Provider Exception Limitations and Fallbacks

Phase 1 proved that neither live train payload carries an `exceptions` key,
although provider docs show an empty array when no exceptions apply.

## Rules enforced (`provider.py`)

- A missing `exceptions` key means exception coverage is UNAVAILABLE. It is
  never normalized into an empty list implying no exceptions occurred.
- Unknown or unverified status/exception fields stay UNKNOWN/UNAVAILABLE.
- Platform-change detection is poll-diff over ordered observations, never a
  provider flag.
- `arrival` and `departure` delay keys are distinct signals tied to the
  correct route sequence and transfer station; absent values stay None.

## Hard-fact gate

`ExceptionCapabilityGate` defaults to disabled. The exact frozen
vocabulary (10 valid train-role/event pairs) is validated deterministically
and covered by synthetic tests, but any production interpretation raises
`CapabilityDisabled` until verification flips the switch with evidence.

## Fallbacks in force

Cancelled/diverted/short-terminated/skipped-stop handling follows the
frozen v0.8 safe fallbacks: unverified provider fields drive conservative
assumptions (known-bad = reroute, unknown = do-not-know-and-say-so) rather
than silent confirmation. No exception verification is claimed.
