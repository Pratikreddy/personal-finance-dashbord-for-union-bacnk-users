from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st

from backend.settings import ARTIFACT_ROOT
from components.api_client import statements, statement, request
from components.local_mode import ensure_local_mode
from components.tables import render_table
from components.styles import apply_styles

apply_styles()
ensure_local_mode()

st.title("Extraction Viewer")

try:
    stmt_list = statements(st.session_state.token)
except Exception as exc:
    st.error(str(exc))
    st.stop()

if not stmt_list:
    st.info("No statements yet.")
    st.stop()

def _parse_date(value: str | None):
    if not value:
        return None
    try:
        return datetime.fromisoformat(value[:10]).date()
    except ValueError:
        return None


def _statement_label(row):
    meta = row.get("statement_meta") or {}
    start = _parse_date(meta.get("statement_period_start")) or _parse_date(row.get("earliest_date"))
    end = _parse_date(meta.get("statement_period_end")) or _parse_date(row.get("latest_date"))
    if not start and not end:
        return row.get("filename")
    start = start or end
    end = end or start
    if start.strftime("%Y-%m") == end.strftime("%Y-%m"):
        return start.strftime("%B %Y")
    return f"{start.strftime('%b %Y')} -> {end.strftime('%b %Y')}"


def _tool_label(value: str | None) -> str:
    labels = {
        "openai": "OpenAI extraction",
        "liteparse_v2": "LiteParse v2",
    }
    return labels.get(value or "", value or "Unknown")


stmt_options = {
    f"{_statement_label(s)} | {_tool_label(s.get('extraction_tool') or 'openai')} | {s.get('filename')}": s.get("statement_id")
    for s in stmt_list
}
selected = st.selectbox("Statement", list(stmt_options.keys()))
statement_id = stmt_options[selected]

try:
    stmt = statement(st.session_state.token, statement_id)
except Exception as exc:
    stmt = {}
    st.warning(str(exc))

meta = stmt.get("statement_meta") or {}
st.caption(
    f"Extraction tool: {_tool_label(stmt.get('extraction_tool') or meta.get('extraction_tool') or 'openai')} | "
    f"Source kind: {stmt.get('source_kind') or meta.get('source_kind') or 'unionbank'} | "
    f"Group: {stmt.get('group_id') or 'default'}"
)
if meta:
    st.subheader("Statement Meta")
    st.json(meta)
    if meta.get("_llm_meta"):
        st.caption("Metadata extraction timing/cost")
        st.json(meta.get("_llm_meta"))
else:
    st.caption("No statement metadata found.")

pages = request("GET", "/pages", st.session_state.token, params={"statement_id": statement_id})
if not pages:
    st.info("No pages found.")
    st.stop()

page_numbers = [p.get("page_no") for p in pages]
page_no = st.selectbox("Page", page_numbers)
page = next((p for p in pages if p.get("page_no") == page_no), None)

if not page:
    st.stop()

col1, col2 = st.columns([1, 1])

with col1:
    image_path = page.get("image_path")
    image_file = Path(image_path) if image_path else None
    if image_file and not image_file.exists():
        image_file = ARTIFACT_ROOT / statement_id / image_file.name
    if image_file and not image_file.exists():
        matches = list((ARTIFACT_ROOT).rglob(image_file.name))
        if matches:
            image_file = matches[0]
    if image_file and image_file.exists():
        st.image(str(image_file), caption=f"Page {page_no}")
    else:
        st.warning("Image not found")

with col2:
    raw = page.get("raw_json") or {}
    st.subheader("Raw JSON")
    st.text_area(
        "raw_json",
        value=json.dumps(raw, indent=2),
        height=420,
        label_visibility="collapsed",
    )
    llm_meta = page.get("llm_meta") or {}
    if llm_meta:
        st.subheader("LLM Metrics")
        st.json(llm_meta)
    rows = raw.get("rows") or []
    if rows:
        df = pd.DataFrame(rows)
        st.subheader("Rows")
        render_table(df)
