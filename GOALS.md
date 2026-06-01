# Pro Review Goals

## Current Work

- Import the new PhonePe statement PDFs from Downloads into SQLite without using AI vision extraction.
- Use LiteParse as the local PDF parser for PhonePe statements.
- Keep password candidates local-only through environment/settings, not in committed code/docs.
- Add a simple `group_id` field so records can be grouped first, before richer entity/bucket work.
- Commit code plus extracted SQLite state only.
- Do not add new PDFs, rendered page images, `.env`, WAL/SHM files, logs, virtualenvs, or caches to Git.

## Verification Gate

- For each PhonePe PDF, count transaction-start blocks found by the local parser.
- Count parsed transaction rows inserted or reused by stable transaction reference.
- Report parse gaps before claiming completeness.
- Prefer deterministic local parsing over OpenAI extraction whenever selectable statement text exists.

## Out Of Scope For This Pass

- No broad UI redesign.
- No new AI extraction flow for PhonePe.
- No public README rewrite with private financial details.
- No uploading new raw PDFs or page images.
