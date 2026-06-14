from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd
import streamlit as st

from components.api_client import statements, statement, request
from components.extraction_images import render_page_image_or_text
from components.local_mode import ensure_local_mode
from components.styles import apply_styles

apply_styles()
ensure_local_mode()

st.title("Extraction Viewer")

STATEMENT_COLUMN_HELP = {
    "SL number": "The row number printed on the bank statement. If the PDF did not store one, this is just the row order on the page.",
    "Date": "The transaction date printed on the statement.",
    "Particulars": "The bank's description of who paid, who received, or what the transaction was for.",
    "Withdrawal": "Money that left the account.",
    "Deposit": "Money that entered the account.",
    "Balance": "Account balance after that row.",
}

OPTIONAL_COLUMNS = {
    "Value date": ("value_date", "A second bank date when the statement has one. Usually blank for these rows."),
    "Reference": ("ref", "The bank, UPI, NEFT, or transaction reference number when one was found."),
    "Signed amount": ("signed_amount", "Deposit minus withdrawal. Negative means money went out."),
    "Currency": ("currency", "The money unit for the row, normally INR."),
    "Source page": ("source_page", "The PDF page this row came from."),
    "Source row": ("source_row_idx", "The stored row position on that page."),
    "Transaction key": ("txn_key", "The app's stable ID for matching this transaction across extracts."),
    "Row hash": ("row_hash", "A fingerprint of the row text and amounts, used to spot duplicates."),
    "Source kind": ("source_kind", "Which source family produced the row, such as Union Bank or PhonePe."),
    "Source group": ("group_id", "The source tag stored with the row."),
    "Extraction tool": ("extraction_tool", "The extractor that produced this stored row."),
    "Statement ID": ("statement_id", "The stored document ID for this PDF."),
    "Transaction ID": ("txn_id", "The database ID for this exact stored row."),
}

STATEMENT_META_HELP = {
    "Document": "The PDF file name or stored path.",
    "Statement ID": "The stored document ID for this statement.",
    "Account ID": "The local account bucket used by this app.",
    "Source": "The kind of statement that was imported.",
    "Extraction tool": "The extractor used for this statement.",
    "Period start": "First date covered by the statement, if stored.",
    "Period end": "Last date covered by the statement, if stored.",
    "Account name": "Account holder name read from the statement, if stored.",
    "Account number": "Account number read from the statement, if stored.",
    "Opening balance": "Balance at the beginning of the statement period, if stored.",
    "Closing balance": "Balance at the end of the statement period, if stored.",
    "Branch": "Bank branch printed on the statement, if stored.",
    "IFSC": "Bank IFSC printed on the statement, if stored.",
    "Currency": "Currency printed on the statement, if stored.",
}


@st.cache_data(show_spinner=False, ttl=20)
def _cached_statements(auth_token: str):
    return statements(auth_token)


@st.cache_data(show_spinner=False, ttl=20)
def _cached_statement(auth_token: str, statement_id: str):
    return statement(auth_token, statement_id)


@st.cache_data(show_spinner=False, ttl=20)
def _cached_pages(auth_token: str, statement_id: str):
    return request("GET", "/pages", auth_token, params={"statement_id": statement_id})


try:
    stmt_list = _cached_statements(st.session_state.token)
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


