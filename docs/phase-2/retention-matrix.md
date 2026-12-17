# Phase 2 — Retention Policy Matrix

Centrally enforced by `storage.RetentionPolicy`. Raw provider bodies
(`raw_payload`/`raw_body`/`raw_response` shapes) are refused even where a
capability is allowed.

## Ephemeral vs persistent: the enforced distinction

- **Ephemeral in-memory processing** (`GuardedStore` via `StoreFactory`)
  remains available for offline development and tests, including for
  provider-derived observations. It is process-local and never leaves the
  process.
- **Persistent writes** (`DynamoOperationalStore` over an injected client)
  deny provider-derived `TrainRun` state by default. `apply_observation`
  marks a run `provider_derived=True` (sticky) whenever LIVE/ESTIMATED
  provider evidence is folded in; the Dynamo adapter checks the flag on the
  object itself, so no caller can bypass the policy by skipping a factory
  or passing a flag. Provider-derived persistence additionally requires an
  explicit `ProviderDataGrant` (identity, issuer, timestamp, covering
  scope, unexpired). **No valid grant exists in this repository and none
  was created in this phase** — every persistent provider write is
  therefore denied, and denial happens before the injected client receives
  any request.
- Journeys and non-provider operational facts are user-originated
  operational data and persist under the ordinary `operational_state`
  capability. Normalized items carry only fixed-schema fields; raw-body
  shapes are refused on both adapters.

| Capability | Default | Notes |
|---|---|---|
| In-memory ephemeral processing of sanitized observations | Allowed | Normalized fields only; process-local |
| Non-provider/user-originated operational state | Allowed | Current facts, no raw bodies |
| Provider-derived persistent operational state | **Disabled** | Requires explicit grant; none exists |
| Provider operational cache | **Disabled** | Cache window unresolved; explicit permission required |
| Long-term provider history | **Disabled** | Needs retention grant or approved alternative source |
| S3 archival | **Disabled** | Guarded by approved-data policy; no default enables it |
| Provider-derived ML datasets | **Disabled** | |
| ML training using provider data | **Disabled** | |
| Exception-triggered hard facts | **Disabled** | Pending source verification (`provider.ExceptionCapabilityGate`) |

Tests prove each denied capability raises `PolicyDenied`, that raw bodies
are refused even under an allowed capability, that provider-derived runs
are denied on the persistent adapter before any client call (including
with malformed/expired grants and with no grant at all), and that
DynamoDB-shaped writes carry only normalized fields. `ReplayFixtureStore`
serves only fixtures explicitly marked REPLAY/SIMULATED/SYNTHETIC and
confines every load to its fixture root (absolute paths, `..` traversal,
symlink escapes, directories and missing files are refused).
