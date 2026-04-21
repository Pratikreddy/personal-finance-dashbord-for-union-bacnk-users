# API

Base URL: `http://<host>:8071`

## Auth
- `POST /auth/register`
- `POST /auth/login`
- `GET /auth/me`

## Extraction
- `POST /extract`
- `POST /addnewdata`
- `POST /reload`

## Data
- `GET /statements`
- `GET /statements/{id}`
- `GET /transactions`
- `POST /labels/rules`
- `GET /labels/rules`
- `POST /labels/txns`
- `GET /labels/txns`
- `POST /aliases/counterparties`
- `POST /aliases/counterparties/bulk`
- `GET /aliases/counterparties`
- `POST /buckets`
- `GET /buckets`
- `POST /entities`
- `GET /entities`
- `GET /pages`
- `GET /alerts`
- `GET /analytics/monthly`
- `GET /analytics/charts`
- `GET /analytics/flow`
- `GET /analytics/txn_types`
- `GET /analytics/counterparties`
- `GET /analytics/counterparty/series`
- `GET /analytics/counterparty_alias_candidates`
- `GET /analytics/statement_metrics`
- `GET /analytics/extraction`

All routes require `Authorization: Bearer <token>` except `/auth/*` and `/health`.
