# ADR-003: Data provenance, retention and provider terms

- Status: **Accepted; storage/ML permission is a Phase 1 blocker**
- Date: 2026-12-17

## Context

The blueprint describes RailRadar as an independent, crowd-sourced provider and notes that its terms may restrict resale, bulk redistribution and competing data services. Live position coverage can be sparse. Historical training also requires per-run observations, not only aggregated station profiles.

## Decision

- Every displayed/retained value records source, observation time, fetch time, provenance and quality.
- The application distinguishes `LIVE`, `ESTIMATED`, `REPLAY` and `SIMULATED`.
- Do not enable long-term raw-payload retention, redistribution or ML training on provider data until current terms are reviewed and permit the intended use.
- Use synthetic/replay fixtures labelled as such for offline development when live history cannot lawfully be retained.
- If source data is stale and the buffer is thin, abstain with `NOT_SURE`.

## Consequences

- Data ingestion and storage adapters need a retention/consent policy switch.
- The demo must disclose the provider source and dataset size.
- A lack of per-run history may make L3 XGBoost infeasible; L2 is an acceptable complete fallback.
