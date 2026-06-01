from __future__ import annotations

import sqlite3
import json
import threading
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

from backend.settings import (
    SQLITE_PATH,
    DATA_ROOT,
    DEFAULT_ACCOUNT_HINT,
    DEFAULT_ACCOUNT_NUMBER,
    DEFAULT_CUSTOMER_ID,
    DEFAULT_EXTRA_PASSWORDS,
)
from backend.utils.hashing import txn_key

_CONN_STATE = threading.local()


def _configure_connection(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


def get_db() -> sqlite3.Connection:
    conn = getattr(_CONN_STATE, "conn", None)
    if conn is None:
        SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(SQLITE_PATH, check_same_thread=False, timeout=5.0)
        _CONN_STATE.conn = _configure_connection(conn)
    return _CONN_STATE.conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            label TEXT,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, account_id)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS statements (
            statement_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            storage_relpath TEXT,
            doc_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL,
            earliest_date TEXT,
            latest_date TEXT,
            missing_months TEXT,
            statement_meta TEXT,
            alerts INTEGER DEFAULT 0,
            UNIQUE (user_id, doc_hash)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS pages (
            page_id TEXT PRIMARY KEY,
            statement_id TEXT NOT NULL,
            page_no INTEGER NOT NULL,
            image_path TEXT,
            raw_json TEXT,
            llm_meta TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS transactions (
            txn_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            statement_id TEXT NOT NULL,
            row_hash TEXT,
            txn_key TEXT,
            txn_date TEXT,
            value_date TEXT,
            description TEXT,
            debit REAL,
            credit REAL,
            signed_amount REAL,
            balance REAL,
            currency TEXT,
            ref TEXT,
            source_page INTEGER,
            source_row_idx INTEGER,
            raw TEXT,
            extraction TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_profiles (
            profile_key TEXT PRIMARY KEY,
            required TEXT,
            either_one_of TEXT,
            optional TEXT,
            allowed_signatures TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS alerts (
            alert_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            statement_id TEXT NOT NULL,
            severity TEXT NOT NULL,
            created_at TEXT NOT NULL,
            details TEXT
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS txn_labels (
            label_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            row_hash TEXT NOT NULL,
            txn_key TEXT,
            category TEXT NOT NULL,
            note TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (user_id, row_hash)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS label_rules (
            rule_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            pattern TEXT NOT NULL,
            category TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS counterparty_aliases (
            alias_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            pattern TEXT NOT NULL,
            canonical TEXT NOT NULL,
            entity_id TEXT,
            created_at TEXT NOT NULL
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS analysis_buckets (
            bucket_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            bucket_key TEXT NOT NULL,
            label TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (user_id, bucket_key)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS transaction_groups (
            group_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (user_id, name)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS transaction_group_members (
            member_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            txn_key TEXT NOT NULL,
            ref TEXT,
            created_at TEXT NOT NULL,
            UNIQUE (user_id, group_id, txn_key)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS counterparty_entities (
            entity_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            canonical_name TEXT NOT NULL,
            bucket_id TEXT,
            kind TEXT NOT NULL,
            created_at TEXT NOT NULL
            ,
            UNIQUE (user_id, canonical_name)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS local_settings (
            setting_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            setting_key TEXT NOT NULL,
            setting_value TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, setting_key)
        )
        """
    )
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS extract_jobs (
            job_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            source_type TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            current_phase TEXT,
            current_file TEXT,
            total_files INTEGER DEFAULT 0,
            completed_files INTEGER DEFAULT 0,
            total_pages INTEGER DEFAULT 0,
            completed_pages INTEGER DEFAULT 0,
            processed_files INTEGER DEFAULT 0,
            skipped_files INTEGER DEFAULT 0,
            failed_files INTEGER DEFAULT 0,
            raw_rows INTEGER DEFAULT 0,
            canonical_added INTEGER DEFAULT 0,
            canonical_reused INTEGER DEFAULT 0,
            review_rows INTEGER DEFAULT 0,
            summary_json TEXT,
            error_json TEXT
        )
        """
    )

    _ensure_columns(
        conn,
        "statements",
        {
            "statement_meta": "TEXT",
            "storage_relpath": "TEXT",
            "source_kind": "TEXT DEFAULT 'unionbank'",
            "group_id": "TEXT",
            "extraction_tool": "TEXT DEFAULT 'openai'",
        },
    )
    _ensure_columns(conn, "counterparty_aliases", {"entity_id": "TEXT"})
    _ensure_columns(
        conn,
        "transactions",
        {
            "txn_key": "TEXT",
            "signed_amount": "REAL",
            "source_kind": "TEXT DEFAULT 'unionbank'",
            "group_id": "TEXT",
            "extraction_tool": "TEXT DEFAULT 'openai'",
        },
    )
    _ensure_columns(conn, "txn_labels", {"txn_key": "TEXT"})
    _backfill_group_fields(conn)
    _backfill_extraction_tool(conn)

    cur.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_statements_user_doc ON statements(user_id, doc_hash)"
    )
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_txn_user_account_date ON transactions(user_id, account_id, txn_date)"
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_txn_row_hash ON transactions(row_hash)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_txn_user_key ON transactions(user_id, txn_key)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_statements_user_group ON statements(user_id, group_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_txn_user_group_date ON transactions(user_id, group_id, txn_date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_statements_user_tool ON statements(user_id, extraction_tool)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_txn_user_tool_date ON transactions(user_id, extraction_tool, txn_date)")
    cur.execute(
        "CREATE INDEX IF NOT EXISTS idx_alerts_user_sev_created ON alerts(user_id, severity, created_at)"
    )
    cur.execute("CREATE INDEX IF NOT EXISTS idx_pages_statement_page ON pages(statement_id, page_no)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_labels_user_row ON txn_labels(user_id, row_hash)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_labels_user_txnkey ON txn_labels(user_id, txn_key)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_rules_user ON label_rules(user_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_aliases_user ON counterparty_aliases(user_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_aliases_entity ON counterparty_aliases(entity_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_entities_user ON counterparty_entities(user_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_buckets_user ON analysis_buckets(user_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_txn_groups_user ON transaction_groups(user_id, name)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_txn_group_members_user_key ON transaction_group_members(user_id, txn_key)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_txn_group_members_group ON transaction_group_members(group_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_settings_user_key ON local_settings(user_id, setting_key)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_jobs_user_created ON extract_jobs(user_id, created_at)")
    conn.commit()

    _backfill_transaction_keys(conn)
    _backfill_txn_label_keys(conn)
    _backfill_alias_entities(conn)
    _seed_local_defaults(conn)


def _ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]):
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    for name, col_type in columns.items():
        if name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {col_type}")
    conn.commit()


def _backfill_group_fields(conn: sqlite3.Connection):
    conn.execute(
        """
        UPDATE statements
        SET source_kind = 'unionbank'
        WHERE source_kind IS NULL OR source_kind = ''
        """
    )
    conn.execute(
        """
        UPDATE transactions
        SET source_kind = 'unionbank'
        WHERE source_kind IS NULL OR source_kind = ''
        """
    )
    conn.execute(
        """
        UPDATE statements
        SET group_id = COALESCE(NULLIF(account_id, ''), 'default')
        WHERE group_id IS NULL OR group_id = ''
        """
    )
    conn.execute(
        """
        UPDATE transactions
        SET group_id = COALESCE(NULLIF(account_id, ''), 'default')
        WHERE group_id IS NULL OR group_id = ''
        """
    )
    conn.commit()


def _backfill_extraction_tool(conn: sqlite3.Connection):
    conn.execute(
        """
        UPDATE statements
        SET extraction_tool = 'openai'
        WHERE extraction_tool IS NULL OR extraction_tool = ''
        """
    )
    conn.execute(
        """
        UPDATE transactions
        SET extraction_tool = 'openai'
        WHERE extraction_tool IS NULL OR extraction_tool = ''
        """
    )
    conn.execute(
        """
        UPDATE statements
        SET extraction_tool = 'liteparse_v2'
        WHERE source_kind IN ('phonepe', 'unionbank_liteparse')
           OR (
                json_valid(COALESCE(statement_meta, '{}'))
                AND json_extract(COALESCE(statement_meta, '{}'), '$.parser') = 'liteparse'
           )
        """
    )
    conn.execute(
        """
        UPDATE transactions
        SET extraction_tool = 'liteparse_v2'
        WHERE source_kind IN ('phonepe', 'unionbank_liteparse')
           OR (
                json_valid(COALESCE(extraction, '{}'))
                AND json_extract(COALESCE(extraction, '{}'), '$.parser') = 'liteparse'
           )
        """
    )
    conn.commit()


def _backfill_alias_entities(conn: sqlite3.Connection):
    rows = conn.execute(
        """
        SELECT alias_id, user_id, canonical
        FROM counterparty_aliases
        WHERE entity_id IS NULL OR entity_id = ''
        """
    ).fetchall()
    if not rows:
        return

    now = datetime.now(timezone.utc).isoformat()
    entity_cache: dict[tuple[str, str], str] = {}
    for row in rows:
        key = (row["user_id"], row["canonical"].strip())
        if key not in entity_cache:
            existing = conn.execute(
                """
                SELECT entity_id
                FROM counterparty_entities
                WHERE user_id = ? AND canonical_name = ?
                """,
                key,
            ).fetchone()
            if existing:
                entity_cache[key] = existing["entity_id"]
            else:
                entity_id = str(uuid4())
                conn.execute(
                    """
                    INSERT INTO counterparty_entities (
                        entity_id, user_id, canonical_name, bucket_id, kind, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (entity_id, row["user_id"], row["canonical"].strip(), None, "unknown", now),
                )
                entity_cache[key] = entity_id
        conn.execute(
            "UPDATE counterparty_aliases SET entity_id = ? WHERE alias_id = ?",
            (entity_cache[key], row["alias_id"]),
        )
    conn.commit()


def _backfill_transaction_keys(conn: sqlite3.Connection):
    rows = conn.execute(
        """
        SELECT txn_id, account_id, txn_date, description, debit, credit, balance, ref
        FROM transactions
        WHERE txn_key IS NULL OR txn_key = '' OR signed_amount IS NULL
        """
    ).fetchall()
    for row in rows:
        debit = float(row["debit"] or 0.0)
        credit = float(row["credit"] or 0.0)
        signed_amount = credit - debit
        key = txn_key(
            row["account_id"],
            row["txn_date"],
            signed_amount,
            row["description"],
            row["balance"],
            row["ref"],
        )
        conn.execute(
            "UPDATE transactions SET txn_key = ?, signed_amount = ? WHERE txn_id = ?",
            (key, signed_amount, row["txn_id"]),
        )
    conn.commit()


def _backfill_txn_label_keys(conn: sqlite3.Connection):
    rows = conn.execute(
        """
        SELECT label_id, row_hash
        FROM txn_labels
        WHERE txn_key IS NULL OR txn_key = ''
        """
    ).fetchall()
    for row in rows:
        txn = conn.execute(
            "SELECT txn_key FROM transactions WHERE row_hash = ? ORDER BY txn_date ASC LIMIT 1",
            (row["row_hash"],),
        ).fetchone()
        if txn and txn["txn_key"]:
            conn.execute(
                "UPDATE txn_labels SET txn_key = ? WHERE label_id = ?",
                (txn["txn_key"], row["label_id"]),
            )
    conn.commit()


def _seed_local_defaults(conn: sqlite3.Connection):
    now = datetime.now(timezone.utc).isoformat()
    users = conn.execute("SELECT user_id FROM users").fetchall()
    for user in users:
        defaults = {
            "data_root": str(DATA_ROOT),
            "upload_root": str(DATA_ROOT / "_uploads"),
            "folder_path": str(DATA_ROOT),
            "account_number": DEFAULT_ACCOUNT_NUMBER,
            "customer_id": DEFAULT_CUSTOMER_ID,
            "account_hint": DEFAULT_ACCOUNT_HINT,
            "extra_passwords": json.dumps(DEFAULT_EXTRA_PASSWORDS),
        }
        for key, value in defaults.items():
            conn.execute(
                """
                INSERT INTO local_settings (setting_id, user_id, setting_key, setting_value, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, setting_key) DO NOTHING
                """,
                (str(uuid4()), user["user_id"], key, str(value), now),
            )
    conn.commit()


def get_local_settings(user_id: str) -> dict[str, str]:
    rows = fetch_all(
        """
        SELECT setting_key, setting_value
        FROM local_settings
        WHERE user_id = ?
        """,
        (user_id,),
    )
    return {row["setting_key"]: row["setting_value"] for row in rows}


def upsert_local_settings(user_id: str, values: dict[str, str]):
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (str(uuid4()), user_id, key, str(value), now)
        for key, value in values.items()
    ]
    get_db().executemany(
        """
        INSERT INTO local_settings (setting_id, user_id, setting_key, setting_value, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, setting_key)
        DO UPDATE SET setting_value = excluded.setting_value, updated_at = excluded.updated_at
        """,
        rows,
    )
    get_db().commit()


def fetch_one(query: str, params: tuple = ()):
    cur = get_db().execute(query, params)
    row = cur.fetchone()
    return dict(row) if row else None


def fetch_all(query: str, params: tuple = ()):
    cur = get_db().execute(query, params)
    rows = cur.fetchall()
    return [dict(row) for row in rows]


def execute(query: str, params: tuple = ()):
    conn = get_db()
    cur = conn.execute(query, params)
    conn.commit()
    return cur


def executemany(query: str, seq):
    conn = get_db()
    conn.executemany(query, seq)
    conn.commit()
