# Union Bank Statement Extractor (PDF→Images→LLM) + Analytics + Chatbot Index — MEGA BUILD PLAN
> Ports: **API = 8071**, **Streamlit UI = 8072**  
> Core idea: **LlamaIndex only for extraction**, everything else “plain Python” (FastAPI, SQLite, analytics).  
> Multi-tenant: works for **any Union Bank customer** (user accounts + per-user data partitions).

---

## 0) What you’re building (one sentence)
A service where a logged-in user points to a folder of **password-protected Union Bank statements**, the system **unlocks + renders pages to images**, uses **LlamaIndex multimodal extraction** to get structured transactions, runs **quality checks** (missing months, unexpected columns, gaps), stores **raw + normalized** data in **SQLite** (with JSON fields where needed), shows **sleek dashboards** in Streamlit, and **indexes** the data for a later **LangGraph chatbot**.

---

## 1) Hard requirements you gave (do not violate)
1. **PDFs live in a folder path** you specify (server-side).  
2. **Password-protected PDFs**: UI must ask password (never store password).  
3. Two-layer architecture:
   - **FastAPI backend** (port 8071) = extraction + storage + analytics + indexing
   - **Streamlit frontend** (port 8072) = login/register + dashboards + extraction viewer  
4. DB is **SQLite** (schema-light with JSON fields for variability).  
5. Must detect and show:
   - earliest transaction date → latest transaction date
   - missing months between them
   - column/table differences across PDFs (alert if some doc has “more/less” columns/rows)
6. Make it “indexed as possible” for a future chatbot.
7. Use **one OpenAI API key** (server env var) for both extraction + chatbot.
8. LangChain deprecations are annoying → prefer **LangGraph** for chatbot orchestration.

---

## 1.1) Build workflow (must follow)
For every change set:
1) Update `plan.md` with scope and steps  
2) Build/implement  
3) Test  
4) Log in `CHANGELOG.md`  
5) Add/extend automated end-to-end unittest  

---

## 1.2) Current iteration scope
- Remove overlapping statements (archive PDFs; keep monthly statements as source of truth).
- Remove true duplicate statements (same filename + same date range).
- Improve dashboard UX: single full-width chart; missing months as gaps.
- Improve Extraction Viewer UX: scrollable raw JSON; show per-page LLM metrics.
- Add labeling foundations for transaction categories and counterparties.
- Fix DataFrame handling in table renderer for Extraction Viewer.
- Add transaction-type metrics, label suggestions, and a date-range slider in Data Explorer.
- Add API-driven metrics for txn types, top creditors/debtors, and per-statement costs.
- Add counterparty aliasing to track the same entity across changing IDs.
- Add daily/weekly/monthly rollups for dashboards via API.
- Add fine-tuning price fields to env for cost tracking.
- Reconcile stale processing statements on startup instead of leaving them stuck forever.
- Move completed PDFs into user/year/period folders and persist the relative storage path.
- Add reusable entity+buckets for counterparty tagging and downstream analysis.

---

## 1.3) Level plan (deep research)
1) Analyze current data to validate counterparty extraction, alias clustering, and top creditors/debtors.
2) Implement API endpoints for metrics, suggestions, and per-statement summaries (no UI-side DB logic).
3) Update UI to consume API-only metrics and enable one-click labeling from suggestions.
4) Add tests for new endpoints + cost aggregation; update docs.

---

## 2) “Most recent” library versions to pin (Jan 2026)
Pin these in `requirements.txt` so your agent builds consistently:

### Core
- `openai==2.15.0`  *(official OpenAI Python SDK, released Jan 9, 2026)*
- `llama-index==0.14.13`  *(released Jan 21, 2026)*
- `llama-index-core==0.14.13`  *(released Jan 21, 2026)*
- `llama-index-llms-openai==0.6.13`  *(released Jan 13, 2026)*

### Backend
- `fastapi>=0.110` (or latest compatible)
- `uvicorn[standard]>=0.27`
- `pydantic>=2.6`
- `pymongo>=4.6`
- `python-multipart>=0.0.9` (file upload, if you support it)
- `python-jose[cryptography]>=3.3` (JWT auth) OR `pyjwt>=2.8`
- `passlib[bcrypt]>=1.7.4`
- `pypdf>=4.0` (decrypt)
- `PyMuPDF>=1.24` (render PDF→images fast)

