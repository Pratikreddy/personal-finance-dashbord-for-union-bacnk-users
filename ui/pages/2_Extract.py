from __future__ import annotations

from pathlib import Path
import time

import pandas as pd
import streamlit as st

from components.api_client import (
    current_extract_job,
    extract_job,
    import_phonepe_paths,
    local_settings,
    retry_extract_job,
    save_local_settings,
    start_extract_folder_job,
    start_extract_upload_job,
)
from components.local_mode import ensure_local_mode
from components.styles import apply_styles

apply_styles()
token = ensure_local_mode()

st.title("Extract")
st.caption(
    "Source PDFs come from folders under `input/`. Dropped PDFs are staged under `input/_uploads/` first, "
    "then moved into the month-based statement folders only after extraction succeeds."
)

DEFAULT_PHONEPE_PATHS = [
    "/Users/p/Downloads/PhonePe_Transaction_Statement.pdf",
    "/Users/p/Downloads/PhonePe_Transaction_Statement (1).pdf",
    "/Users/p/Downloads/PhonePe_Transaction_Statement (2).pdf",
    "/Users/p/Downloads/PhonePe_Transaction_Statement (3).pdf",
    "/Users/p/Downloads/PhonePe_Transaction_Statement (4).pdf",
]


def _job_lookup():
    job_id = st.session_state.get("extract_job_id")
    if job_id:
        try:
            return extract_job(token, job_id)
        except Exception:
            st.session_state.pop("extract_job_id", None)
    return current_extract_job(token)


def _job_progress_fraction(job):
    total_files = max(int(job.get("total_files") or 0), 1)
    completed_files = int(job.get("completed_files") or 0)
    total_pages = int(job.get("total_pages") or 0)
    completed_pages = int(job.get("completed_pages") or 0)
    page_fraction = 0.0 if total_pages <= 0 else min(completed_pages / total_pages, 1.0)
    return min((completed_files + page_fraction) / total_files, 1.0)


def _summary_metrics(job):
    return {
        "processed": int(job.get("processed_files") or 0),
        "skipped": int(job.get("skipped_files") or 0),
        "failed": int(job.get("failed_files") or 0),
        "raw_rows": int(job.get("raw_rows") or 0),
        "canonical_added": int(job.get("canonical_added") or 0),
        "canonical_reused": int(job.get("canonical_reused") or 0),
        "review_files": int(job.get("review_files") or 0),
    }


def _status_label(row):
    status = row.get("status")
    if status == "processed":
        return "Stored"
    if status == "skipped":
        return "Exact duplicate"
    if status == "bad_password":
        return "Password failed"
    if status == "needs_review":
        return "Needs review"
    if status == "failed":
        return "Failed"
    return status or "Unknown"


def _password_label(row):
    source = row.get("password_source")
    if source == "entered_password":
        return "Entered password"
    if source == "account_number":
        return "Saved account number"
    if source == "customer_id":
        return "Saved customer ID"
    if source == "extra_passwords":
        return "Extra saved password"
    return ""


def _job_files_frame(files):
    rows = []
    for row in files:
        note = row.get("error") or ""
        if row.get("status") == "processed" and row.get("storage_relpath"):
            note = f"Stored after extraction. {note}".strip()
        if row.get("status") == "skipped" and row.get("storage_relpath"):
            note = f"Same PDF already exists at {row.get('storage_relpath')}"
        rows.append(
            {
                "uploaded_pdf": row.get("file"),
                "result": _status_label(row),
                "stored_pdf": row.get("storage_relpath") or "",
                "statement_id": row.get("statement_id") or "",
                "password_used": _password_label(row),
                "raw_rows": row.get("raw_rows", 0),
                "canonical_added": row.get("canonical_added", 0),
                "canonical_reused": row.get("canonical_reused", 0),
                "note": note,
            }
        )
    return pd.DataFrame(rows)


try:
    settings = local_settings(token)
except Exception as exc:
    st.error(str(exc))
    st.stop()

with st.expander("Local settings", expanded=True):
    with st.form("local_settings_form"):
        folder_path = st.text_input("Folder path", value=settings.get("folder_path") or "")
        account_number = st.text_input("Account number", value=settings.get("account_number") or "")
        customer_id = st.text_input("Customer ID", value=settings.get("customer_id") or "")
        account_hint = st.text_input("Account hint", value=settings.get("account_hint") or "")
        extra_passwords_text = st.text_area(
            "Extra password candidates (one per line)",
            value="\n".join(settings.get("extra_passwords") or []),
            height=100,
        )
        submitted = st.form_submit_button("Save settings")
        if submitted:
            try:
                settings = save_local_settings(
                    token,
                    folder_path=folder_path,
                    account_number=account_number,
                    customer_id=customer_id,
                    account_hint=account_hint,
                    extra_passwords=extra_passwords_text.splitlines(),
                )
                st.success("Settings saved.")
            except Exception as exc:
                st.error(str(exc))

