from __future__ import annotations

import pandas as pd
import streamlit as st

from components.api_client import alerts, analytics_monthly, statements, transactions
from components.finance_ui import (
    render_flow_bars,
    render_month_cards,
    render_scope_controls,
    render_source_controls,
    render_summary_metrics,
    render_transaction_timeline,
)
from components.local_mode import ensure_local_mode
from components.styles import apply_styles

apply_styles()
ensure_local_mode()

st.title("Dashboards")


def _alert_text(alert_row):
    details = alert_row.get("details") or {}
    if details.get("type") == "column_mismatch":
        pages = details.get("pages") or ([details.get("page_no")] if details.get("page_no") else [])
        columns = details.get("columns") or []
        page_text = ", ".join(str(page) for page in pages) if pages else "unknown page"
        if columns:
            return f"Column layout variation on page(s) {page_text}: {', '.join(columns)}"
        return f"Column layout variation on page(s) {page_text}"
    return str(details)


try:
    statement_rows = statements(st.session_state.token)
except Exception as exc:
    st.error(str(exc))
    st.stop()

ledger_statement_rows = [
    row
    for row in statement_rows
    if (row.get("source_kind") or "unionbank") != "phonepe"
]

scope = render_scope_controls(ledger_statement_rows, key_prefix="dashboard", default_scope="Month")
source_kind, extraction_tool, canonical = render_source_controls(statement_rows, key_prefix="dashboard")

try:
    rows = transactions(
        st.session_state.token,
        start=scope.start,
        end=scope.end,
        source_kind=source_kind,
        extraction_tool=extraction_tool,
        canonical=canonical,
    )
except Exception as exc:
    st.error(str(exc))
    st.stop()

render_summary_metrics(rows)

tab_calendar, tab_timeline, tab_flow, tab_quality = st.tabs(["Monthly calendar", "Timeline", "Flow", "Quality"])

with tab_calendar:
    st.caption("Ledger calendar excludes PhonePe unless the Source filter is explicitly set to phonepe.")
    render_month_cards(rows)

with tab_timeline:
    render_transaction_timeline(rows, limit=120)

with tab_flow:
    interval = st.selectbox("Interval", ["month", "week", "day"], index=0)
    render_flow_bars(rows, interval=interval, include_phonepe=source_kind == "phonepe")

    if rows:
        frame = pd.DataFrame(rows)
        keep = [col for col in ["txn_date", "description", "signed_amount", "source_kind", "group_id", "extraction_tool", "txn_key"] if col in frame.columns]
        st.dataframe(frame[keep], use_container_width=True, hide_index=True)

with tab_quality:
    try:
        monthly = analytics_monthly(st.session_state.token)
    except Exception as exc:
        monthly = {}
        st.error(str(exc))
    missing = monthly.get("missing_months") or []
    st.subheader("Missing Months")
    if missing:
        st.write(", ".join(missing))
    else:
        st.caption("No gaps detected")

    st.subheader("Alerts")
    try:
        alert_rows = alerts(st.session_state.token)
        if alert_rows:
            for alert in alert_rows[:12]:
                st.write(_alert_text(alert))
        else:
            st.caption("No alerts")
    except Exception as exc:
        st.error(str(exc))
