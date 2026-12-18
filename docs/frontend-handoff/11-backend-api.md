# K. Backend API Integration (deployed application)

The local in-process contract (`04-contracts.md`) is unchanged for
offline work. The deployed backend exposes the same semantics over
HTTPS; this document is the callable contract.

## Base URL and auth

- Base URL: the deployed `ApiUrl` stack output (HTTP API + Cognito
  JWT authorizer). There is no deployed URL yet — see status below.
- Every `/v1` call sends `Authorization: Bearer <Cognito IdToken>`;
  the token's `sub` owns the journeys it creates. Foreign journey
  ids return 404 (never 403, to avoid leaking existence).
- Demo onboarding: create a Cognito user in the deployed pool and
  authenticate with `initiate-auth`; see `docs/api/curl-examples.md`.

## Routes

`POST /v1/journeys` (201 registered / 409 duplicate / 422 invalid
route — INVALID journeys never monitor), `GET
/v1/journeys/{id}`, `DELETE /v1/journeys/{id}` (→ CANCELLED; 409
when terminal), `GET /v1/journeys/{id}/events` (events + complete
groups), `POST /v1/journeys/{id}/outcome` (201 / 409 duplicate),
`GET /health` (no auth).

## Response stability

Field names, enums, nullability, reason codes, and the
NOT_CALIBRATED + zero-miss-bound rules are exactly those in
`04-contracts.md` and `05-provenance-display.md`. The API never
returns internal Python objects; timestamps are ISO-8601 UTC.

## Notifications

Alert state is instant in `GET` responses. Push/email arrives via
SNS only where the owner has confirmed a subscription; the app
renders one message per complete group and records claim/ack, so a
duplicate response render is always safe.

## Status

API implementation, persistence, worker, SAM template, and contract
tests ship in this tree. Deployment is blocked on expired AWS
credentials (see deployment runbook); until the stack exists, build
the UI against the local contract and the curl examples above.
