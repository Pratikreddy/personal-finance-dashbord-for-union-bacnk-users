# Data Model (SQLite)

Tables:
- users
- accounts
- statements
- pages
- transactions
- txn_labels
- label_rules
- analysis_buckets
- counterparty_entities
- counterparty_aliases
- schema_profiles
- alerts
- vector_chunks

Core normalized transaction fields:
- txn_date, value_date, description
- debit, credit, balance, currency, ref
- source_page, source_row_idx
- raw (extra fields)
- extraction metadata

Statements also store `statement_meta` as JSON (header info like period dates, balances).
Statements also store `storage_relpath` so physical PDFs can live under `input/<user>/<year>/<period>/`.
Transaction labels live in `txn_labels` (manual) and `label_rules` (pattern-based).
Counterparty aliases live in `counterparty_aliases`, but reusable analysis now resolves through `counterparty_entities` and `analysis_buckets`.
