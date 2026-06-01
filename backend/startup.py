from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from backend.db.sqlite import execute, fetch_all, fetch_one
from backend.settings import ARTIFACT_ROOT, DATA_ROOT
from backend.utils.hashing import sha256_bytes
from backend.utils.storage_paths import resolve_statement_path, statement_storage_relpath


def reconcile_startup_state():
    reconcile_stale_processing()
    reconcile_junk_transactions()
    reconcile_statement_storage()
    reconcile_page_image_paths()


def reconcile_stale_processing():
    rows = fetch_all(
        """
        SELECT s.statement_id, s.user_id
        FROM statements s
        LEFT JOIN pages p ON p.statement_id = s.statement_id
        LEFT JOIN transactions t ON t.statement_id = s.statement_id
        WHERE s.status = 'processing'
        GROUP BY s.statement_id, s.user_id
        HAVING COUNT(DISTINCT p.page_id) = 0 AND COUNT(DISTINCT t.txn_id) = 0
        """
    )
    if not rows:
        return

    now = datetime.now(timezone.utc).isoformat()
    for row in rows:
        execute(
            "UPDATE statements SET status = ? WHERE statement_id = ?",
            ("needs_review", row["statement_id"]),
        )
        existing = fetch_one(
            """
            SELECT alert_id
            FROM alerts
            WHERE statement_id = ?
              AND json_extract(details, '$.type') = 'stale_processing'
            LIMIT 1
            """,
            (row["statement_id"],),
        )
        if existing:
            continue
        execute(
            """
            INSERT INTO alerts (alert_id, user_id, statement_id, severity, created_at, details)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                row["user_id"],
                row["statement_id"],
                "error",
                now,
                json.dumps(
                    {
                        "type": "stale_processing",
                        "message": "Statement was left in processing with no extracted data",
                    }
                ),
            ),
        )


def reconcile_statement_storage():
    rows = fetch_all(
        """
        SELECT s.*, u.email
        FROM statements s
        JOIN users u ON u.user_id = s.user_id
        WHERE s.status = 'complete'
          AND COALESCE(s.source_kind, 'unionbank') = 'unionbank'
        ORDER BY s.created_at ASC
        """
    )
    for row in rows:
        target_relpath = statement_storage_relpath(row, row)
        if not target_relpath:
            continue

        src = resolve_statement_path(row, row)
        dest = (DATA_ROOT / target_relpath).resolve()
        if dest.exists() and src.exists() and src != dest:
            src_hash = sha256_bytes(src.read_bytes())
            dest_hash = sha256_bytes(dest.read_bytes())
            if src_hash != dest_hash:
                dest = dest.with_name(f"{dest.stem}__{src_hash[:8]}{dest.suffix}")
                target_relpath = str(dest.relative_to(DATA_ROOT))
        if src == dest and row.get("storage_relpath") == target_relpath:
            continue

        if src.exists() and src != dest:
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists():
                shutil.move(str(src), str(dest))
            else:
                src_hash = sha256_bytes(src.read_bytes())
                dest_hash = sha256_bytes(dest.read_bytes())
                if src_hash == dest_hash:
                    src.unlink()
                else:
                    continue

        if dest.exists() or row.get("storage_relpath") != target_relpath:
            execute(
                "UPDATE statements SET storage_relpath = ? WHERE statement_id = ?",
                (target_relpath, row["statement_id"]),
            )


def reconcile_page_image_paths():
    rows = fetch_all(
        """
        SELECT p.page_id, p.image_path, p.statement_id, s.user_id
        FROM pages p
        JOIN statements s ON s.statement_id = p.statement_id
        WHERE p.image_path IS NOT NULL AND p.image_path != ''
        """
    )
    for row in rows:
        current = Path(row["image_path"])
        if current.exists():
            continue
        candidate = ARTIFACT_ROOT / row["user_id"] / row["statement_id"] / current.name
        if candidate.exists():
            execute(
                "UPDATE pages SET image_path = ? WHERE page_id = ?",
                (str(candidate), row["page_id"]),
            )


def reconcile_junk_transactions():
    execute(
        """
        DELETE FROM transactions
        WHERE lower(trim(description)) IN ('linked or not', 'y', 'n')
        """
    )
    execute(
        """
        DELETE FROM transactions
        WHERE (txn_date IS NULL OR txn_date = '')
          AND COALESCE(signed_amount, COALESCE(credit, 0) - COALESCE(debit, 0), 0) = 0
        """
    )
