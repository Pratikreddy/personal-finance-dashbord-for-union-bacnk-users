from __future__ import annotations

import streamlit as st

from components.api_client import analytics_monthly, current_extract_job, local_settings, me, statements
from components.local_mode import ensure_local_mode
from components.styles import apply_styles

st.set_page_config(page_title="Statement Workspace", layout="wide")
apply_styles()
token = ensure_local_mode()

st.title("Statement Workspace")
st.caption("Local single-user mode. No login, one dataset.")

try:
    profile = me(token)
except Exception:
    profile = {}

try:
    settings = local_settings(token)
except Exception:
    settings = {}

try:
    summary = analytics_monthly(token)
except Exception:
    summary = {}

try:
    statement_rows = statements(token)
except Exception:
    statement_rows = []

try:
    job = current_extract_job(token)
except Exception:
    job = {}

col1, col2, col3 = st.columns(3)
with col1:
    st.metric("Profile", profile.get("email") or "local")
with col2:
    st.metric("Statements", len(statement_rows))
with col3:
    st.metric("Months", len(summary.get("points") or []))

st.info(
    "PDF source: existing statements live under `input/`. "
    "Files dropped in the UI are staged under `input/_uploads/` and moved after extraction "
    "into the final month-based folder with the rest of the statements."
)

settings_col1, settings_col2 = st.columns(2)
with settings_col1:
    st.subheader("Local settings")
    st.write(
        {
            "folder_path": settings.get("folder_path"),
            "data_root": settings.get("data_root"),
            "upload_root": settings.get("upload_root"),
            "account_number": settings.get("account_number"),
            "customer_id": settings.get("customer_id"),
            "account_hint": settings.get("account_hint"),
        }
    )
with settings_col2:
    st.subheader("Extraction status")
    if job and job.get("job_id"):
        st.write(
            {
                "job_id": job.get("job_id"),
                "status": job.get("status"),
                "phase": job.get("current_phase"),
                "current_file": job.get("current_file"),
                "processed": job.get("processed_files"),
                "skipped": job.get("skipped_files"),
                "failed": job.get("failed_files"),
                "raw_rows": job.get("raw_rows"),
                "canonical_added": job.get("canonical_added"),
                "canonical_reused": job.get("canonical_reused"),
            }
        )
    else:
        st.caption("No extraction job yet.")

if summary.get("points"):
    latest = summary["points"][-1]
    st.write(
        {
            "latest_month": latest.get("month"),
            "debit": latest.get("debit"),
            "credit": latest.get("credit"),
            "net": latest.get("net"),
        }
    )
