# Pro Review Goals

## Current Work

- Import the new PhonePe statement PDFs from Downloads into SQLite without using AI vision extraction.
- Use LiteParse as the local PDF parser for PhonePe statements.
- Keep password candidates local-only through environment/settings, not in committed code/docs.
- Add a simple `group_id` field so records can be grouped first, before richer entity/bucket work.
- Show extraction tool tags in the UI so OpenAI extraction and LiteParse v2 rows are distinguishable.
- Validate LiteParse v2 one statement at a time against the existing trusted OpenAI extraction corpus before migrating old Union Bank data.
- Commit code plus extracted SQLite state only.
- Do not add new PDFs, rendered page images, `.env`, WAL/SHM files, logs, virtualenvs, or caches to Git.

## Verification Gate

- For each PhonePe PDF, count transaction-start blocks found by the local parser.
- Count parsed transaction rows inserted or reused by stable transaction reference.
- Report parse gaps before claiming completeness.
- Prefer deterministic local parsing over OpenAI extraction whenever selectable statement text exists.
- Union Bank LiteParse migration is gated by the validation harness: row count, core ledger multiset, refs, and descriptions must be reviewed per statement.
- Current harness command: `.venv311/bin/python tools/validate_unionbank_liteparse.py --source-kind unionbank`.

## Out Of Scope For This Pass

- No broad UI redesign.
- No new AI extraction flow for PhonePe.
- No public README rewrite with private financial details.
- No uploading new raw PDFs or page images.