def _raw_row(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("raw") or {}
    return raw if isinstance(raw, dict) else {}


def _json_value(value: Any) -> Any:
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return value


def _amount(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _row_serial(row: dict[str, Any], index: int) -> Any:
    raw = _raw_row(row)
    for key in ("serial_no", "sno", "sl_no", "sl", "Sl", "SL number"):
        if raw.get(key) not in (None, ""):
            return raw.get(key)
        if row.get(key) not in (None, ""):
            return row.get(key)
    return index


def _statement_row(row: dict[str, Any], index: int) -> dict[str, Any]:
    return {
        "SL number": _row_serial(row, index),
        "Date": row.get("txn_date") or row.get("date") or _raw_row(row).get("date_text"),
        "Particulars": row.get("description") or row.get("particulars") or "",
        "Withdrawal": _amount(row.get("debit") if row.get("debit") is not None else row.get("withdrawal")),
        "Deposit": _amount(row.get("credit") if row.get("credit") is not None else row.get("deposit")),
        "Balance": _amount(row.get("balance")),
    }


def _optional_row(row: dict[str, Any]) -> dict[str, Any]:
    raw = _raw_row(row)
    data = {}
    for label, (key, _) in OPTIONAL_COLUMNS.items():
        value = row.get(key)
        if value in (None, ""):
            value = raw.get(key)
        data[label] = _json_value(value)
    return data


def _column_config(columns: list[str]):
    config = {}
    for column in columns:
        help_text = STATEMENT_COLUMN_HELP.get(column) or OPTIONAL_COLUMNS.get(column, ("", ""))[1]
        if column in {"Withdrawal", "Deposit", "Balance", "Signed amount"}:
            config[column] = st.column_config.NumberColumn(column, help=help_text, format="%.2f", width="small")
        elif column == "Particulars":
            config[column] = st.column_config.TextColumn(column, help=help_text, width="medium")
        elif column in {"SL number", "Date", "Value date", "Source page", "Source row", "Currency"}:
            config[column] = st.column_config.TextColumn(column, help=help_text, width="small")
        else:
            config[column] = st.column_config.TextColumn(column, help=help_text, width="medium")
    return config


def _render_frame(frame: pd.DataFrame, columns: list[str], rows_to_show: int) -> None:
    visible = frame[columns].head(rows_to_show)
    height = min(760, max(220, 40 * (len(visible) + 1)))
    st.dataframe(
        visible,
        width="stretch",
        hide_index=True,
        height=height,
        column_config=_column_config(columns),
    )


def _statement_details(stmt: dict[str, Any], meta: dict[str, Any]) -> pd.DataFrame:
    row = {
        "Document": stmt.get("storage_relpath") or stmt.get("filename"),
        "Statement ID": stmt.get("statement_id"),
        "Account ID": stmt.get("account_id"),
        "Source": stmt.get("source_kind") or meta.get("source_kind") or "unionbank",
        "Extraction tool": _tool_label(stmt.get("extraction_tool") or meta.get("extraction_tool") or "openai"),
        "Period start": meta.get("statement_period_start") or stmt.get("earliest_date"),
        "Period end": meta.get("statement_period_end") or stmt.get("latest_date"),
        "Account name": meta.get("account_name"),
        "Account number": meta.get("account_number"),
        "Opening balance": meta.get("opening_balance"),
        "Closing balance": meta.get("closing_balance"),
        "Branch": meta.get("branch"),
        "IFSC": meta.get("ifsc"),
        "Currency": meta.get("currency"),
    }
    return pd.DataFrame([{key: value for key, value in row.items() if value not in (None, "", [])}])


def _metadata_column_config(columns: list[str]):
    return {
        column: st.column_config.TextColumn(column, help=STATEMENT_META_HELP.get(column, "Stored statement detail."))
        for column in columns
    }


def _missing_month_text(value: Any) -> str:
    if not value:
        return "none"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value[:8]) or "none"
    return str(value)


def _quality_status(stmt: dict[str, Any]) -> str:
    status = stmt.get("status") or "unknown"
    alerts = stmt.get("alerts")
    alerts_text = f"{alerts} alert(s)" if alerts not in (None, "") else "alerts not stored"
    missing = _missing_month_text(stmt.get("missing_months"))
    return f"Quality: {status} | {alerts_text} | missing months: {missing}"


def _quality_history_frame(rows: list[dict[str, Any]]) -> pd.DataFrame:
    history_rows = []
    for row in rows:
        meta = row.get("statement_meta") or {}
        history_rows.append(
            {
                "statement": _statement_label(row),
                "tool": _tool_label(row.get("extraction_tool") or meta.get("extraction_tool") or "openai"),
                "status": row.get("status") or "",
                "alerts": row.get("alerts") or 0,
                "rows": row.get("row_count") or row.get("raw_rows") or "",
                "period_end": meta.get("statement_period_end") or row.get("latest_date") or "",
            }
        )
    return pd.DataFrame(history_rows)


stmt_options = {
    f"{_statement_label(s)} | {_tool_label(s.get('extraction_tool') or 'openai')} | {s.get('filename')}": s.get("statement_id")
    for s in stmt_list
}
selected = st.selectbox("Statement", list(stmt_options.keys()))
statement_id = stmt_options[selected]

try:
    stmt = _cached_statement(st.session_state.token, statement_id)
except Exception as exc:
    stmt = {}
    st.warning(str(exc))

meta = stmt.get("statement_meta") or {}
details = _statement_details(stmt, meta)
if not details.empty:
    st.dataframe(
        details,
        width="stretch",
        hide_index=True,
        height=86,
        column_config=_metadata_column_config(list(details.columns)),
    )
st.caption(_quality_status(stmt))
with st.expander("Extraction quality over time", expanded=False):
    history = _quality_history_frame(stmt_list)
    if history.empty:
        st.caption("No quality history yet.")
    else:
        st.dataframe(history, width="stretch", hide_index=True, height=220)

pages = _cached_pages(st.session_state.token, statement_id)
if not pages:
    st.info("No pages found.")
    st.stop()

page_numbers = [p.get("page_no") for p in pages]
page_col, row_col, _ = st.columns([1, 1, 3])
page_no = page_col.selectbox("Page", page_numbers)
page = next((p for p in pages if p.get("page_no") == page_no), None)

if not page:
    st.stop()

raw = page.get("raw_json") or {}
rows = page.get("extracted_rows") or raw.get("rows") or []
if rows:
    rows_to_show = int(
        row_col.number_input(
            "Rows to show",
            min_value=1,
            max_value=len(rows),
            value=len(rows),
            step=1,
        )
    )
else:
    rows_to_show = 1

col1, col2 = st.columns([0.8, 1.2])

with col1:
    render_page_image_or_text(page, stmt, statement_id, page_no)

with col2:
    st.subheader("Extracted rows")
    if rows:
        statement_frame = pd.DataFrame([_statement_row(row, idx) for idx, row in enumerate(rows, start=1)])
        optional_frame = pd.DataFrame([_optional_row(row) for row in rows])
        full_frame = pd.concat([statement_frame, optional_frame], axis=1)
        total_rows = len(full_frame)
        st.caption(f"Showing 1 to {min(rows_to_show, total_rows)} of {total_rows}")

        tab_statement, tab_columns, tab_raw = st.tabs(["Statement columns", "Choose columns", "Raw data"])
        with tab_statement:
            _render_frame(statement_frame, list(statement_frame.columns), rows_to_show)
        with tab_columns:
            selected_optional = st.multiselect(
                "Extra columns",
                list(OPTIONAL_COLUMNS.keys()),
                default=[],
                help="Pick the technical fields only when you need to inspect where a row came from or how it was matched.",
            )
            selected_columns = list(statement_frame.columns) + selected_optional
            _render_frame(full_frame, selected_columns, rows_to_show)
        with tab_raw:
            st.text_area(
                "Stored rows",
                value=json.dumps(rows, indent=2),
                height=420,
                label_visibility="collapsed",
            )
    else:
        st.caption("No extracted rows recorded for this page.")

    with st.expander("Raw page JSON", expanded=False):
        st.text_area(
            "raw_json",
            value=json.dumps(raw, indent=2),
            height=420,
            label_visibility="collapsed",
        )

    llm_meta = page.get("llm_meta") or {}
    if llm_meta:
        with st.expander("Page extraction metadata", expanded=False):
            st.json(llm_meta)

with st.expander("Statement metadata", expanded=False):
    if meta:
        st.json(meta)
        if meta.get("_llm_meta"):
            st.caption("Metadata extraction timing/cost")
            st.json(meta.get("_llm_meta"))
    else:
        st.caption("No statement metadata found.")
