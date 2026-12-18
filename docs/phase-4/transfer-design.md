# Phase 4 — Transfer-Time Distribution Design

`crossover/transfer.py` (`TRANSFER_PROFILE_V1`).

## Family and formulas

LogNormal (`transfer_distribution_family = LOGNORMAL`), per the frozen
spec. Arithmetic mean `m > 0` and std `s > 0` (seconds) convert to
log-space by:

- `sigma_log^2 = ln(1 + (s/m)^2)`
- `mu_log = ln(m) - sigma_log^2 / 2`

Sampling uses the exact inverse-CDF `exp(mu_log + sigma_log * Φ⁻¹(u))`
for `u` in `[0, 1)`; `u == 0` yields exactly `0.0` (excluded downstream
as `NON_POSITIVE_TRANSFER`). Both parameters and the arithmetic summary
are persisted on every distribution.

## Inputs

`TransferInputs`: `station_code` (required), `familiarity` (one of
`REGULAR`, `OCCASIONAL`, `FIRST_TIME` — exact frozen enum), boolean
`extra_time_required`, optional `arrival_platform`/`departure_platform`.

Platform path classification:

- `SAME_PLATFORM` — both known and equal (case-insensitive).
- `CROSS_PLATFORM` — both known and different.
- `UNKNOWN_PLATFORM` — either side missing; carries the explicit
  `unknown_platform_widened` reason. Unknown platforms are never
  treated as the same platform.

## Parameter table (configuration assumptions, not measurements)

Arithmetic (mean s, std s) per (platform case, familiarity):

| | REGULAR | OCCASIONAL | FIRST_TIME |
|---|---|---|---|
| SAME | 240, 90 | 330, 120 | 450, 150 |
| CROSS | 360, 150 | 480, 180 | 600, 210 |
| UNKNOWN | 360, 240 | 480, 270 | 600, 300 |

Changed platforms widen sigma over same-platform; unknown platforms
widen it most. No platform walking times, station layouts or measured
dwell data exist in this project — every entry is an explicit
assumption, recorded in `assumptions` with the config version.

## Extra-time toggle

Applied exactly as a boolean: when true, the arithmetic mean increases
by `EXTRA_TIME_MEAN_SECONDS = 300` (5 minutes); sigma is unchanged.
The frozen spec defines no minute value, so this default is explicit,
configurable (`extra_time_mean_seconds` parameter) and recorded on the
output (e.g. `extra_time_required_adds_300s`). Non-boolean toggles and
negative/non-finite increments are rejected.

## Lineage and confidence

Every distribution carries `config_version`, platform case, familiarity,
extra-time flag, the assumption list, provenance `ESTIMATED` and
`degraded=True`. Until measured station parameters exist (Phase 6),
transfer output cannot support HIGH overall confidence. Invalid
familiarity, empty station or non-positive moments fail closed with
`TransferError`; the risk engine maps that to an unavailable result.
