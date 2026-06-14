from __future__ import annotations

import streamlit as st

from components.api_client import alerts, analytics_monthly, statements
from components.local_mode import ensure_local_mode
from components.styles import apply_styles

apply_styles()
ensure_local_mode()

st.title("Quality")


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

try:
    monthly = analytics_monthly(st.session_state.token)
except Exception as exc:
    monthly = {}
    st.error(str(exc))

try:
    alert_rows = alerts(st.session_state.token)
except Exception as exc:
    alert_rows = []
    st.error(str(exc))

missing = monthly.get("missing_months") or []

metric_col1, metric_col2, metric_col3 = st.columns(3)
metric_col1.metric("Ledger statements", len(ledger_statement_rows))
metric_col2.metric("Missing months", len(missing))
metric_col3.metric("Alerts", len(alert_rows))

st.subheader("Missing months")
if missing:
    st.write(", ".join(missing))
else:
    st.caption("No gaps detected")

st.subheader("Alerts")
if alert_rows:
    for alert in alert_rows[:24]:
        st.write(_alert_text(alert))
else:
    st.caption("No alerts")
