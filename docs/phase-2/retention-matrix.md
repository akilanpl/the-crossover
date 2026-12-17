# Phase 2 — Retention Policy Matrix

Centrally enforced by `storage.RetentionPolicy`; every write path crosses a
`GuardedStore` check, and raw provider bodies (`raw_payload`/`raw_body`/
`raw_response` shapes) are refused even where a capability is allowed.
Stores are immutable facades built only by `StoreFactory`, so application
code cannot accidentally obtain an unguarded repository.

| Capability | Default | Notes |
|---|---|---|
| In-memory ephemeral processing of sanitized observations | Allowed | Normalized fields only |
| Normalized operational state (runs, journeys, observations, quota) | Allowed | Current facts, no raw bodies |
| Provider operational cache | **Disabled** | Cache window unresolved; explicit permission required |
| Long-term provider history | **Disabled** | Needs retention grant or approved alternative source |
| S3 archival | **Disabled** | Guarded by approved-data policy; no default enables it |
| Provider-derived ML datasets | **Disabled** | |
| ML training using provider data | **Disabled** | |
| Exception-triggered hard facts | **Disabled** | Pending source verification (`provider.ExceptionCapabilityGate`) |

Tests prove each denied capability raises `PolicyDenied`, that raw bodies
are refused even under an allowed capability, and that DynamoDB-shaped
writes carry only normalized fields. `ReplayFixtureStore` serves only
fixtures explicitly marked REPLAY/SIMULATED/SYNTHETIC.
