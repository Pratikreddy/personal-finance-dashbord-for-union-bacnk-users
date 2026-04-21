# Union Bank Statement Extractor

Local, minimal implementation of the plan in `plan.md`.

## Quick start
```bash
python3.11 -m venv .venv311
source .venv311/bin/activate
pip install -r requirements.txt
```

Create `.env` from `.env.example`, set paths (including `SQLITE_PATH`), then run:
```bash
.venv311/bin/python -m uvicorn backend.app:app --host 0.0.0.0 --port 8071 --reload
```

In another shell:
```bash
.venv311/bin/python -m streamlit run ui/streamlit_app.py --server.address 0.0.0.0 --server.port 8072
```

## Notes
- SQLite file lives at `SQLITE_PATH` (default: `data/app.db`).
- PDFs must live under `DATA_ROOT` (default: `input/`).
- Extraction scans folders recursively under `DATA_ROOT` and skips `input/_overlap/`.
- Completed statements are moved to `input/<user_slug>/<YYYY>/<period>/...`.
- Artifacts (images) are written under `ARTIFACT_ROOT` (default: `data/artifacts/`).
- Local extraction defaults come from `.env` via `DEFAULT_ACCOUNT_NUMBER`, `DEFAULT_CUSTOMER_ID`, `DEFAULT_ACCOUNT_HINT`, and `DEFAULT_EXTRA_PASSWORDS`, then can be edited in the UI.
