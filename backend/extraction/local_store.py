from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
from uuid import uuid4

from backend.db.sqlite import execute, executemany, fetch_all, fetch_one
from backend.extraction.pdf_render import render_pdf_to_images
from backend.extraction.quality_checks import missing_months
from backend.settings import ARTIFACT_ROOT


def dumps_compact(value: dict | list) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def existing_statement(user_id: str, doc_hash: str):
    return fetch_one(
        """
        SELECT statement_id, status, filename, earliest_date, latest_date, statement_meta
        FROM statements
        WHERE user_id = ? AND doc_hash = ?
        """,
        (user_id, doc_hash),
    )


def store_parsed_statement(
    path: Path,
    parsed,
    user_id: str,
    account_id: str,
    group_id: str,
    source_kind: str,
    extraction_tool: str = "liteparse_v2",
    source_password: str | None = None,
) -> dict:
    existing = existing_statement(user_id, parsed.doc_hash)
    if existing:
        return {
            "file": path.name,
            "status": "skipped",
            "statement_id": existing.get("statement_id"),
            "duplicate_of": existing.get("statement_id"),
            "raw_rows": 0,
            "canonical_added": 0,
            "canonical_reused": 0,
            "diagnostics": parsed.diagnostics,
            "error": "Exact duplicate PDF already exists",
        }

    status = (
        "complete"
        if parsed.diagnostics["parsed_rows"] == parsed.diagnostics["transaction_starts"]
        else "needs_review"
    )
    earliest, latest, missing = missing_months(parsed.rows)
    unique_keys = {row.get("txn_key") for row in parsed.rows if row.get("txn_key")}
    existing_keys = set()
    if unique_keys:
        placeholders = ",".join(["?"] * len(unique_keys))
        rows = fetch_all(
            f"SELECT DISTINCT txn_key FROM transactions WHERE user_id = ? AND txn_key IN ({placeholders})",
            (user_id, *unique_keys),
        )
        existing_keys = {row["txn_key"] for row in rows}
    canonical_added = len(unique_keys - existing_keys) if unique_keys else 0
    canonical_reused = len(unique_keys & existing_keys) if unique_keys else 0

    now = datetime.now(timezone.utc).isoformat()
    statement_meta = dict(parsed.statement_meta)
    statement_meta["diagnostics"] = parsed.diagnostics
    statement_id = parsed.rows[0]["statement_id"] if parsed.rows else str(uuid4())
    try:
        execute(
            """
            INSERT INTO statements (
                statement_id, user_id, account_id, filename, storage_relpath, doc_hash,
                created_at, status, earliest_date, latest_date, missing_months, statement_meta,
                alerts, source_kind, group_id, extraction_tool
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                statement_id,
                user_id,
                account_id,
                path.name,
                None,
                parsed.doc_hash,
                now,
                status,
                earliest,
                latest,
                json.dumps(missing or []),
                dumps_compact(statement_meta),
                1 if status == "needs_review" else 0,
                source_kind,
                group_id,
                extraction_tool,
            ),
        )
    except sqlite3.IntegrityError:
        existing = existing_statement(user_id, parsed.doc_hash)
        return {
            "file": path.name,
            "status": "skipped",
            "statement_id": existing.get("statement_id") if existing else None,
            "duplicate_of": existing.get("statement_id") if existing else None,
            "raw_rows": 0,
            "canonical_added": 0,
            "canonical_reused": 0,
            "diagnostics": parsed.diagnostics,
            "error": "Exact duplicate PDF already exists",
        }

    image_paths_by_page = {}
    try:
        image_paths = render_pdf_to_images(
            path.read_bytes(),
            ARTIFACT_ROOT / user_id / statement_id,
            password=source_password,
        )
        image_paths_by_page = {idx: image_path for idx, image_path in enumerate(image_paths, start=1)}
    except Exception:
        image_paths_by_page = {}

    page_rows = [
        (
            str(uuid4()),
            statement_id,
            page["page_no"],
            image_paths_by_page.get(page["page_no"]),
            dumps_compact(
                {
                    "page_no": page.get("page_no"),
                    "page_num": page.get("page_num"),
                    "width": page.get("width"),
                    "height": page.get("height"),
                    "text_chars": len(page.get("text") or ""),
                    "text": page.get("text") or "",
                }
            ),
            dumps_compact({"parser": "liteparse", "source_kind": source_kind, "extraction_tool": extraction_tool}),
        )
        for page in parsed.pages
    ]
    if page_rows:
        executemany(
            """
            INSERT INTO pages (page_id, statement_id, page_no, image_path, raw_json, llm_meta)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            page_rows,
        )

    txn_rows = [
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
            dumps_compact(row.get("raw") or {}),
            dumps_compact(row.get("extraction") or {}),
            row.get("source_kind"),
            row.get("group_id"),
            row.get("extraction_tool") or extraction_tool,
        )
        for row in parsed.rows
    ]
    if txn_rows:
        executemany(
            """
            INSERT INTO transactions (
                txn_id, user_id, account_id, statement_id, row_hash, txn_key,
                txn_date, value_date, description, debit, credit, signed_amount, balance,
                currency, ref, source_page, source_row_idx, raw, extraction, source_kind, group_id,
                extraction_tool
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            txn_rows,
        )

    if status == "needs_review" and statement_id:
        execute(
            """
            INSERT INTO alerts (alert_id, user_id, statement_id, severity, created_at, details)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                user_id,
                statement_id,
                "warn",
                now,
                dumps_compact(
                    {
                        "type": "local_parse_gap",
                        "message": "Parsed row count did not match transaction starts",
                        "diagnostics": parsed.diagnostics,
                    }
                ),
            ),
        )

    return {
        "file": path.name,
        "status": "processed" if status == "complete" else "needs_review",
        "statement_id": statement_id,
        "raw_rows": len(parsed.rows),
        "canonical_added": canonical_added,
        "canonical_reused": canonical_reused,
        "pages_total": len(parsed.pages),
        "earliest_date": earliest,
        "latest_date": latest,
        "missing_months": missing or [],
        "diagnostics": parsed.diagnostics,
        "error": None if status == "complete" else "Parsed row count did not match transaction starts",
    }