### UI (Streamlit)
- `streamlit>=1.53.0`  *(Streamlit release notes show 1.53.0 as latest in Jan 2026)*
- `st-aggrid>=1.0.5` (sleek tables / spreadsheets)
- **Charts:** `streamlit-echarts5` (Apache ECharts v5 in Streamlit; modern look)

### Chatbot orchestration
- `langgraph==1.0.7` *(released Jan 22, 2026)*
- `langchain-openai==1.1.7` *(uploaded Jan 7, 2026)*

> If you want fewer moving parts, you can do chatbot with **OpenAI SDK directly** and skip `langchain-openai`, but LangGraph examples often assume it.

---

## 3) Repo layout (copy this exactly)
```
unionbank_service/
  README.md
  plan.md   # (this file)
  .env.example
  requirements.txt

  backend/
    app.py                 # FastAPI entry
    settings.py            # env + constants
    auth/
      models.py            # User model + password hash helpers
      routes.py            # /auth/register /auth/login
      jwt.py               # create/verify token
    db/
      sqlite.py            # SQLite client + init + indexes
      schemas.py           # Pydantic models for storage
    extraction/
      pdf_unlock.py        # pypdf decrypt → bytes
      pdf_render.py        # PyMuPDF render → pngs
      llama_extract.py     # LlamaIndex multimodal structured extraction
      postprocess.py       # merge pages → normalize columns → dedupe sort
      quality_checks.py    # missing months, gaps, anomalies
    analytics/
      build_views.py       # compute monthly summaries, balances, trends
      charts_data.py       # produce chart-ready JSON for UI
    indexing/
      build_index.py       # build vector index + metadata
      retrieve.py          # DB + vector retrieval helpers (for chatbot)
    api/
      routes_extract.py    # /extract /addnewdata /reload
      routes_data.py       # /accounts /statements /transactions etc.
    utils/
      hashing.py           # sha256 doc hash, stable row hash
      logging.py           # structured logs
      timers.py            # timings per stage

  ui/
    streamlit_app.py       # Streamlit entry (port 8072)
    pages/
      1_Login.py
      2_Extract.py
      3_Extraction_Viewer.py
      4_Dashboards.py
      5_Data_Explorer.py
      6_Settings.py
    components/
      api_client.py        # calls FastAPI with JWT
      charts.py            # echarts configs
      tables.py            # aggrid configs
      styles.py            # CSS tweaks

  docs/
    api.md                 # endpoint docs (keep updated)
    data_model.md          # canonical fields + union bank profile rules
    prompts.md             # extraction + chatbot prompt templates
```

---

## 4) Data model (SQLite) — “dynamic but not too dynamic”
### Why this design?
Think of it like a **shipping container**:
- Outside shape is fixed (so queries & dashboards stay stable)
- Inside can hold extra fields (so you don’t break when a PDF adds a new column)

### Tables
1. `users`
2. `accounts`
3. `statements` (one per PDF)
4. `pages` (raw per-page extraction)
5. `transactions` (normalized rows)
6. `schema_profiles` (what columns we *expect* for Union Bank + what we observed)
7. `alerts` (missing months, column mismatch, parse anomalies)
8. `vector_chunks` (optional: if using a vector store) OR external vector store

### Canonical (normalized) transaction schema
Store this for every row:
```json
{
  "user_id": "u_...",
  "account_id": "acc_...",
  "statement_id": "st_...",
  "row_hash": "sha256(...)",
  "txn_date": "YYYY-MM-DD",
  "value_date": "YYYY-MM-DD|null",
  "description": "string",
  "debit": 0.0,
  "credit": 0.0,
  "balance": 0.0|null,
  "currency": "INR",
  "ref": "string|null",
  "source_page": 3,
  "source_row_idx": 17,

  "raw": { "ANY_EXTRA_FIELDS_FROM_PDF": "..." },
  "extraction": {
    "model": "your-multimodal-model-name",
    "confidence": 0.0,
    "warnings": ["..."]
  }
}
```

### Schema profile (prevents “too dynamic”)
For Union Bank, you **define an expected column set** (allowing a few optional columns):
```json
{
  "profile_key": "unionbank_statement_v1",
  "required": ["txn_date", "description"],
  "either_one_of": [["debit", "credit"], ["amount"]],
  "optional": ["value_date", "ref", "balance", "branch", "cheque_no"],
  "observed_variants": [
    {"variant_id": "vA", "columns": ["Date","Narration","Debit","Credit","Balance"]},
    {"variant_id": "vB", "columns": ["Txn Date","Value Date","Description","Amount","Cr/Dr","Balance"]}
  ]
}
```
**Rule:** if a PDF’s extracted columns deviate beyond allowed options → create an `alert` + show it in UI.

