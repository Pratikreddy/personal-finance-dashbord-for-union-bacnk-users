# Statement Bridge

This repo is now a small local bridge from Union Bank statement PDFs to `Actual Budget`.

It does three things:
- scans statement PDFs under `input/`
- writes normalized audit CSVs under `out/normalized/`
- writes duplicate-safe OFX files under `out/actual/` for manual import into Actual

The old FastAPI/Streamlit app was archived in `archive/legacy_app/`.

## Install
```bash
python3.11 -m venv .venv311
source .venv311/bin/activate
pip install -r requirements.txt
```

## Run
```bash
python -m statement_bridge.cli ingest --input ./input --output ./out --password-prompt
```

## Output
- `out/normalized/<statement>.csv`
- `out/actual/<account>.ofx`
- `out/review/<statement>.json`
- `out/manifest.json`

## Actual Budget
Actual supports manual import of OFX files and recommends OFX/QFX because they carry transaction ids for duplicate handling:
- https://actualbudget.org/docs/transactions/importing/
- https://actualbudget.org/docs/budgeting/rules/

Import the generated `out/actual/<account>.ofx` file into the matching Actual account.
If the source PDFs are encrypted, pass `--password` or `--password-prompt`.