with st.expander("PhonePe import", expanded=False):
    with st.form("phonepe_import_form"):
        phonepe_paths_text = st.text_area(
            "PDF paths",
            value="\n".join(DEFAULT_PHONEPE_PATHS),
            height=130,
        )
        phonepe_group_id = st.text_input("Group ID", value="phonepe")
        phonepe_password = st.text_input("PhonePe password for this run", type="password")
        phonepe_submitted = st.form_submit_button("Import PhonePe")
        if phonepe_submitted:
            paths = [line.strip() for line in phonepe_paths_text.splitlines() if line.strip()]
            try:
                result = import_phonepe_paths(
                    token,
                    paths,
                    password=phonepe_password or None,
                    account_hint=settings.get("account_hint") or None,
                    group_id=phonepe_group_id or "phonepe",
                )
                st.session_state.phonepe_import_result = result
                st.success(
                    f"PhonePe import complete: {result['processed']} processed, "
                    f"{result['skipped']} skipped, {result['needs_review']} needs review."
                )
            except Exception as exc:
                st.error(str(exc))

    if st.session_state.get("phonepe_import_result"):
        rows = []
        for row in st.session_state.phonepe_import_result.get("files", []):
            diagnostics = row.get("diagnostics") or {}
            rows.append(
                {
                    "file": row.get("file"),
                    "status": row.get("status"),
                    "pages": row.get("pages_total") or diagnostics.get("pages_total"),
                    "starts": diagnostics.get("transaction_starts"),
                    "parsed_rows": diagnostics.get("parsed_rows"),
                    "added": row.get("canonical_added"),
                    "reused": row.get("canonical_reused"),
                    "earliest": row.get("earliest_date"),
                    "latest": row.get("latest_date"),
                    "error": row.get("error") or "",
                }
            )
        st.dataframe(pd.DataFrame(rows), width="stretch")

run_password = st.text_input("Password for this run only (optional)", type="password")
uploaded_files = st.file_uploader(
    "Drop new account statement PDFs",
    type="pdf",
    accept_multiple_files=True,
)

folder = Path(settings.get("folder_path") or ".")
if folder.exists():
    pdfs = [pdf for pdf in sorted(folder.rglob("*.pdf")) if "_overlap" not in pdf.parts]
    st.caption(f"Current folder scan target: {folder} ({len(pdfs)} PDFs found)")
else:
    st.warning(f"Folder path does not exist: {folder}")

action_col1, action_col2, action_col3 = st.columns(3)
with action_col1:
    if st.button("Start folder extract", use_container_width=True):
        try:
            job = start_extract_folder_job(
                token,
                settings.get("folder_path") or "",
                run_password or None,
                settings.get("account_hint") or None,
                only_new=False,
            )
            st.session_state.extract_job_id = job["job_id"]
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
with action_col2:
    if st.button("Add only new PDFs", use_container_width=True):
        try:
            job = start_extract_folder_job(
                token,
                settings.get("folder_path") or "",
                run_password or None,
                settings.get("account_hint") or None,
                only_new=True,
            )
            st.session_state.extract_job_id = job["job_id"]
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
with action_col3:
    if st.button("Extract dropped PDFs", use_container_width=True, disabled=not uploaded_files):
        try:
            job = start_extract_upload_job(
                token,
                uploaded_files or [],
                run_password or None,
                settings.get("account_hint") or None,
            )
            st.session_state.extract_job_id = job["job_id"]
            st.rerun()
        except Exception as exc:
            st.error(str(exc))

if uploaded_files:
    st.caption(f"Ready to upload {len(uploaded_files)} PDF file(s)")
    st.write([file.name for file in uploaded_files])

job = _job_lookup()
if job and job.get("job_id"):
    st.session_state.extract_job_id = job["job_id"]
    metrics = _summary_metrics(job)
    st.subheader("Extraction job")
    st.progress(_job_progress_fraction(job), text=f"{job.get('status')}: {job.get('current_phase') or 'queued'}")

    info_col1, info_col2, info_col3 = st.columns(3)
    with info_col1:
        st.metric("Files", f"{job.get('completed_files', 0)} / {job.get('total_files', 0)}")
        st.metric("Pages", f"{job.get('completed_pages', 0)} / {job.get('total_pages', 0)}")
    with info_col2:
        st.metric("Processed", metrics["processed"])
        st.metric("Skipped", metrics["skipped"])
    with info_col3:
        st.metric("Failed", metrics["failed"])
        st.metric("Manual review files", metrics["review_files"])

    st.write(
        {
            "job_id": job.get("job_id"),
            "status": job.get("status"),
            "phase": job.get("current_phase"),
            "current_file": job.get("current_file"),
            "raw_rows": metrics["raw_rows"],
            "canonical_added": metrics["canonical_added"],
            "canonical_reused": metrics["canonical_reused"],
        }
    )

    files = job.get("files") or []
    if files:
        st.subheader("Per-file results")
        st.dataframe(_job_files_frame(files), width="stretch")

    if job.get("status") == "complete" and metrics["failed"] > 0:
        if st.button("Retry failed files", use_container_width=False):
            try:
                retried = retry_extract_job(token, job["job_id"], run_password or None)
                st.session_state.extract_job_id = retried["job_id"]
                st.rerun()
            except Exception as exc:
                st.error(str(exc))

    if job.get("status") in {"queued", "running"}:
        time.sleep(1)
        st.rerun()
else:
    st.info("No extraction job yet.")