### Critical indexes (make it “indexed as possible”)
Create these indexes at startup:
- `users`: unique `email` (or username)
- `statements`: unique `(user_id, doc_hash)`
- `transactions`: indexes on `(user_id, account_id, txn_date)` and `row_hash`
- `alerts`: index on `(user_id, severity, created_at)`
- `pages`: index on `(statement_id, page_no)`

---

## 5) Extraction pipeline (the core)
### Pipeline stages
1. **Discover PDFs**: user picks folder path; backend scans PDFs only under `DATA_ROOT`.  
2. **Password unlock**: UI collects password; backend decrypts in-memory.  
3. **Render to images**: convert each page to PNG (150–200 DPI).  
4. **Template detect** (first 1–2 pages): decide UnionBank variant (vA/vB).  
5. **Page extraction**: LlamaIndex multimodal structured extraction per page (or 2 pages/batch).  
6. **Merge**: combine all extracted rows; normalize columns; parse dates/money.  
7. **Quality checks**: missing months, gaps, duplicates, inconsistent columns.  
8. **Persist**:
   - `statements` row
   - `pages` (raw JSON + page image path)
   - `transactions` (normalized rows)
   - `alerts`
9. **Build analytics views**: monthly aggregates, debits/credits, trends.  
10. **Index for chatbot**: build vector chunks from transactions + derived summaries.

### Password-protected PDF handling (unlock)
Use `pypdf`’s decrypt flow:
- Attempt decrypt with password
- If fail → return error (UI shows “wrong password”)

### Render PDF pages to images
Use PyMuPDF (`fitz`) because it’s fast and consistent.

---

## 6) LlamaIndex extraction (ONLY for extraction) — most important code skeleton
Below is a **copy-paste start** your agent can build into `backend/extraction/llama_extract.py`.

### A) Pydantic output schema (keep tight)
```python
from __future__ import annotations
from typing import List, Optional
from pydantic import BaseModel, Field

class TxnRow(BaseModel):
    txn_date: str = Field(..., description="YYYY-MM-DD")
    value_date: Optional[str] = Field(None, description="YYYY-MM-DD or null")
    description: str
    debit: Optional[float] = None
    credit: Optional[float] = None
    balance: Optional[float] = None
    ref: Optional[str] = None

class PageExtract(BaseModel):
    page_no: int
    columns: List[str]
    rows: List[TxnRow]
    warnings: List[str] = []
```

### B) LlamaIndex multimodal structured extraction (program)
```python
from llama_index.program.openai import MultiModalLLMCompletionProgram
from llama_index.llms.openai import OpenAIMultiModal
from llama_index.core.prompts import PromptTemplate

EXTRACT_PROMPT = PromptTemplate(
    "You are extracting a Union Bank statement transaction table.\n"
    "Return JSON matching the PageExtract schema.\n"
    "Rules:\n"
    "- Use YYYY-MM-DD dates for txn_date/value_date.\n"
    "- Debit and credit must be numbers (no commas), null if missing.\n"
    "- If the PDF uses Amount + Dr/Cr, map it into debit/credit accordingly.\n"
    "- Preserve original column names in columns.\n"
    "- If a row looks like a header/footer, skip it.\n"
    "- If columns are missing/unexpected, add a warning.\n"
    "Now extract transactions from this page image."
)

def build_mm_program() -> MultiModalLLMCompletionProgram:
    mm_llm = OpenAIMultiModal(model="YOUR_MULTIMODAL_MODEL")
    return MultiModalLLMCompletionProgram.from_defaults(
        output_cls=PageExtract,
        prompt_template_str=EXTRACT_PROMPT.template,
        multi_modal_llm=mm_llm,
        verbose=False,
    )
```
> Your agent must decide the actual model string (based on what you’re allowed to use). The rest stays stable.

### C) Batch strategy (cost control)
- If page images are small, try **2 pages per call** (concat images list) and return 2 `PageExtract`s.
- If too big, do 1 page per call.
- Always store `tokens_used` (from OpenAI response, if available) into page metadata.

