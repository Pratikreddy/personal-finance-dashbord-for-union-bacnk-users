from __future__ import annotations

import streamlit as st

from components.api_client import analytics_flow, analytics_monthly, alerts
from components.charts import render_chart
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
    monthly = analytics_monthly(st.session_state.token)
except Exception as exc:
    st.error(str(exc))
    st.stop()

st.subheader("Cashflow")
interval = st.selectbox("Interval", ["month", "week", "day"], index=0)
try:
    flow = analytics_flow(st.session_state.token, interval=interval)
    render_chart(flow.get("chart"), height=380)
except Exception as exc:
    st.error(str(exc))

st.subheader("Missing Months")
missing = monthly.get("missing_months") or []
if missing:
    st.write(", ".join(missing))
else:
    st.caption("No gaps detected")

st.subheader("Alerts")
try:
    alert_rows = alerts(st.session_state.token)
    if alert_rows:
        for a in alert_rows[:10]:
            st.write(_alert_text(a))
    else:
        st.caption("No alerts")
except Exception as exc:
    st.error(str(exc))
