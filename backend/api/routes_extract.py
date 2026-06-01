from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import threading
import shutil

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from backend.auth.routes import get_current_user
import json
from uuid import uuid4

from backend.db.sqlite import fetch_one, fetch_all, execute, executemany, get_local_settings
from backend.db.schemas import ExtractRequest, ExtractSummary
from backend.extraction.llama_extract import extract_page, extract_statement_meta
from backend.extraction.pdf_render import render_pdf_to_images
import sqlite3

from backend.extraction.pdf_unlock import unlock_pdf_bytes_from_raw
from backend.extraction.postprocess import normalize_pages
from backend.extraction.quality_checks import (
    is_transaction_page,
    column_mismatch,
    date_parse_sanity,
    duplicate_row_hashes,
    missing_months,
    row_count_alerts,
)
from backend.indexing.build_index import build_chunks, embed_texts, save_index
from backend.analytics.build_views import monthly_aggregates
from backend.settings import (
    ARTIFACT_ROOT,
    DATA_ROOT,
    BASE_DIR,
    DEFAULT_ACCOUNT_HINT,
    DEFAULT_ACCOUNT_NUMBER,
    DEFAULT_CUSTOMER_ID,
    DEFAULT_EXTRA_PASSWORDS,
)
from backend.utils.hashing import sha256_bytes
from backend.utils.storage_paths import statement_storage_relpath

router = APIRouter(tags=["extract"])
_JOB_THREADS: dict[str, threading.Thread] = {}


def _ensure_under_root(path: Path) -> Path:
    resolved = path.resolve()
    root = DATA_ROOT.resolve()
    if root not in resolved.parents and resolved != root:
        raise HTTPException(status_code=400, detail="folder_path must be under DATA_ROOT")
    return resolved


def _get_or_create_account(user_id: str, account_hint: str | None):
    key = account_hint or "default"
    account = fetch_one("SELECT * FROM accounts WHERE user_id = ? AND account_id = ?", (user_id, key))
    if account:
        return account
    now = datetime.now(timezone.utc).isoformat()
    execute(
        "INSERT INTO accounts (user_id, account_id, label, created_at) VALUES (?, ?, ?, ?)",
        (user_id, key, key, now),
    )
    return {"user_id": user_id, "account_id": key, "label": key, "created_at": now}


def _relative_to_root(path: Path) -> str:
    return str(path.resolve().relative_to(DATA_ROOT.resolve()))


def _scan_pdfs(folder: Path):
    return [
        pdf
        for pdf in sorted(folder.rglob("*.pdf"))
        if "_overlap" not in pdf.parts
    ]