---

## 7) Quality checks & alerts (Union Bank-specific)
These run **before inserting** into `transactions`.

### Check 1 — Missing months
Algorithm:
1. find earliest txn_date, latest txn_date
2. generate all months between (inclusive)
3. compare with months present in extracted rows
4. missing months → create `alerts` document
5. UI: show red badge “Missing months: 2023-07, 2023-11 …”

### Check 2 — Column mismatch / variant drift
1. Compute `columns_signature = sha1("|".join(columns_normalized))`
2. Compare with `schema_profiles.allowed_signatures`
3. If not in allowed → `alert` with “unexpected columns”

### Check 3 — Suspicious row counts per page
If page N expected 25–35 rows (learned from previous PDFs) but extracted only 3 → alert “under-extracted”

### Check 4 — Duplicate detection
Row hash should be stable:
`row_hash = sha256(user_id + account_id + txn_date + description + debit + credit + balance)`  
If duplicate row_hash appears in same statement → skip insert + note warning.

### Check 5 — Date parsing sanity
If more than X% rows fail date parsing → fail extraction (don’t insert) and show “needs manual review”

---

## 8) Backend API design (FastAPI on 8071)
### Auth
- `POST /auth/register`
- `POST /auth/login`
- `GET /auth/me`

Use JWT (Bearer token). Streamlit stores token in `st.session_state`.

### Extraction routes (as you asked)
- `POST /extract`
  - body: `{ "folder_path": "...", "password": "...", "account_hint": "...optional..." }`
  - scans PDFs under folder, extracts all (or subset), returns job summary + ids

- `POST /addnewdata`
  - same as /extract but **skips** PDFs whose `(user_id, doc_hash)` already exist

- `POST /reload`
  - recompute analytics views + rebuild chatbot index for the user/account

### Data routes (needed for dashboards)
- `GET /statements`
- `GET /statements/{id}`
- `GET /transactions?account_id=...&from=...&to=...`
- `GET /alerts?severity=...`
- `GET /analytics/monthly?account_id=...` (returns chart-ready JSON)

> Keep response schemas stable so Streamlit is simple.

---

## 9) Streamlit UI (port 8072) — only sidebar navigation
### Sidebar nav
Use sidebar only for navigation:
- Login
- Extract
- Extraction Viewer
- Dashboards
- Data Explorer
- Settings

### Page: Login/Register
- simple form
- calls `/auth/register` or `/auth/login`
- stores token in session_state

### Page: Extract
- Input: folder path (must be within DATA_ROOT), list PDFs found
- Password prompt (one password for all; allow per-file override later)
- Button: “Extract all” → calls `/extract`
- Button: “Add only new PDFs” → calls `/addnewdata`
- shows progress using returned job summary

### Page: Extraction Viewer (this is your “see what LLM extracted”)
Two-pane layout:
- Left: page image (PNG) with page selector
- Right: extracted JSON + parsed table rows (AgGrid)
- Show **warnings** on that page (under-extraction, column mismatch, etc.)
Store and display:
- `pages.raw_json`
- `pages.image_path`
- `pages.llm_meta` (tokens/cost/time)

### Page: Dashboards (sleek charts, not default Streamlit)
Use **ECharts** (via `streamlit-echarts5`) to avoid “basic streamlit graphs”.
Dashboards to implement:
1. **Monthly Debit vs Credit**
2. **Monthly Net Flow**
3. **Balance trend over time**
4. **Top merchants / narrations** (grouped)
5. **Alerts widget** (missing months, column drift)

### Page: Data Explorer
- filter by date range
- show transactions in AgGrid
- export CSV button

### Page: Settings
- choose “active account”
- show current schema profile + allowed columns
- run “Rebuild index” → calls `/reload`

---

## 10) Storage of artifacts (raw + images) — best practice
Store like this:
- Filesystem (fast, cheap) for images:
  - `data/artifacts/{user_id}/{statement_id}/page_0001.png`
- SQLite stores only paths + hashes + extracted JSON

Why: Mongo GridFS works, but filesystem is simpler + faster for UI preview.

---

## 11) Indexing for chatbot (prepare now, use later)
### What to index (two layers)
1. **Atomic transaction chunks**  
   Each transaction row becomes a chunk text like:
   `"2024-08-15 | Debit 1200 INR | AMAZON PAY | Balance 56000 | Ref ..."`
