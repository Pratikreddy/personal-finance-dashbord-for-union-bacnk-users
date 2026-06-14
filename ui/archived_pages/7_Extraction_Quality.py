from __future__ import annotations

import pandas as pd
import streamlit as st

from components.api_client import analytics_extraction, statements
from components.local_mode import ensure_local_mode
from components.tables import render_table
from components.styles import apply_styles

apply_styles()
ensure_local_mode()

st.title("Extraction Quality")

try:
    stmt_list = statements(st.session_state.token)
except Exception as exc:
    st.error(str(exc))
    st.stop()

def _tool_label(value: str | None) -> str:
    labels = {
        "openai": "OpenAI extraction",
        "liteparse_v2": "LiteParse v2",
    }
    return labels.get(value or "", value or "Unknown")


options = {"All statements": None}
for s in stmt_list:
    label = f"{_tool_label(s.get('extraction_tool') or 'openai')} | {s.get('filename')} ({s.get('statement_id')})"
    options[label] = s.get("statement_id")

selection = st.selectbox("Statement", list(options.keys()))
statement_id = options[selection]

try:
    rows = analytics_extraction(st.session_state.token, statement_id)
except Exception as exc:
    st.error(str(exc))
    st.stop()

if not rows:
    st.info("No extraction data yet.")
    st.stop()

flat_rows = []
for row in rows:
    meta = row.get("llm_meta") or {}
    flat_rows.append(
        {
            "filename": row.get("filename"),
            "extraction_tool": _tool_label(row.get("extraction_tool") or "openai"),
            "source_kind": row.get("source_kind"),
            "page_no": row.get("page_no"),
            "warnings": row.get("warnings_count"),
            "elapsed_sec": meta.get("elapsed_sec"),
            "input_tokens": meta.get("input_tokens"),
            "output_tokens": meta.get("output_tokens"),
            "total_tokens": meta.get("total_tokens"),
            "cost_usd": meta.get("cost_usd"),
            "model": meta.get("model"),
        }
    )

df = pd.DataFrame(flat_rows)
st.subheader("Per-page metrics")
render_table(df)

st.subheader("Summary")
st.write(
    {
        "pages": int(df["page_no"].count()),
        "avg_seconds": float(df["elapsed_sec"].dropna().mean() or 0),
        "total_tokens": int(df["total_tokens"].dropna().sum() or 0),
        "total_cost_usd": float(df["cost_usd"].dropna().sum() or 0),
        "warnings_total": int(df["warnings"].sum() or 0),
    }
)