def _stage_uploaded_pdf(upload: UploadFile, user_id: str, job_id: str | None = None) -> Path:
    suffix = Path(upload.filename or "statement.pdf").suffix.lower()
    if suffix != ".pdf":
        raise HTTPException(status_code=400, detail=f"Only PDF files are supported: {upload.filename}")
    staging_dir = DATA_ROOT / "_uploads" / user_id / (job_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S"))
    staging_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(upload.filename or f"{uuid4()}.pdf").name
    target = staging_dir / safe_name
    with target.open("wb") as handle:
        shutil.copyfileobj(upload.file, handle)
    return target


def _local_settings(user_id: str):
    stored = get_local_settings(user_id)
    extra = stored.get("extra_passwords") or "[]"
    try:
        extra_passwords = json.loads(extra)
    except json.JSONDecodeError:
        extra_passwords = DEFAULT_EXTRA_PASSWORDS
    return {
        "folder_path": stored.get("folder_path") or str(DATA_ROOT),
        "account_number": stored.get("account_number") or DEFAULT_ACCOUNT_NUMBER,
        "customer_id": stored.get("customer_id") or DEFAULT_CUSTOMER_ID,
        "account_hint": stored.get("account_hint") or DEFAULT_ACCOUNT_HINT,
        "extra_passwords": extra_passwords,
    }


def _password_candidates(user_id: str, entered_password: str | None):
    settings = _local_settings(user_id)
    candidates = [
        ("entered_password", entered_password or ""),
        ("account_number", settings.get("account_number") or ""),
        ("customer_id", settings.get("customer_id") or ""),
        *[("extra_passwords", value) for value in settings.get("extra_passwords", []) if value],
    ]
    unique = []
    seen = set()
    for kind, candidate in candidates:
        value = (candidate or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        unique.append({"kind": kind, "value": value})
    return unique


def _active_job(user_id: str):
    job = fetch_one(
        """
        SELECT *
        FROM extract_jobs
        WHERE user_id = ? AND status IN ('queued', 'running')
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (user_id,),
    )
    return _job_payload(job) if job else None


def _latest_job(user_id: str):
    job = fetch_one(
        """
        SELECT *
        FROM extract_jobs
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (user_id,),
    )
    return _job_payload(job) if job else None


def _load_job(job_id: str):
    job = fetch_one("SELECT * FROM extract_jobs WHERE job_id = ?", (job_id,))
    return _job_payload(job) if job else None


def _job_payload(job: dict | None):
    if not job:
        return None
    payload = dict(job)
    for key in ("summary_json", "error_json"):
        if payload.get(key):
            try:
                payload[key] = json.loads(payload[key])
            except json.JSONDecodeError:
                pass
    summary = payload.get("summary_json") or {}
    files = summary.get("files") or []
    payload["files"] = files
    payload["review_files"] = sum(
        1 for row in files if row.get("status") in {"bad_password", "needs_review", "failed"}
    )
    return payload


def _update_job(job_id: str, **fields):
    if not fields:
        return
    assignments = ", ".join(f"{key} = ?" for key in fields.keys())
    execute(
        f"UPDATE extract_jobs SET {assignments} WHERE job_id = ?",
        tuple(fields.values()) + (job_id,),
    )


def _append_job_file(job_id: str, payload: dict):
    job = _load_job(job_id) or {}
    summary = job.get("summary_json") or {"files": []}
    summary.setdefault("files", []).append(payload)
    errors = job.get("error_json") or []
    if payload.get("error"):
        errors.append({"file": payload.get("file"), "error": payload.get("error")})
    _update_job(job_id, summary_json=json.dumps(summary), error_json=json.dumps(errors))


def _create_job(user_id: str, source_type: str, total_files: int):
    now = datetime.now(timezone.utc).isoformat()
    job_id = str(uuid4())
    execute(
        """
        INSERT INTO extract_jobs (
            job_id, user_id, source_type, status, created_at, total_files, summary_json, error_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (job_id, user_id, source_type, "queued", now, total_files, json.dumps({"files": []}), json.dumps([])),
    )
    return _load_job(job_id)


def _job_progress(job_id: str, **fields):
    allowed = {
        "current_phase",
        "current_file",
        "total_pages",
        "completed_pages",
        "completed_files",
        "processed_files",
        "skipped_files",
        "failed_files",
        "raw_rows",
        "canonical_added",
        "canonical_reused",
        "review_rows",
    }
    updates = {key: value for key, value in fields.items() if key in allowed}
    if updates:
        _update_job(job_id, **updates)


def _get_or_create_schema_profile():
    profile = fetch_one(
        "SELECT * FROM schema_profiles WHERE profile_key = ?",
        ("unionbank_statement_v1",),
    )
    if profile:
        profile["required"] = json.loads(profile.get("required") or "[]")
        profile["either_one_of"] = json.loads(profile.get("either_one_of") or "[]")
        profile["optional"] = json.loads(profile.get("optional") or "[]")
        profile["allowed_signatures"] = json.loads(profile.get("allowed_signatures") or "[]")
        return profile
    profile = {
        "profile_key": "unionbank_statement_v1",
        "required": ["txn_date", "description"],
        "either_one_of": [["debit", "credit"], ["amount"]],
        "optional": ["value_date", "ref", "balance", "branch", "cheque_no"],
        "allowed_signatures": [],
    }
    execute(
        """
        INSERT INTO schema_profiles (profile_key, required, either_one_of, optional, allowed_signatures)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            profile["profile_key"],
            json.dumps(profile["required"]),
            json.dumps(profile["either_one_of"]),
            json.dumps(profile["optional"]),
            json.dumps(profile["allowed_signatures"]),
        ),
    )
    return profile


def _add_signatures(profile_key: str, signatures):
    if not signatures:
        return
    profile = fetch_one(
        "SELECT allowed_signatures FROM schema_profiles WHERE profile_key = ?",
        (profile_key,),
    )
    existing = json.loads(profile.get("allowed_signatures") or "[]") if profile else []
    merged = sorted(set(existing) | set(signatures))
    execute(
        "UPDATE schema_profiles SET allowed_signatures = ? WHERE profile_key = ?",
        (json.dumps(merged), profile_key),
    )


def _store_alerts(user_id: str, statement_id: str, alerts, severity: str = "warn"):
    if not alerts:
        return 0
    now = datetime.now(timezone.utc).isoformat()
    rows = []
    for alert in alerts:
        rows.append(
            (
                str(uuid4()),
                user_id,
                statement_id,
                severity,
                now,
                json.dumps(alert),
            )
        )
    executemany(
        """
        INSERT INTO alerts (alert_id, user_id, statement_id, severity, created_at, details)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    return len(rows)


def _try_unlock_pdf(raw_bytes: bytes, password_candidates: list[dict[str, str]]):
    attempts = password_candidates or [{"kind": "empty", "value": ""}]
    last_error = None
    for candidate in attempts:
        try:
            return unlock_pdf_bytes_from_raw(raw_bytes, candidate["value"]), candidate["kind"]
        except ValueError as exc:
            last_error = exc
            continue
    raise ValueError("Invalid PDF password") from last_error


def _job_file_payload(pdf_path: Path, result: dict):
    return {
        "file": pdf_path.name,
        "status": result.get("status"),
        "statement_id": result.get("statement_id"),
        "pages_total": result.get("pages_total", 0),
        "raw_rows": result.get("raw_rows", 0),
        "canonical_added": result.get("canonical_added", 0),
        "canonical_reused": result.get("canonical_reused", 0),
        "storage_relpath": result.get("storage_relpath"),
        "duplicate_of": result.get("duplicate_of"),
        "password_source": result.get("password_source"),
        "error": result.get("error"),
    }


def _run_job(
    job_id: str,
    user_id: str,
    account_id: str,
    pdfs: list[Path],
    password_candidates: list[dict[str, str]],
    skip_existing: bool,
):
    stats = {
        "processed_files": 0,
        "skipped_files": 0,
        "failed_files": 0,
        "raw_rows": 0,
        "canonical_added": 0,
        "canonical_reused": 0,
        "review_rows": 0,
    }
    _update_job(
        job_id,
        status="running",
        started_at=datetime.now(timezone.utc).isoformat(),
        current_phase="queued",
        completed_files=0,
        completed_pages=0,
        total_pages=0,
    )
    try:
        for index, pdf in enumerate(pdfs, start=1):
            _job_progress(job_id, current_file=pdf.name, current_phase="queued", completed_pages=0, total_pages=0)

            def progress(**fields):
                _job_progress(job_id, **fields)

            try:
                result = _process_file(
                    pdf,
                    password_candidates,
                    user_id,
                    account_id,
                    skip_existing,
                    progress,
                )
            except Exception as exc:
                result = {
                    "statement_id": None,
                    "status": "failed",
                    "raw_rows": 0,
                    "canonical_added": 0,
                    "canonical_reused": 0,
                    "pages_total": 0,
                    "storage_relpath": _relative_to_root(pdf) if pdf.exists() else None,
                    "password_source": None,
                    "error": str(exc),
                }

            status = result.get("status")
            if status == "processed":
                stats["processed_files"] += 1
            elif status == "skipped":
                stats["skipped_files"] += 1
                if pdf.exists() and "_uploads" in pdf.parts:
                    pdf.unlink()
            else:
                stats["failed_files"] += 1
            if status in {"bad_password", "needs_review", "failed"}:
                stats["review_rows"] += 1

            stats["raw_rows"] += int(result.get("raw_rows") or 0)
            stats["canonical_added"] += int(result.get("canonical_added") or 0)
            stats["canonical_reused"] += int(result.get("canonical_reused") or 0)

            _append_job_file(job_id, _job_file_payload(pdf, result))
            _job_progress(
                job_id,
                current_file=pdf.name,
                current_phase="complete" if index == len(pdfs) else "queued",
                completed_files=index,
                completed_pages=result.get("pages_total", 0),
                total_pages=result.get("pages_total", 0),
                **stats,
            )

        _update_job(
            job_id,
            status="complete",
            finished_at=datetime.now(timezone.utc).isoformat(),
            current_phase="complete",
            current_file=None,
        )
    except Exception as exc:
        _update_job(
            job_id,
            status="failed",
            finished_at=datetime.now(timezone.utc).isoformat(),
            current_phase="failed",
            current_file=None,
            error_json=json.dumps([{"error": str(exc)}]),
        )
    finally:
        _JOB_THREADS.pop(job_id, None)


def _launch_job(
    user_id: str,
    source_type: str,
    pdfs: list[Path],
    password_candidates: list[dict[str, str]],
    account_id: str,
    skip_existing: bool,
):
    active = _active_job(user_id)
    if active:
        raise HTTPException(status_code=409, detail="An extraction job is already running")
    job = _create_job(user_id, source_type, len(pdfs))
    worker = threading.Thread(
        target=_run_job,
        args=(job["job_id"], user_id, account_id, pdfs, password_candidates, skip_existing),
        daemon=True,
    )
    _JOB_THREADS[job["job_id"]] = worker
    worker.start()
    return {"job_id": job["job_id"], "status": job["status"]}


def _process_file(
    pdf_path: Path,
    password_candidates: list[dict[str, str]],
    user_id: str,
    account_id: str,
    skip_existing: bool,
    progress=None,
):
    with open(pdf_path, "rb") as f:
        raw_bytes = f.read()
    doc_hash = sha256_bytes(raw_bytes)
    existing = fetch_one(
        """
        SELECT statement_id, status, account_id, storage_relpath, filename
        FROM statements
        WHERE user_id = ? AND doc_hash = ?
        """,
        (user_id, doc_hash),
    )
    reuse_statement_id = None
    reuse_account_id = account_id
    if existing:
        if existing.get("status") == "bad_password":
            reuse_statement_id = existing.get("statement_id")
            reuse_account_id = existing.get("account_id") or account_id
            execute(
                """
                UPDATE statements
                SET status = ?, earliest_date = NULL, latest_date = NULL, missing_months = NULL,
                    alerts = 0, statement_meta = NULL
                WHERE statement_id = ?
                """,
                ("processing", reuse_statement_id),
            )
            execute("DELETE FROM pages WHERE statement_id = ?", (reuse_statement_id,))
            execute("DELETE FROM transactions WHERE statement_id = ?", (reuse_statement_id,))
            execute("DELETE FROM alerts WHERE statement_id = ?", (reuse_statement_id,))
        else:
            return {
                "statement_id": existing.get("statement_id"),
                "status": "skipped",
                "raw_rows": 0,
                "canonical_added": 0,
                "canonical_reused": 0,
                "pages_total": 0,
                "storage_relpath": existing.get("storage_relpath"),
                "duplicate_of": existing.get("statement_id"),
                "password_source": None,
                "error": "Exact duplicate PDF already exists",
            }

    try:
        if progress:
            progress(current_phase="decrypting", current_file=pdf_path.name)
        pdf_bytes, password_source = _try_unlock_pdf(raw_bytes, password_candidates)
    except ValueError:
        now = datetime.now(timezone.utc).isoformat()
        storage_relpath = _relative_to_root(pdf_path)
        if reuse_statement_id:
            execute(
                "UPDATE statements SET status = ?, storage_relpath = ? WHERE statement_id = ?",
                ("bad_password", storage_relpath, reuse_statement_id),
            )
            _store_alerts(
                user_id,
                reuse_statement_id,
                [{"type": "bad_password", "message": "Invalid PDF password", "file": pdf_path.name}],
                "error",
            )
            return {
                "statement_id": reuse_statement_id,
                "status": "bad_password",
                "raw_rows": 0,
                "canonical_added": 0,
                "canonical_reused": 0,
                "pages_total": 0,
                "storage_relpath": storage_relpath,
                "duplicate_of": None,
                "password_source": None,
                "error": "Invalid PDF password",
            }
        statement_id = str(uuid4())
        try:
            execute(
                """
                INSERT INTO statements (
                    statement_id, user_id, account_id, filename, storage_relpath, doc_hash, created_at, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (statement_id, user_id, account_id, pdf_path.name, storage_relpath, doc_hash, now, "bad_password"),
            )
        except sqlite3.IntegrityError:
            return {
                "statement_id": existing.get("statement_id") if existing else None,
                "status": "skipped",
                "raw_rows": 0,
                "canonical_added": 0,
                "canonical_reused": 0,
                "pages_total": 0,
                "storage_relpath": storage_relpath,
                "duplicate_of": existing.get("statement_id") if existing else None,
                "password_source": None,
                "error": "Exact duplicate PDF already exists",
            }
        _store_alerts(
            user_id,
            statement_id,
            [{"type": "bad_password", "message": "Invalid PDF password", "file": pdf_path.name}],
            "error",
        )
        return {
            "statement_id": statement_id,
            "status": "bad_password",
            "raw_rows": 0,
            "canonical_added": 0,
            "canonical_reused": 0,
            "pages_total": 0,
            "storage_relpath": storage_relpath,
            "duplicate_of": None,
            "password_source": None,
            "error": "Invalid PDF password",
        }

    if reuse_statement_id:
        statement_id = reuse_statement_id
        account_id = reuse_account_id
    else:
        now = datetime.now(timezone.utc).isoformat()
        statement_id = str(uuid4())
        storage_relpath = _relative_to_root(pdf_path)
        execute(
            """
            INSERT INTO statements (
                statement_id, user_id, account_id, filename, storage_relpath, doc_hash, created_at, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (statement_id, user_id, account_id, pdf_path.name, storage_relpath, doc_hash, now, "processing"),
        )

    if progress:
        progress(current_phase="rendering", current_file=pdf_path.name)
    image_dir = ARTIFACT_ROOT / user_id / statement_id
    image_paths = render_pdf_to_images(pdf_bytes, image_dir)
    if progress:
        progress(
            current_phase="extracting",
            total_pages=len(image_paths),
            completed_pages=0,
            current_file=pdf_path.name,
        )

    pages = []
    transaction_pages = []
    page_rows = []
    statement_meta = None
    alerts = []
    if image_paths:
        try:
            meta_obj, meta_llm = extract_statement_meta(image_paths[0])
            statement_meta = meta_obj.model_dump()
            statement_meta["_llm_meta"] = meta_llm
        except Exception:
            statement_meta = None
    for idx, image_path in enumerate(image_paths, start=1):
        page, llm_meta = extract_page(image_path, idx)
        if not is_transaction_page(page):
            page.warnings = list(page.warnings) + ["Non-transaction page skipped"]
            alerts.append(
                {
                    "type": "non_transaction_page",
                    "message": "Skipped non-transaction page",
                    "page_no": idx,
                }
            )
        else:
            transaction_pages.append(page)
        pages.append(page)
        page_rows.append(
            (
                str(uuid4()),
                statement_id,
                idx,
                image_path,
                json.dumps(page.model_dump()),
                json.dumps(llm_meta),
            )
        )
        if progress:
            progress(
                current_phase="extracting",
                total_pages=len(image_paths),
                completed_pages=idx,
                current_file=pdf_path.name,
            )
    executemany(
        """
        INSERT INTO pages (page_id, statement_id, page_no, image_path, raw_json, llm_meta)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        page_rows,
    )

    if statement_meta:
        execute(
            "UPDATE statements SET statement_meta = ? WHERE statement_id = ?",
            (json.dumps(statement_meta), statement_id),
        )

    profile = _get_or_create_schema_profile()
    allowed_signatures = set(profile.get("allowed_signatures", []))

    if progress:
        progress(current_phase="normalizing", current_file=pdf_path.name)
    rows = normalize_pages(transaction_pages, user_id, account_id, statement_id)

    if not rows:
        alert_count = _store_alerts(
            user_id,
            statement_id,
            alerts + [{"type": "no_rows", "message": "No transaction rows extracted"}],
            "error",
        )
        execute(
            """
            UPDATE statements
            SET status = ?, alerts = ?, earliest_date = NULL, latest_date = NULL, missing_months = ?
            WHERE statement_id = ?
            """,
            ("needs_review", alert_count, json.dumps([]), statement_id),
        )
        return {
            "statement_id": statement_id,
            "status": "needs_review",
            "raw_rows": 0,
            "canonical_added": 0,
            "canonical_reused": 0,
            "pages_total": len(image_paths),
            "storage_relpath": _relative_to_root(pdf_path),
            "duplicate_of": None,
            "password_source": password_source,
            "error": "No transaction rows extracted",
        }

    if date_parse_sanity(rows):
        _store_alerts(user_id, statement_id, [{"type": "date_parse", "message": "Too many bad dates"}], "error")
        execute(
            "UPDATE statements SET status = ? WHERE statement_id = ?",
            ("needs_review", statement_id),
        )
        return {
            "statement_id": statement_id,
            "status": "needs_review",
            "raw_rows": 0,
            "canonical_added": 0,
            "canonical_reused": 0,
            "pages_total": len(image_paths),
            "storage_relpath": _relative_to_root(pdf_path),
            "duplicate_of": None,
            "password_source": password_source,
            "error": "Too many bad dates",
        }

    dup_hashes = set(duplicate_row_hashes(rows))
    if dup_hashes:
        deduped = []
        seen = set()
        for row in rows:
            rh = row.get("row_hash")
            if rh in seen:
                continue
            seen.add(rh)
            deduped.append(row)
        rows = deduped

    earliest, latest, missing = missing_months(rows)
    unique_keys = {row.get("txn_key") for row in rows if row.get("txn_key")}
    existing_keys = set()
    if unique_keys:
        placeholders = ",".join(["?"] * len(unique_keys))
        existing_rows = fetch_all(
            f"SELECT DISTINCT txn_key FROM transactions WHERE user_id = ? AND txn_key IN ({placeholders})",
            (user_id, *unique_keys),
        )
        existing_keys = {row["txn_key"] for row in existing_rows}
    canonical_added = len(unique_keys - existing_keys) if unique_keys else 0
    canonical_reused = len(unique_keys & existing_keys) if unique_keys else 0

    txn_rows = []
    for row in rows:
        txn_rows.append(
            (
                str(uuid4()),
                row.get("user_id"),
                row.get("account_id"),
                row.get("statement_id"),
                row.get("row_hash"),
                row.get("txn_key"),
                row.get("txn_date"),
                row.get("value_date"),
                row.get("description"),
                row.get("debit"),
                row.get("credit"),
                row.get("signed_amount"),
                row.get("balance"),
                row.get("currency"),
                row.get("ref"),
                row.get("source_page"),
                row.get("source_row_idx"),
                json.dumps(row.get("raw") or {}),
                json.dumps(row.get("extraction") or {}),
            )
        )
    executemany(
        """
        INSERT INTO transactions (
            txn_id, user_id, account_id, statement_id, row_hash, txn_key,
            txn_date, value_date, description, debit, credit, signed_amount, balance,
            currency, ref, source_page, source_row_idx, raw, extraction
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        txn_rows,
    )

    if dup_hashes:
        alerts.append({"type": "duplicate_rows", "count": len(dup_hashes)})
    alerts.extend(row_count_alerts(transaction_pages))
    column_alerts, new_signatures = column_mismatch(transaction_pages, allowed_signatures)
    alerts.extend(column_alerts)
    if new_signatures:
        _add_signatures(profile.get("profile_key"), new_signatures)
    if missing:
        alerts.append({"type": "missing_months", "months": missing})

    alert_count = _store_alerts(user_id, statement_id, alerts)

    update_params = ["complete", earliest, latest, json.dumps(missing or []), alert_count]
    statement_update = """
        UPDATE statements
        SET status = ?, earliest_date = ?, latest_date = ?, missing_months = ?, alerts = ?
    """
    user = fetch_one("SELECT user_id, email FROM users WHERE user_id = ?", (user_id,))
    statement_doc = {
        "filename": pdf_path.name,
        "earliest_date": earliest,
        "latest_date": latest,
        "statement_meta": statement_meta,
    }
    if progress:
        progress(current_phase="moving", current_file=pdf_path.name)
    target_relpath = statement_storage_relpath(user or {"user_id": user_id, "email": None}, statement_doc)
    final_relpath = _relative_to_root(pdf_path)
    if target_relpath:
        dest = (DATA_ROOT / target_relpath).resolve()
        if dest.exists() and sha256_bytes(dest.read_bytes()) != doc_hash:
            dest = dest.with_name(f"{dest.stem}__{doc_hash[:8]}{dest.suffix}")
            target_relpath = str(dest.relative_to(DATA_ROOT))
        if pdf_path.resolve() != dest:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.move(str(pdf_path), str(dest))
                pdf_path = dest
            elif sha256_bytes(dest.read_bytes()) == doc_hash:
                pdf_path.unlink()
                pdf_path = dest
        if pdf_path.resolve() == dest:
            statement_update += ", storage_relpath = ?"
            update_params.append(target_relpath)
            final_relpath = target_relpath
    statement_update += """
        WHERE statement_id = ?
        """
    update_params.append(statement_id)
    execute(statement_update, tuple(update_params))

    return {
        "statement_id": statement_id,
        "status": "processed",
        "raw_rows": len(rows),
        "canonical_added": canonical_added,
        "canonical_reused": canonical_reused,
        "pages_total": len(image_paths),
        "storage_relpath": final_relpath,
        "duplicate_of": None,
        "password_source": password_source,
        "error": None,
    }


@router.post("/extract", response_model=ExtractSummary)
def extract(payload: ExtractRequest, user=Depends(get_current_user)):
    folder = _ensure_under_root(Path(payload.folder_path))
    pdfs = _scan_pdfs(folder)
    if not pdfs:
        raise HTTPException(status_code=404, detail="No PDFs found")

    account = _get_or_create_account(user.get("user_id"), payload.account_hint)
    return _process_files_blocking(
        pdfs,
        _password_candidates(user.get("user_id"), payload.password),
        user.get("user_id"),
        account["account_id"],
        False,
    )


@router.post("/addnewdata", response_model=ExtractSummary)
def addnewdata(payload: ExtractRequest, user=Depends(get_current_user)):
    folder = _ensure_under_root(Path(payload.folder_path))
    pdfs = _scan_pdfs(folder)
    if not pdfs:
        raise HTTPException(status_code=404, detail="No PDFs found")

    account = _get_or_create_account(user.get("user_id"), payload.account_hint)
    return _process_files_blocking(
        pdfs,
        _password_candidates(user.get("user_id"), payload.password),
        user.get("user_id"),
        account["account_id"],
        True,
    )


@router.post("/extract_upload", response_model=ExtractSummary)
def extract_upload(
    files: list[UploadFile] = File(...),
    password: str | None = Form(None),
    account_hint: str | None = Form(None),
    user=Depends(get_current_user),
):
    if not files:
        raise HTTPException(status_code=400, detail="No PDFs uploaded")

    account = _get_or_create_account(user.get("user_id"), account_hint)
    summary = ExtractSummary()
    password_candidates = _password_candidates(user.get("user_id"), password)
    for upload in files:
        staged_path = _stage_uploaded_pdf(upload, user.get("user_id"))
        result = _process_file(
            staged_path,
            password_candidates,
            user.get("user_id"),
            account["account_id"],
            False,
        )
        status = result.get("status")
        if status == "processed":
            summary.processed += 1
            summary.statements.append(result.get("statement_id"))
        elif status == "skipped":
            summary.skipped += 1
            if staged_path.exists():
                staged_path.unlink()
        else:
            summary.errors.append({"file": upload.filename, "error": result.get("error") or "Extraction failed"})
    return summary


def _process_files_blocking(
    pdfs: list[Path],
    password_candidates: list[dict[str, str]],
    user_id: str,
    account_id: str,
    skip_existing: bool,
):
    summary = ExtractSummary()
    for pdf in pdfs:
        result = _process_file(pdf, password_candidates, user_id, account_id, skip_existing)
        status = result.get("status")
        if status == "processed":
            summary.processed += 1
            summary.statements.append(result.get("statement_id"))
        elif status == "skipped":
            summary.skipped += 1
        else:
            summary.errors.append({"file": pdf.name, "error": result.get("error") or "Extraction failed"})
            if status == "needs_review" and result.get("statement_id"):
                summary.statements.append(result.get("statement_id"))
    return summary


@router.get("/extract/jobs/current")
def current_extract_job(user=Depends(get_current_user)):
    return _active_job(user.get("user_id")) or _latest_job(user.get("user_id")) or {}


@router.get("/extract/jobs/{job_id}")
def get_extract_job(job_id: str, user=Depends(get_current_user)):
    job = fetch_one(
        "SELECT * FROM extract_jobs WHERE job_id = ? AND user_id = ?",
        (job_id, user.get("user_id")),
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _job_payload(job)


@router.post("/extract/jobs/folder")
def start_extract_folder_job(payload: ExtractRequest, only_new: bool = False, user=Depends(get_current_user)):
    folder = _ensure_under_root(Path(payload.folder_path))
    pdfs = _scan_pdfs(folder)
    if not pdfs:
        raise HTTPException(status_code=404, detail="No PDFs found")
    account = _get_or_create_account(user.get("user_id"), payload.account_hint or _local_settings(user.get("user_id")).get("account_hint"))
    return _launch_job(
        user.get("user_id"),
        "folder",
        pdfs,
        _password_candidates(user.get("user_id"), payload.password),
        account["account_id"],
        only_new,
    )


@router.post("/extract/jobs/upload")
def start_extract_upload_job(
    files: list[UploadFile] = File(...),
    password: str | None = Form(None),
    account_hint: str | None = Form(None),
    user=Depends(get_current_user),
):
    if not files:
        raise HTTPException(status_code=400, detail="No PDFs uploaded")
    account = _get_or_create_account(user.get("user_id"), account_hint or _local_settings(user.get("user_id")).get("account_hint"))
    active = _active_job(user.get("user_id"))
    if active:
        raise HTTPException(status_code=409, detail="An extraction job is already running")
    job = _create_job(user.get("user_id"), "upload", len(files))
    staged = [_stage_uploaded_pdf(upload, user.get("user_id"), job["job_id"]) for upload in files]
    worker = threading.Thread(
        target=_run_job,
        args=(
            job["job_id"],
            user.get("user_id"),
            account["account_id"],
            staged,
            _password_candidates(user.get("user_id"), password),
            False,
        ),
        daemon=True,
    )
    _JOB_THREADS[job["job_id"]] = worker
    worker.start()
    return {"job_id": job["job_id"], "status": job["status"]}


@router.post("/extract/jobs/{job_id}/retry")
def retry_extract_job(job_id: str, password: str | None = Form(None), user=Depends(get_current_user)):
    job = fetch_one(
        "SELECT * FROM extract_jobs WHERE job_id = ? AND user_id = ?",
        (job_id, user.get("user_id")),
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    payload = _job_payload(job)
    retry_paths = []
    for row in payload.get("files", []):
        if row.get("status") not in {"bad_password", "failed", "needs_review"}:
            continue
        relpath = row.get("storage_relpath")
        if not relpath:
            continue
        path = (DATA_ROOT / relpath).resolve()
        if path.exists():
            retry_paths.append(path)
    if not retry_paths:
        raise HTTPException(status_code=404, detail="No retryable files found")
    account = _get_or_create_account(user.get("user_id"), _local_settings(user.get("user_id")).get("account_hint"))
    return _launch_job(
        user.get("user_id"),
        "retry",
        retry_paths,
        _password_candidates(user.get("user_id"), password),
        account["account_id"],
        False,
    )


@router.post("/reload")
def reload_index(user=Depends(get_current_user)):
    account = fetch_one("SELECT * FROM accounts WHERE user_id = ? LIMIT 1", (user.get("user_id"),))
    if not account:
        raise HTTPException(status_code=404, detail="No account found")

    rows = fetch_all(
        "SELECT * FROM transactions WHERE user_id = ? AND account_id = ?",
        (user.get("user_id"), account["account_id"]),
    )
    points = monthly_aggregates(rows)
    chunks = build_chunks(rows, points)
    embeddings = embed_texts([c["text"] for c in chunks])
    index_dir = BASE_DIR / "data" / "index" / user.get("user_id") / account["account_id"]
    save_index(index_dir, chunks, embeddings)
    return {"status": "ok", "chunks": len(chunks)}