2. **Monthly summary chunks**  
   `"2024-08 summary: total_debit=..., total_credit=..., top_merchants=..."`

Store:
- `chunk_id`, `user_id`, `account_id`, `text`, `metadata`, `embedding`

### Vector store options
- **Option A (simplest local):** FAISS on disk per user/account
- **Option B (service-ready):** Qdrant (docker) and store vectors there
- **Option C (if using Mongo Atlas):** Atlas Vector Search in Mongo itself

> Your agent should pick one and implement cleanly. Qdrant is a good middle ground.

---

## 12) LangGraph chatbot (later) — design it now so you don’t rewrite
### Principle
LangGraph orchestrates tools. Tools hit:
- SQLite (structured queries)
- Vector retrieval (semantic search over transaction summaries)

### User-specific schema prompt (must be supplied)
When a user starts chat, generate a prompt from `schema_profiles` + the account:
```text
You are a financial statement assistant for Union Bank.
Data fields available:
- txn_date (YYYY-MM-DD)
- value_date (optional)
- description
- debit
- credit
- balance (optional)
- ref (optional)
There may be extra raw fields per row; ask the tool for them when needed.
If user asks for monthly gaps, run MissingMonths tool.
Always cite month ranges using earliest_date and latest_date from analytics.
```
This prompt is dynamic per user/account but uses the stable canonical field list.

### Tools to implement (LangGraph nodes)
- `search_transactions(filters)` → DB query
- `get_monthly_summary(month)` → precomputed analytics
- `vector_search(query)` → semantic hits
- `get_alerts()` → missing months / column drift
- `get_statement_pages(statement_id, page_no)` → show raw extraction evidence

---

## 13) Operational workflow (how you run it)
### .env.example
```
OPENAI_API_KEY=sk-...
SQLITE_PATH=/absolute/path/to/app.db
DATA_ROOT=/absolute/path/to/unionbank_pdfs
ARTIFACT_ROOT=/absolute/path/to/artifacts

API_HOST=0.0.0.0
API_PORT=8071

UI_HOST=0.0.0.0
UI_PORT=8072

JWT_SECRET=change_me
JWT_EXP_MINUTES=1440
```

### Run commands
Backend:
```
cd unionbank_service/backend
uvicorn app:app --host 0.0.0.0 --port 8071 --reload
```

UI:
```
cd unionbank_service/ui
streamlit run streamlit_app.py --server.port 8072 --server.address 0.0.0.0
```

---

## 14) Acceptance checklist (what “done” means)
1. User can register/login (JWT works; UI stores token).  
2. UI lists PDFs under a folder, asks password.  
3. `/extract` extracts:
   - page images stored
   - raw JSON stored
   - normalized transactions stored
4. Dashboards load from API without recomputing every time.  
5. “Extraction Viewer” can show page image + exact extracted JSON + rows.  
6. Missing months alert works and shows earliest/latest range.  
7. Column drift alert triggers on a “weird” PDF.  
8. `/addnewdata` skips duplicates by doc_hash.  
9. `/reload` rebuilds analytics + vector index.  

---

## 15) Sources (URLs in code block so your agent can copy-paste)
```text
LlamaIndex latest (0.14.13): https://pypi.org/project/llama-index/
LlamaIndex OpenAI LLM integration (0.6.13): https://pypi.org/project/llama-index-llms-openai/

LangGraph latest (1.0.7): https://pypi.org/project/langgraph/
langchain-openai (1.1.7): https://pypi.org/project/langchain-openai/

OpenAI Python SDK latest (2.15.0): https://pypi.org/project/openai/

Streamlit release notes (latest listed 1.53.0): https://docs.streamlit.io/develop/quick-reference/release-notes
st-aggrid: https://pypi.org/project/st-aggrid/
streamlit-echarts5: https://pypi.org/project/streamlit-echarts5/

pypdf decrypt docs: https://pypdf.readthedocs.io/
PyMuPDF docs: https://pymupdf.readthedocs.io/

OpenAI multimodal image inputs (Python examples): https://platform.openai.com/docs/guides/vision
```

---

## 16) Tiny note on “llamandex”
If you meant **LlamaIndex**, yes: it uses your OpenAI key for the OpenAI-backed LLM integrations.  
If you meant something else spelled “llamandex”, treat it as unknown until you confirm the package name.
