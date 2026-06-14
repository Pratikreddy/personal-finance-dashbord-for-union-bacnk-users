from __future__ import annotations

import pandas as pd
import streamlit as st

from components.api_client import (
    statements,
    transactions,
)
from components.finance_ui import (
    amount_label,
    render_scope_controls,
    render_source_controls,
    render_summary_metrics,
    scope_matches_statement,
    signed_amount,
    statement_label,
    tool_label,
    transaction_option,
)
from components.local_mode import ensure_local_mode
from components.manual_groups import (
    render_group_members,
    render_manual_groups_panel,
    render_selected_transaction_grouping,
    render_transaction_identity_badges,
)
from components.styles import apply_styles
from components.tables import render_table

apply_styles()
token = ensure_local_mode()

st.title("Ledger")


@st.cache_data(show_spinner=False, ttl=20)
def _cached_statements(auth_token: str):
    return statements(auth_token)


@st.cache_data(show_spinner=False, ttl=12)
def _cached_transactions(
    auth_token: str,
    start: str | None,
    end: str | None,
    source_kind: str | None,
    extraction_tool: str | None,
    canonical: bool,
):
    return transactions(
        auth_token,
        start=start,
        end=end,
        source_kind=source_kind,
        extraction_tool=extraction_tool,
        canonical=canonical,
    )


@st.cache_data(show_spinner=False, ttl=30)
def _cached_search_transactions(
    auth_token: str,
    source_kind: str | None,
    extraction_tool: str | None,
    canonical: bool,
):
    return transactions(
        auth_token,
        source_kind=source_kind,
        extraction_tool=extraction_tool,
        canonical=canonical,
    )


try:
    statement_rows = _cached_statements(token)
except Exception as exc:
    st.error(str(exc))
    st.stop()

ledger_statement_rows = [
    row
    for row in statement_rows
    if (row.get("source_kind") or "unionbank") != "phonepe"
]

scope = render_scope_controls(ledger_statement_rows, key_prefix="explorer", default_scope="Month")
source_kind, extraction_tool, canonical = render_source_controls(ledger_statement_rows, key_prefix="explorer")
row_mode = st.radio(
    "Rows",
    ["Canonical ledger", "All extracted rows"],
    horizontal=True,
    index=0,
)
canonical = canonical and row_mode == "Canonical ledger"

try:
    rows = _cached_transactions(
        token,
        start=scope.start,
        end=scope.end,
        source_kind=source_kind,
        extraction_tool=extraction_tool,
        canonical=canonical,
    )
except Exception as exc:
    st.error(str(exc))
    st.stop()

selected_tool = extraction_tool
matching_statements = [
    row
    for row in ledger_statement_rows
    if scope_matches_statement(row, scope.start, scope.end)
    and (not selected_tool or (row.get("extraction_tool") or "openai") == selected_tool)
    and (not source_kind or (row.get("source_kind") or "unionbank") == source_kind)
]

render_summary_metrics(rows)
st.caption(
    f"{scope.label}. Bank ledger rows only. "
    "PhonePe stays in Extraction Viewer until a separate linking gate exists."
)

with st.expander("Statement sources for this view", expanded=False):
    if matching_statements:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "period": statement_label(row),
                        "stored_pdf": row.get("storage_relpath") or row.get("filename"),
                        "original_name": row.get("filename"),
                        "extraction_tool": tool_label(row.get("extraction_tool") or "openai"),
                        "source_kind": row.get("source_kind"),
                        "source_tag": row.get("group_id"),
                        "status": row.get("status"),
                        "alerts": row.get("alerts"),
                    }
                    for row in matching_statements
                ]
            ),
            width="stretch",
            hide_index=True,
        )
    else:
        st.caption("No statements matched this scope.")

selected_col, groups_col = st.columns([1.35, 0.95])
with groups_col:
    with st.container(border=True):
        _, active_group, active_members = render_manual_groups_panel(
            token,
            rows,
            search_rows_loader=lambda: _cached_search_transactions(token, source_kind, extraction_tool, canonical),
        )
        render_group_members(token, active_group, active_members)

with selected_col:
    with st.container(border=True):
        st.subheader("Selected Transaction")
        selected_row = None
        row_options = {row["txn_key"]: row for row in rows if row.get("txn_key")}
        if row_options:
            chosen = st.selectbox(
                "Transaction",
                list(row_options.keys()),
                format_func=lambda key: transaction_option(row_options[key]),
            )
            selected_row = row_options[chosen]
            detail_col1, detail_col2 = st.columns(2)
            detail_col1.metric("Amount", amount_label(signed_amount(selected_row)))
            detail_col2.write(selected_row.get("txn_date") or "No date")
            st.write(selected_row.get("description") or "No description")
            render_transaction_identity_badges(selected_row)
            group_names = [
                group.get("name")
                for group in selected_row.get("manual_groups") or []
                if group.get("name")
            ]
            if selected_row.get("ref") or group_names:
                st.caption(
                    " | ".join(
                        [
                            *([f"Bank ref: {selected_row.get('ref')}"] if selected_row.get("ref") else []),
                            *([f"Manual group: {', '.join(group_names)}"] if group_names else []),
                        ]
                    )
                )
            with st.expander("Internal source details", expanded=False):
                st.json(
                    {
                        "app_transaction_key": selected_row.get("txn_key"),
                        "source_kind": selected_row.get("source_kind"),
                        "source_tag": selected_row.get("group_id"),
                        "extraction_tool": selected_row.get("extraction_tool"),
                        "statement_id": selected_row.get("statement_id"),
                        "source_page": selected_row.get("source_page"),
                        "source_row": selected_row.get("source_row_idx"),
                    }
                )
        else:
            st.caption("No keyed transactions in this view.")

        render_selected_transaction_grouping(token, selected_row, active_group)

with st.expander("Ledger rows table", expanded=False):
    if rows:
        frame = pd.DataFrame(rows)
        preferred = [
            "txn_date",
            "description",
            "debit",
            "credit",
            "signed_amount",
            "balance",
            "ref",
            "source_kind",
            "group_id",
            "extraction_tool",
            "manual_groups",
            "filename",
            "statement_id",
            "source_page",
            "source_row_idx",
            "txn_key",
            "occurrence_count",
            "source_extraction_tools",
        ]
        ordered = [col for col in preferred if col in frame.columns] + [col for col in frame.columns if col not in preferred]
        display = frame[ordered].rename(
            columns={
                "txn_date": "date",
                "description": "particulars",
                "debit": "withdrawal",
                "credit": "deposit",
                "signed_amount": "signed_amount",
                "ref": "bank_ref",
                "group_id": "source_tag",
                "txn_key": "app_transaction_key",
                "source_row_idx": "source_row",
            }
        )
        render_table(display)
    else:
        st.info("No transactions found for this scope.")
