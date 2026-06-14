from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.auth.routes import get_current_user
from backend.analytics.build_views import (
    monthly_aggregates,
    balance_trend,
    monthly_with_gaps,
    flow_by_interval,
)
from backend.analytics.charts_data import to_echarts_balance, to_echarts_monthly, to_echarts_flow
import json

from backend.db.sqlite import fetch_all, fetch_one, execute, executemany
from backend.db.sqlite import get_local_settings, upsert_local_settings
from backend.db.schemas import (
    BucketCreate,
    EntityCreate,
    LocalSettingsUpdate,
    MonthlyAnalytics,
    LabelRuleCreate,
    TxnLabelCreate,
    TransactionGroupCreate,
    TransactionGroupMembersCreate,
    CounterpartyAliasCreate,
    CounterpartyAliasBulkCreate,
)
from backend.extraction.quality_checks import missing_months
from backend.settings import (
    DATA_ROOT,
    DEFAULT_ACCOUNT_HINT,
    DEFAULT_ACCOUNT_NUMBER,
    DEFAULT_CUSTOMER_ID,
    DEFAULT_EXTRA_PASSWORDS,
)
from backend.utils.txn_features import (
    alias_key,
    extract_counterparty,
    normalize_counterparty,
    txn_type,
)

router = APIRouter(tags=["data"])
ENTITY_KINDS = {"person", "merchant", "bank", "unknown"}
PRIMARY_LEDGER_SOURCE_KINDS = ("unionbank", "unionbank_liteparse")


def _local_settings_defaults():
    return {
        "data_root": str(DATA_ROOT),
        "upload_root": str(DATA_ROOT / "_uploads"),
        "folder_path": str(DATA_ROOT),
        "account_number": DEFAULT_ACCOUNT_NUMBER,
        "customer_id": DEFAULT_CUSTOMER_ID,
        "account_hint": DEFAULT_ACCOUNT_HINT,
        "extra_passwords": DEFAULT_EXTRA_PASSWORDS,
    }


def _load_local_settings_payload(user_id: str):
    payload = _local_settings_defaults()
    stored = get_local_settings(user_id)
    payload["folder_path"] = stored.get("folder_path") or payload["folder_path"]
    payload["account_number"] = stored.get("account_number") or payload["account_number"]
    payload["customer_id"] = stored.get("customer_id") or payload["customer_id"]
    payload["account_hint"] = stored.get("account_hint") or payload["account_hint"]
    payload["data_root"] = stored.get("data_root") or payload["data_root"]
    payload["upload_root"] = stored.get("upload_root") or payload["upload_root"]
    extra = stored.get("extra_passwords") or "[]"
    try:
        payload["extra_passwords"] = json.loads(extra)
    except json.JSONDecodeError:
        payload["extra_passwords"] = []
    return payload


def _canonical_row_score(row):
    return (
        1 if row.get("ref") else 0,
        1 if row.get("balance") is not None else 0,
        1 if row.get("value_date") else 0,
        len(row.get("description") or ""),
        row.get("txn_date") or "",
    )


def _canonicalize_rows(rows):
    groups = {}
    for row in rows:
        key = row.get("txn_key") or row.get("row_hash")
        if not key:
            continue
        bucket = groups.setdefault(
            key,
            {
                "rows": [],
                "statement_ids": set(),
                "extraction_tools": set(),
            },
        )
        bucket["rows"].append(dict(row))
        if row.get("statement_id"):
            bucket["statement_ids"].add(row["statement_id"])
        if row.get("extraction_tool"):
            bucket["extraction_tools"].add(row["extraction_tool"])

    output = []
    for key, bucket in groups.items():
        rep = max(bucket["rows"], key=_canonical_row_score)
        rep["txn_key"] = key
        rep["occurrence_count"] = len(bucket["rows"])
        rep["source_statement_ids"] = sorted(bucket["statement_ids"])
        rep["source_extraction_tools"] = sorted(bucket["extraction_tools"])
        output.append(rep)

    output.sort(key=lambda row: (row.get("txn_date") or "", row.get("txn_key") or ""))
    return output


def _serialize(doc):
    if not doc:
        return doc
    for key in ("missing_months", "raw_json", "llm_meta", "details", "statement_meta", "raw", "extraction"):
        if key in doc and isinstance(doc[key], str):
            try:
                doc[key] = json.loads(doc[key])
            except json.JSONDecodeError:
                pass
    return doc


def _fetch_transactions(
    user_id: str,
    account_id: str | None,
    start: str | None,
    end: str | None,
    source_group_id: str | None = None,
    extraction_tool: str | None = None,
    canonical: bool = True,
    source_kind: str | None = None,
    include_parallel: bool = False,
):
    sql = "SELECT * FROM transactions WHERE user_id = ?"
    params = [user_id]
    if account_id:
        sql += " AND account_id = ?"
        params.append(account_id)
    if source_group_id:
        sql += " AND group_id = ?"
        params.append(source_group_id)
    elif source_kind:
        sql += " AND source_kind = ?"
        params.append(source_kind)
    elif not include_parallel:
        placeholders = ",".join(["?"] * len(PRIMARY_LEDGER_SOURCE_KINDS))
        sql += f" AND COALESCE(source_kind, 'unionbank') IN ({placeholders})"
        params.extend(PRIMARY_LEDGER_SOURCE_KINDS)
    if extraction_tool:
        sql += " AND extraction_tool = ?"
        params.append(extraction_tool)
    if start or end:
        if start:
            sql += " AND txn_date >= ?"
            params.append(start)
        if end:
            sql += " AND txn_date <= ?"
            params.append(end)
    sql += " ORDER BY txn_date ASC"
    rows = fetch_all(sql, tuple(params))
    return _canonicalize_rows(rows) if canonical else rows


def _attach_manual_groups(rows: list[dict], user_id: str):
    txn_keys = sorted({row.get("txn_key") for row in rows if row.get("txn_key")})
    if not txn_keys:
        return rows
    placeholders = ",".join(["?"] * len(txn_keys))
    memberships = fetch_all(
        f"""
        SELECT
            m.txn_key,
            g.group_id,
            g.name
        FROM transaction_group_members m
        JOIN transaction_groups g ON g.group_id = m.group_id
        WHERE m.user_id = ?
          AND m.txn_key IN ({placeholders})
        ORDER BY g.name ASC
        """,
        (user_id, *txn_keys),
    )
    by_key: dict[str, list[dict]] = defaultdict(list)
    for membership in memberships:
        by_key[membership["txn_key"]].append(
            {
                "group_id": membership["group_id"],
                "name": membership["name"],
            }
        )
    for row in rows:
        row["manual_groups"] = by_key.get(row.get("txn_key"), [])
    return rows


def _primary_ledger_filter_sql(alias: str = "") -> str:
    prefix = f"{alias}." if alias else ""
    return f"COALESCE({prefix}source_kind, 'unionbank') IN ('unionbank', 'unionbank_liteparse')"


def _direction_key(row: dict) -> str:
    amount = row.get("signed_amount")
    if amount is None:
        amount = float(row.get("credit") or 0.0) - float(row.get("debit") or 0.0)
    amount = float(amount or 0.0)
    if amount > 0:
        return "credit"
    if amount < 0:
        return "debit"
    return "zero"


def _counterparty_key_for_row(row: dict) -> str:
    description = row.get("description") or ""
    return alias_key(extract_counterparty(description) or normalize_counterparty(description))


def _load_label_rules(user_id: str):
    rules = fetch_all(
        "SELECT pattern, category FROM label_rules WHERE user_id = ? ORDER BY created_at ASC",
        (user_id,),
    )
    return [(r.get("pattern", "").lower(), r.get("category")) for r in rules]


def _load_alias_rules(user_id: str):
    return fetch_all(
        """
        SELECT
            a.pattern,
            a.canonical,
            a.entity_id,
            COALESCE(e.canonical_name, a.canonical) AS entity_name,
            e.kind,
            b.bucket_id,
            b.bucket_key,
            b.label AS bucket_label
        FROM counterparty_aliases a
        LEFT JOIN counterparty_entities e ON e.entity_id = a.entity_id
        LEFT JOIN analysis_buckets b ON b.bucket_id = e.bucket_id
        WHERE a.user_id = ?
        ORDER BY a.created_at ASC
        """,
        (user_id,),
    )


def _normalize_kind(kind: str | None) -> str:
    value = (kind or "unknown").strip().lower()
    return value if value in ENTITY_KINDS else "unknown"


def _get_bucket(user_id: str, bucket_id: str | None):
    if not bucket_id:
        return None
    return fetch_one(
        """
        SELECT bucket_id, bucket_key, label
        FROM analysis_buckets
        WHERE user_id = ? AND bucket_id = ?
        """,
        (user_id, bucket_id),
    )


def _get_or_create_entity(user_id: str, canonical_name: str, bucket_id: str | None, kind: str | None):
    canonical_name = canonical_name.strip()
    if not canonical_name:
        raise HTTPException(status_code=400, detail="canonical name is required")
    if bucket_id and not _get_bucket(user_id, bucket_id):
        raise HTTPException(status_code=404, detail="Bucket not found")
    entity = fetch_one(
        """
        SELECT e.entity_id, e.canonical_name, e.bucket_id, e.kind, b.bucket_key, b.label AS bucket_label
        FROM counterparty_entities e
        LEFT JOIN analysis_buckets b ON b.bucket_id = e.bucket_id
        WHERE e.user_id = ? AND e.canonical_name = ?
        """,
        (user_id, canonical_name),
    )
    normalized_kind = _normalize_kind(kind)
    if entity:
        new_bucket_id = bucket_id if bucket_id is not None else entity.get("bucket_id")
        new_kind = normalized_kind if normalized_kind != "unknown" or entity.get("kind") == "unknown" else entity.get("kind")
        if new_bucket_id != entity.get("bucket_id") or new_kind != entity.get("kind"):
            execute(
                "UPDATE counterparty_entities SET bucket_id = ?, kind = ? WHERE entity_id = ?",
                (new_bucket_id, new_kind, entity["entity_id"]),
            )
        return fetch_one(
            """
            SELECT e.entity_id, e.canonical_name, e.bucket_id, e.kind, b.bucket_key, b.label AS bucket_label
            FROM counterparty_entities e
            LEFT JOIN analysis_buckets b ON b.bucket_id = e.bucket_id
            WHERE e.entity_id = ?
            """,
            (entity["entity_id"],),
        )

    entity_id = str(uuid4())
    execute(
        """
        INSERT INTO counterparty_entities (entity_id, user_id, canonical_name, bucket_id, kind, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (entity_id, user_id, canonical_name, bucket_id, normalized_kind, datetime.now(timezone.utc).isoformat()),
    )
    return fetch_one(
        """
        SELECT e.entity_id, e.canonical_name, e.bucket_id, e.kind, b.bucket_key, b.label AS bucket_label
        FROM counterparty_entities e
        LEFT JOIN analysis_buckets b ON b.bucket_id = e.bucket_id
        WHERE e.entity_id = ?
        """,
        (entity_id,),
    )


def _match_alias_rule(text: str | None, rules):
    if not text:
        return None
    lowered = text.lower()
    for rule in rules:
        pattern = (rule.get("pattern") or "").lower()
        if pattern and pattern in lowered:
            return rule
    return None


def _enrich_rows(rows, alias_rules):
    for row in rows:
        desc = row.get("description")
        counterparty = extract_counterparty(desc)
        match = _match_alias_rule(counterparty, alias_rules) or _match_alias_rule(desc, alias_rules)
        if match:
            key = match.get("entity_name") or match.get("canonical")
            row["entity_id"] = match.get("entity_id")
            row["entity_name"] = key
            row["bucket_id"] = match.get("bucket_id")
            row["bucket_key"] = match.get("bucket_key")
            row["bucket_label"] = match.get("bucket_label")
            row["entity_kind"] = match.get("kind")
        else:
            key = normalize_counterparty(counterparty) or counterparty
            row["entity_id"] = None
            row["entity_name"] = None
            row["bucket_id"] = None
            row["bucket_key"] = None
            row["bucket_label"] = None
            row["entity_kind"] = None
        row["counterparty"] = counterparty
        row["counterparty_key"] = key
        row["txn_type"] = txn_type(desc)
    return rows


def _apply_labels(rows, user_id: str, label_rules, alias_rules):
    if not rows:
        return rows
    txn_keys = [r.get("txn_key") for r in rows if r.get("txn_key")]
    label_map = {}
    if txn_keys:
        placeholders = ",".join(["?"] * len(txn_keys))
        sql = (
            "SELECT txn_key, row_hash, category, note FROM txn_labels "
            f"WHERE user_id = ? AND (txn_key IN ({placeholders}) OR row_hash IN ({placeholders}))"
        )
        params = [user_id] + txn_keys + txn_keys
        for r in fetch_all(sql, tuple(params)):
            label_map[r.get("txn_key") or r.get("row_hash")] = r

    for row in rows:
        key = row.get("txn_key") or row.get("row_hash")
        if key and key in label_map:
            row["label"] = label_map[key].get("category")
            row["label_source"] = "manual"
            row["label_note"] = label_map[key].get("note")
            continue
        desc = (row.get("description") or "").lower()
        counterparty = (row.get("counterparty") or "").lower()
        counterparty_key = (row.get("counterparty_key") or "").lower()
        haystack = " ".join([desc, counterparty, counterparty_key]).strip()
        label = None
        for pattern, category in label_rules:
            if pattern and pattern in haystack:
                label = category
                break
        if label:
            row["label"] = label
            row["label_source"] = "rule"
    return rows


def _ensure_folder_under_root(folder_path: str):
    path = Path(folder_path).resolve()
    root = DATA_ROOT.resolve()
    if path != root and root not in path.parents:
        raise HTTPException(status_code=400, detail="folder_path must be under DATA_ROOT")
    return str(path)


@router.get("/statements")
def list_statements(user=Depends(get_current_user)):
    statements = fetch_all(
        "SELECT * FROM statements WHERE user_id = ? ORDER BY created_at DESC",
        (user.get("user_id"),),
    )
    return [_serialize(s) for s in statements]


@router.get("/statements/{statement_id}")
def get_statement(statement_id: str, user=Depends(get_current_user)):
    statement = fetch_one(
        "SELECT * FROM statements WHERE statement_id = ? AND user_id = ?",
        (statement_id, user.get("user_id")),
    )
    if not statement:
        raise HTTPException(status_code=404, detail="Statement not found")
    return _serialize(statement)


@router.get("/settings/local")
def get_local_settings_view(user=Depends(get_current_user)):
    return _load_local_settings_payload(user.get("user_id"))


@router.post("/settings/local")
def update_local_settings(payload: LocalSettingsUpdate, user=Depends(get_current_user)):
    updates = {}
    if payload.folder_path is not None:
        updates["folder_path"] = _ensure_folder_under_root(payload.folder_path)
    if payload.account_number is not None:
        updates["account_number"] = payload.account_number.strip()
    if payload.customer_id is not None:
        updates["customer_id"] = payload.customer_id.strip()
    if payload.account_hint is not None:
        updates["account_hint"] = payload.account_hint.strip() or DEFAULT_ACCOUNT_HINT
    if payload.extra_passwords is not None:
        updates["extra_passwords"] = json.dumps([value.strip() for value in payload.extra_passwords if value and value.strip()])
    if updates:
        upsert_local_settings(user.get("user_id"), updates)
    return _load_local_settings_payload(user.get("user_id"))


@router.get("/transactions")
def get_transactions(
    account_id: str | None = None,
    source_group_id: str | None = None,
    source_kind: str | None = None,
    extraction_tool: str | None = None,
    canonical: bool = True,
    start: str | None = Query(None, alias="from"),
    end: str | None = Query(None, alias="to"),
    counterparty: str | None = None,
    user=Depends(get_current_user),
):
    rows = _fetch_transactions(
        user.get("user_id"),
        account_id,
        start,
        end,
        source_group_id=source_group_id,
        extraction_tool=extraction_tool,
        canonical=canonical,
        source_kind=source_kind,
        include_parallel=False,
    )
    alias_rules = _load_alias_rules(user.get("user_id"))
    label_rules = _load_label_rules(user.get("user_id"))
    rows = _enrich_rows(rows, alias_rules)
    rows = _apply_labels(rows, user.get("user_id"), label_rules, alias_rules)
    rows = _attach_manual_groups(rows, user.get("user_id"))
    if counterparty:
        needle = counterparty.lower()
        rows = [
            r
            for r in rows
            if (r.get("counterparty") or "").lower().find(needle) >= 0
            or (r.get("entity_name") or "").lower().find(needle) >= 0
            or (r.get("counterparty_key") or "").lower().find(needle) >= 0
        ]
    return rows


@router.post("/labels/rules")
def create_label_rule(payload: LabelRuleCreate, user=Depends(get_current_user)):
    pattern = payload.pattern.strip()
    category = payload.category.strip()
    if not pattern or not category:
        raise HTTPException(status_code=400, detail="pattern and category are required")
    now = datetime.now(timezone.utc).isoformat()
    rule_id = str(uuid4())
    execute(
        """
        INSERT INTO label_rules (rule_id, user_id, pattern, category, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (rule_id, user.get("user_id"), pattern, category, now),
    )
    return {"rule_id": rule_id, "pattern": pattern, "category": category, "created_at": now}


@router.get("/labels/rules")
def list_label_rules(user=Depends(get_current_user)):
    return fetch_all(
        "SELECT rule_id, pattern, category, created_at FROM label_rules WHERE user_id = ? ORDER BY created_at DESC",
        (user.get("user_id"),),
    )


@router.post("/labels/txns")
def create_txn_label(payload: TxnLabelCreate, user=Depends(get_current_user)):
    txn_key = payload.txn_key.strip()
    category = payload.category.strip()
    if not txn_key or not category:
        raise HTTPException(status_code=400, detail="txn_key and category are required")
    now = datetime.now(timezone.utc).isoformat()
    existing = fetch_one(
        """
        SELECT label_id
        FROM txn_labels
        WHERE user_id = ? AND (txn_key = ? OR row_hash = ?)
        ORDER BY created_at DESC
        LIMIT 1
        """,
        (user.get("user_id"), txn_key, txn_key),
    )
    if existing:
        execute(
            "UPDATE txn_labels SET row_hash = ?, txn_key = ?, category = ?, note = ?, created_at = ? WHERE label_id = ?",
            (txn_key, txn_key, category, payload.note, now, existing["label_id"]),
        )
    else:
        execute(
            """
            INSERT INTO txn_labels (label_id, user_id, row_hash, txn_key, category, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (str(uuid4()), user.get("user_id"), txn_key, txn_key, category, payload.note, now),
        )
    return {"txn_key": txn_key, "category": category, "note": payload.note, "created_at": now}


@router.get("/labels/txns")
def list_txn_labels(txn_key: str | None = None, user=Depends(get_current_user)):
    sql = "SELECT row_hash, txn_key, category, note, created_at FROM txn_labels WHERE user_id = ?"
    params = [user.get("user_id")]
    if txn_key:
        sql += " AND (txn_key = ? OR row_hash = ?)"
        params.extend([txn_key, txn_key])
    sql += " ORDER BY created_at DESC"
    return fetch_all(sql, tuple(params))


@router.post("/transaction_groups")
def create_transaction_group(payload: TransactionGroupCreate, user=Depends(get_current_user)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="name is required")
    now = datetime.now(timezone.utc).isoformat()
    group_id = str(uuid4())
    execute(
        """
        INSERT INTO transaction_groups (group_id, user_id, name, created_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id, name)
        DO UPDATE SET name = excluded.name
        """,
        (group_id, user.get("user_id"), name, now),
    )
    return fetch_one(
        """
        SELECT group_id, name, created_at
        FROM transaction_groups
        WHERE user_id = ? AND name = ?
        """,
        (user.get("user_id"), name),
    )


@router.get("/transaction_groups")
def list_transaction_groups(user=Depends(get_current_user)):
    return fetch_all(
        """
        SELECT
            g.group_id,
            g.name,
            g.created_at,
            COUNT(m.member_id) AS member_count
        FROM transaction_groups g
        LEFT JOIN transaction_group_members m ON m.group_id = g.group_id
        WHERE g.user_id = ?
        GROUP BY g.group_id
        ORDER BY g.name ASC
        """,
        (user.get("user_id"),),
    )


def _get_transaction_group(user_id: str, group_id: str):
    group = fetch_one(
        "SELECT group_id, name, created_at FROM transaction_groups WHERE user_id = ? AND group_id = ?",
        (user_id, group_id),
    )
    if not group:
        raise HTTPException(status_code=404, detail="Transaction group not found")
    return group


@router.post("/transaction_groups/{group_id}/members")
def add_transaction_group_members(
    group_id: str,
    payload: TransactionGroupMembersCreate,
    user=Depends(get_current_user),
):
    user_id = user.get("user_id")
    _get_transaction_group(user_id, group_id)
    txn_keys = []
    seen = set()
    for raw_key in payload.txn_keys:
        key = (raw_key or "").strip()
        if key and key not in seen:
            seen.add(key)
            txn_keys.append(key)
    if not txn_keys:
        raise HTTPException(status_code=400, detail="txn_keys are required")

    placeholders = ",".join(["?"] * len(txn_keys))
    existing = fetch_all(
        f"""
        SELECT txn_key, MAX(ref) AS ref
        FROM transactions
        WHERE user_id = ?
          AND txn_key IN ({placeholders})
          AND COALESCE(source_kind, 'unionbank') IN ('unionbank', 'unionbank_liteparse')
        GROUP BY txn_key
        """,
        (user_id, *txn_keys),
    )
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (str(uuid4()), user_id, group_id, row["txn_key"], row.get("ref"), now)
        for row in existing
        if row.get("txn_key")
    ]
    if rows:
        executemany(
            """
            INSERT OR IGNORE INTO transaction_group_members
                (member_id, user_id, group_id, txn_key, ref, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    return {"group_id": group_id, "requested": len(txn_keys), "matched": len(rows)}


@router.get("/transaction_groups/{group_id}/members")
def list_transaction_group_members(group_id: str, user=Depends(get_current_user)):
    user_id = user.get("user_id")
    _get_transaction_group(user_id, group_id)
    rows = fetch_all(
        """
        SELECT t.*, m.created_at AS grouped_at
        FROM transaction_group_members m
        JOIN transactions t ON t.user_id = m.user_id AND t.txn_key = m.txn_key
        WHERE m.user_id = ? AND m.group_id = ?
          AND COALESCE(t.source_kind, 'unionbank') IN ('unionbank', 'unionbank_liteparse')
        GROUP BY t.txn_key
        ORDER BY t.txn_date ASC, t.description ASC
        """,
        (user_id, group_id),
    )
    return _attach_manual_groups([_serialize(row) for row in rows], user_id)


@router.delete("/transaction_groups/{group_id}/members/{txn_key}")
def remove_transaction_group_member(group_id: str, txn_key: str, user=Depends(get_current_user)):
    user_id = user.get("user_id")
    _get_transaction_group(user_id, group_id)
    cur = execute(
        """
        DELETE FROM transaction_group_members
        WHERE user_id = ? AND group_id = ? AND txn_key = ?
        """,
        (user_id, group_id, txn_key),
    )
    return {"group_id": group_id, "txn_key": txn_key, "removed": cur.rowcount}


@router.get("/transaction_group_suggestions")
def transaction_group_suggestions(
    txn_key: str,
    group_id: str | None = None,
    limit: int = 50,
    user=Depends(get_current_user),
):
    user_id = user.get("user_id")
    if group_id:
        _get_transaction_group(user_id, group_id)
    selected = fetch_one(
        """
        SELECT txn_key, ref, description, debit, credit, signed_amount
        FROM transactions
        WHERE user_id = ? AND txn_key = ?
          AND COALESCE(source_kind, 'unionbank') IN ('unionbank', 'unionbank_liteparse')
        LIMIT 1
        """,
        (user_id, txn_key),
    )
    if not selected:
        raise HTTPException(status_code=404, detail="Transaction not found")

    selected_ref = (selected.get("ref") or "").strip()
    max_rows = max(1, min(limit, 200))

    def membership_exclusion() -> tuple[str, list]:
        if not group_id:
            return "", []
        return (
            """
            AND NOT EXISTS (
                SELECT 1
                FROM transaction_group_members m
                WHERE m.user_id = transactions.user_id
                  AND m.group_id = ?
                  AND m.txn_key = transactions.txn_key
            )
            """,
            [group_id],
        )

    rows = []
    reason = "same_counterparty_direction"
    if selected_ref:
        exclusion_sql, exclusion_params = membership_exclusion()
        rows = fetch_all(
            f"""
            SELECT *
            FROM transactions
            WHERE user_id = ?
              AND COALESCE(source_kind, 'unionbank') IN ('unionbank', 'unionbank_liteparse')
              AND COALESCE(ref, '') = ?
              AND txn_key != ?
              {exclusion_sql}
            GROUP BY txn_key
            ORDER BY txn_date ASC, source_kind ASC, extraction_tool ASC
            LIMIT ?
            """,
            (user_id, selected_ref, txn_key, *exclusion_params, max_rows),
        )
        if rows:
            reason = "same_ref"

    if not rows:
        selected_counterparty = _counterparty_key_for_row(selected)
        selected_direction = _direction_key(selected)
        if selected_counterparty:
            exclusion_sql, exclusion_params = membership_exclusion()
            candidates = fetch_all(
                f"""
                SELECT *
                FROM transactions
                WHERE user_id = ?
                  AND COALESCE(source_kind, 'unionbank') IN ('unionbank', 'unionbank_liteparse')
                  AND txn_key != ?
                  {exclusion_sql}
                GROUP BY txn_key
                ORDER BY txn_date DESC, source_kind ASC, extraction_tool ASC
                LIMIT 1000
                """,
                (user_id, txn_key, *exclusion_params),
            )
            rows = [
                row
                for row in candidates
                if _counterparty_key_for_row(row) == selected_counterparty
                and _direction_key(row) == selected_direction
            ][:max_rows]

    output = _attach_manual_groups([_serialize(row) for row in rows], user_id)
    return {"reason": reason, "ref": selected_ref or None, "rows": output}


@router.post("/aliases/counterparties")
def create_counterparty_alias(payload: CounterpartyAliasCreate, user=Depends(get_current_user)):
    pattern = payload.pattern.strip()
    canonical = payload.canonical.strip()
    if not pattern or not canonical:
        raise HTTPException(status_code=400, detail="pattern and canonical are required")
    entity = _get_or_create_entity(
        user.get("user_id"),
        canonical,
        payload.bucket_id,
        payload.kind,
    )
    now = datetime.now(timezone.utc).isoformat()
    alias_id = str(uuid4())
    execute(
        """
        INSERT INTO counterparty_aliases (alias_id, user_id, pattern, canonical, entity_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (alias_id, user.get("user_id"), pattern, canonical, entity.get("entity_id"), now),
    )
    return {
        "alias_id": alias_id,
        "pattern": pattern,
        "canonical": canonical,
        "entity_id": entity.get("entity_id"),
        "entity_name": entity.get("canonical_name"),
        "bucket_id": entity.get("bucket_id"),
        "bucket_key": entity.get("bucket_key"),
        "bucket_label": entity.get("bucket_label"),
        "kind": entity.get("kind"),
        "created_at": now,
    }


@router.post("/aliases/counterparties/bulk")
def create_counterparty_aliases_bulk(payload: CounterpartyAliasBulkCreate, user=Depends(get_current_user)):
    canonical = payload.canonical.strip()
    patterns = [p.strip() for p in payload.patterns if p and p.strip()]
    if not canonical or not patterns:
        raise HTTPException(status_code=400, detail="canonical and patterns are required")
    entity = _get_or_create_entity(
        user.get("user_id"),
        canonical,
        payload.bucket_id,
        payload.kind,
    )
    now = datetime.now(timezone.utc).isoformat()
    rows = [
        (str(uuid4()), user.get("user_id"), pattern, canonical, entity.get("entity_id"), now)
        for pattern in patterns
    ]
    executemany(
        """
        INSERT INTO counterparty_aliases (alias_id, user_id, pattern, canonical, entity_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    return {
        "created": len(rows),
        "canonical": canonical,
        "entity_id": entity.get("entity_id"),
        "bucket_id": entity.get("bucket_id"),
        "bucket_key": entity.get("bucket_key"),
        "bucket_label": entity.get("bucket_label"),
        "kind": entity.get("kind"),
    }


@router.get("/aliases/counterparties")
def list_counterparty_aliases(user=Depends(get_current_user)):
    return fetch_all(
        """
        SELECT
            a.alias_id,
            a.pattern,
            COALESCE(e.canonical_name, a.canonical) AS canonical,
            a.entity_id,
            e.kind,
            b.bucket_id,
            b.bucket_key,
            b.label AS bucket_label,
            a.created_at
        FROM counterparty_aliases a
        LEFT JOIN counterparty_entities e ON e.entity_id = a.entity_id
        LEFT JOIN analysis_buckets b ON b.bucket_id = e.bucket_id
        WHERE a.user_id = ?
        ORDER BY a.created_at DESC
        """,
        (user.get("user_id"),),
    )


@router.post("/buckets")
def create_bucket(payload: BucketCreate, user=Depends(get_current_user)):
    bucket_key = payload.bucket_key.strip().lower()
    if not bucket_key:
        raise HTTPException(status_code=400, detail="bucket_key is required")
    label = (payload.label or bucket_key).strip()
    now = datetime.now(timezone.utc).isoformat()
    bucket_id = str(uuid4())
    execute(
        """
        INSERT INTO analysis_buckets (bucket_id, user_id, bucket_key, label, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, bucket_key)
        DO UPDATE SET label = excluded.label
        """,
        (bucket_id, user.get("user_id"), bucket_key, label, now),
    )
    bucket = fetch_one(
        """
        SELECT bucket_id, bucket_key, label, created_at
        FROM analysis_buckets
        WHERE user_id = ? AND bucket_key = ?
        """,
        (user.get("user_id"), bucket_key),
    )
    return bucket


@router.get("/buckets")
def list_buckets(user=Depends(get_current_user)):
    return fetch_all(
        """
        SELECT bucket_id, bucket_key, label, created_at
        FROM analysis_buckets
        WHERE user_id = ?
        ORDER BY label ASC, created_at DESC
        """,
        (user.get("user_id"),),
    )


@router.post("/entities")
def create_entity(payload: EntityCreate, user=Depends(get_current_user)):
    entity = _get_or_create_entity(
        user.get("user_id"),
        payload.canonical_name,
        payload.bucket_id,
        payload.kind,
    )
    return entity


@router.get("/entities")
def list_entities(user=Depends(get_current_user)):
    return fetch_all(
        """
        SELECT
            e.entity_id,
            e.canonical_name,
            e.bucket_id,
            e.kind,
            e.created_at,
            b.bucket_key,
            b.label AS bucket_label
        FROM counterparty_entities e
        LEFT JOIN analysis_buckets b ON b.bucket_id = e.bucket_id
        WHERE e.user_id = ?
        ORDER BY e.canonical_name ASC
        """,
        (user.get("user_id"),),
    )


@router.get("/alerts")
def get_alerts(severity: str | None = None, user=Depends(get_current_user)):
    sql = "SELECT * FROM alerts WHERE user_id = ?"
    params = [user.get("user_id")]
    if severity:
        sql += " AND severity = ?"
        params.append(severity)
    sql += " ORDER BY created_at DESC"
    alerts = fetch_all(sql, tuple(params))
    return [_serialize(a) for a in alerts]


@router.get("/pages")
def get_pages(statement_id: str, user=Depends(get_current_user)):
    pages = fetch_all(
        """
        SELECT p.*
        FROM pages p
        JOIN statements s ON s.statement_id = p.statement_id
        WHERE p.statement_id = ?
          AND s.user_id = ?
        ORDER BY p.page_no ASC
        """,
        (statement_id, user.get("user_id")),
    )
    txns = fetch_all(
        """
        SELECT
            txn_id, statement_id, txn_key, txn_date, value_date, description,
            debit, credit, signed_amount, balance, currency, ref,
            source_page, source_row_idx, source_kind, group_id, extraction_tool,
            raw, extraction
        FROM transactions
        WHERE statement_id = ?
          AND user_id = ?
        ORDER BY source_page ASC, source_row_idx ASC, txn_date ASC
        """,
        (statement_id, user.get("user_id")),
    )
    rows_by_page: dict[int, list[dict]] = defaultdict(list)
    for txn in txns:
        page_no = int(txn.get("source_page") or 0)
        rows_by_page[page_no].append(_serialize(txn))

    output = []
    for page in pages:
        doc = _serialize(page)
        page_no = int(doc.get("page_no") or 0)
        doc["extracted_rows"] = rows_by_page.get(page_no, [])
        output.append(doc)
    return output


@router.get("/analytics/monthly", response_model=MonthlyAnalytics)
def analytics_monthly(account_id: str | None = None, user=Depends(get_current_user)):
    rows = _fetch_transactions(user.get("user_id"), account_id, None, None)
    points = monthly_aggregates(rows)
    earliest, latest, missing = missing_months(rows)
    return {
        "account_id": account_id or "default",
        "points": points,
        "missing_months": missing,
        "earliest_date": earliest,
        "latest_date": latest,
    }


@router.get("/analytics/charts")
def analytics_charts(account_id: str | None = None, user=Depends(get_current_user)):
    rows = _fetch_transactions(user.get("user_id"), account_id, None, None)
    monthly = monthly_with_gaps(rows)
    balance = balance_trend(rows)
    return {
        "monthly": to_echarts_monthly(monthly),
        "balance": to_echarts_balance(balance),
    }


@router.get("/analytics/flow")
def analytics_flow(
    interval: str = "month",
    account_id: str | None = None,
    user=Depends(get_current_user),
):
    rows = _fetch_transactions(user.get("user_id"), account_id, None, None)
    points = flow_by_interval(rows, interval)
    return {"interval": interval, "chart": to_echarts_flow(points)}


@router.get("/analytics/txn_types")
def analytics_txn_types(
    account_id: str | None = None,
    start: str | None = Query(None, alias="from"),
    end: str | None = Query(None, alias="to"),
    user=Depends(get_current_user),
):
    rows = _fetch_transactions(user.get("user_id"), account_id, start, end)
    alias_rules = _load_alias_rules(user.get("user_id"))
    rows = _enrich_rows(rows, alias_rules)
    totals = defaultdict(lambda: {"count": 0, "debit": 0.0, "credit": 0.0})
    for row in rows:
        key = row.get("txn_type") or "OTHER"
        totals[key]["count"] += 1
        totals[key]["debit"] += float(row.get("debit") or 0.0)
        totals[key]["credit"] += float(row.get("credit") or 0.0)
    output = []
    for key, stats in totals.items():
        output.append({"type": key, **stats})
    output.sort(key=lambda x: x["count"], reverse=True)
    return output


@router.get("/analytics/counterparties")
def analytics_counterparties(
    direction: str = "both",
    sort: str = "count",
    limit: int = 10,
    account_id: str | None = None,
    start: str | None = Query(None, alias="from"),
    end: str | None = Query(None, alias="to"),
    user=Depends(get_current_user),
):
    rows = _fetch_transactions(user.get("user_id"), account_id, start, end)
    alias_rules = _load_alias_rules(user.get("user_id"))
    rows = _enrich_rows(rows, alias_rules)

    totals = defaultdict(lambda: {"count": 0, "debit": 0.0, "credit": 0.0})
    for row in rows:
        name = row.get("entity_name") or row.get("counterparty_key") or row.get("counterparty") or "Unknown"
        totals[name]["count"] += 1
        totals[name]["debit"] += float(row.get("debit") or 0.0)
        totals[name]["credit"] += float(row.get("credit") or 0.0)
        if row.get("entity_name"):
            totals[name]["entity_id"] = row.get("entity_id")
            totals[name]["entity_name"] = row.get("entity_name")
            totals[name]["bucket_id"] = row.get("bucket_id")
            totals[name]["bucket_key"] = row.get("bucket_key")
            totals[name]["bucket_label"] = row.get("bucket_label")
            totals[name]["entity_kind"] = row.get("entity_kind")

    output = []
    for name, stats in totals.items():
        output.append({"counterparty": name, **stats, "net": stats["credit"] - stats["debit"]})

    sort_key = "count"
    if direction == "credit":
        sort_key = "credit"
    elif direction == "debit":
        sort_key = "debit"
    elif sort in {"count", "credit", "debit", "net"}:
        sort_key = sort

    output.sort(key=lambda x: x[sort_key], reverse=True)
    return output[: max(limit, 1)]


@router.get("/analytics/counterparty/series")
def analytics_counterparty_series(
    counterparty: str,
    interval: str = "month",
    account_id: str | None = None,
    start: str | None = Query(None, alias="from"),
    end: str | None = Query(None, alias="to"),
    user=Depends(get_current_user),
):
    rows = _fetch_transactions(user.get("user_id"), account_id, start, end)
    alias_rules = _load_alias_rules(user.get("user_id"))
    rows = _enrich_rows(rows, alias_rules)

    needle = counterparty.lower()
    filtered = []
    for row in rows:
        name = (row.get("entity_name") or row.get("counterparty_key") or row.get("counterparty") or "").lower()
        if needle and needle in name:
            filtered.append(row)

    buckets = defaultdict(lambda: {"debit": 0.0, "credit": 0.0})
    for row in filtered:
        txn_date = row.get("txn_date")
        if not txn_date:
            continue
        if interval == "day":
            key = txn_date[:10]
        elif interval == "week":
            try:
                dt = datetime.fromisoformat(txn_date)
                iso_year, iso_week, _ = dt.isocalendar()
                key = f"{iso_year}-W{iso_week:02d}"
            except ValueError:
                continue
        else:
            key = txn_date[:7]
        buckets[key]["debit"] += float(row.get("debit") or 0.0)
        buckets[key]["credit"] += float(row.get("credit") or 0.0)

    series = []
    for key, stats in buckets.items():
        series.append({"period": key, "debit": stats["debit"], "credit": stats["credit"], "net": stats["credit"] - stats["debit"]})
    series.sort(key=lambda x: x["period"])
    return {"counterparty": counterparty, "interval": interval, "points": series}


@router.get("/analytics/counterparty_alias_candidates")
def analytics_counterparty_alias_candidates(
    limit: int = 15,
    account_id: str | None = None,
    start: str | None = Query(None, alias="from"),
    end: str | None = Query(None, alias="to"),
    user=Depends(get_current_user),
):
    rows = _fetch_transactions(user.get("user_id"), account_id, start, end)
    alias_rules = _load_alias_rules(user.get("user_id"))
    rows = _enrich_rows(rows, alias_rules)

    groups = defaultdict(set)
    counts = Counter()
    for row in rows:
        if row.get("entity_name"):
            continue
        name = row.get("counterparty") or row.get("counterparty_key")
        key = alias_key(name)
        if not key or not name:
            continue
        groups[key].add(name)
        counts[key] += 1

    output = []
    for key, variants in groups.items():
        if len(variants) < 2:
            continue
        output.append({"alias_key": key, "count": counts[key], "variants": sorted(variants)})
    output.sort(key=lambda x: x["count"], reverse=True)
    return output[: max(limit, 1)]


@router.get("/analytics/statement_metrics")
def analytics_statement_metrics(user=Depends(get_current_user)):
    statements = fetch_all(
        "SELECT statement_id, filename, created_at FROM statements WHERE user_id = ? ORDER BY created_at DESC",
        (user.get("user_id"),),
    )
    if not statements:
        return []

    txn_rows = fetch_all(
        "SELECT statement_id, description, debit, credit, txn_date FROM transactions WHERE user_id = ?",
        (user.get("user_id"),),
    )
    page_rows = fetch_all(
        "SELECT statement_id, llm_meta FROM pages WHERE statement_id IN (%s)"
        % ",".join(["?"] * len(statements)),
        tuple(s["statement_id"] for s in statements),
    )

    alias_rules = _load_alias_rules(user.get("user_id"))

    txn_stats = defaultdict(lambda: {"txn_count": 0, "debit": 0.0, "credit": 0.0})
    top_creditor = defaultdict(lambda: defaultdict(float))
    top_debitor = defaultdict(lambda: defaultdict(float))
    txn_rows = _enrich_rows(txn_rows, alias_rules)
    for row in txn_rows:
        sid = row.get("statement_id")
        txn_stats[sid]["txn_count"] += 1
        txn_stats[sid]["debit"] += float(row.get("debit") or 0.0)
        txn_stats[sid]["credit"] += float(row.get("credit") or 0.0)
        key = row.get("entity_name") or row.get("counterparty_key") or row.get("counterparty") or "Unknown"
        if row.get("credit"):
            top_creditor[sid][key] += float(row.get("credit") or 0.0)
        if row.get("debit"):
            top_debitor[sid][key] += float(row.get("debit") or 0.0)

    page_stats = defaultdict(lambda: {"page_count": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cost": 0.0})
    for row in page_rows:
        sid = row.get("statement_id")
        page_stats[sid]["page_count"] += 1
        llm_meta = {}
        try:
            llm_meta = json.loads(row.get("llm_meta") or "{}")
        except json.JSONDecodeError:
            llm_meta = {}
        page_stats[sid]["input_tokens"] += int(llm_meta.get("input_tokens") or 0)
        page_stats[sid]["output_tokens"] += int(llm_meta.get("output_tokens") or 0)
        page_stats[sid]["total_tokens"] += int(llm_meta.get("total_tokens") or (llm_meta.get("input_tokens") or 0) + (llm_meta.get("output_tokens") or 0))
        page_stats[sid]["cost"] += float(llm_meta.get("cost") or 0.0)

    output = []
    for stmt in statements:
        sid = stmt["statement_id"]
        credit_map = top_creditor[sid]
        debit_map = top_debitor[sid]
        top_credit = max(credit_map.items(), key=lambda x: x[1], default=(None, 0.0))
        top_debit = max(debit_map.items(), key=lambda x: x[1], default=(None, 0.0))
        output.append(
            {
                **stmt,
                **txn_stats[sid],
                **page_stats[sid],
                "top_creditor": top_credit[0],
                "top_creditor_amount": top_credit[1],
                "top_debitor": top_debit[0],
                "top_debitor_amount": top_debit[1],
            }
        )
    return output


@router.get("/analytics/extraction")
def analytics_extraction(statement_id: str | None = None, user=Depends(get_current_user)):
    sql = """
        SELECT
            p.statement_id,
            p.page_no,
            p.llm_meta,
            p.raw_json,
            s.filename,
            s.source_kind,
            s.group_id,
            s.extraction_tool
        FROM pages p
        JOIN statements s ON s.statement_id = p.statement_id
        WHERE s.user_id = ?
    """
    params = [user.get("user_id")]
    if statement_id:
        sql += " AND p.statement_id = ?"
        params.append(statement_id)
    sql += " ORDER BY s.created_at DESC, p.page_no ASC"

    rows = fetch_all(sql, tuple(params))
    output = []
    for row in rows:
        llm_meta = {}
        raw = {}
        try:
            llm_meta = json.loads(row.get("llm_meta") or "{}")
        except json.JSONDecodeError:
            pass
        try:
            raw = json.loads(row.get("raw_json") or "{}")
        except json.JSONDecodeError:
            pass
        warnings = raw.get("warnings") or []
        output.append(
            {
                "statement_id": row.get("statement_id"),
                "filename": row.get("filename"),
                "source_kind": row.get("source_kind"),
                "group_id": row.get("group_id"),
                "extraction_tool": row.get("extraction_tool") or "openai",
                "page_no": row.get("page_no"),
                "warnings_count": len(warnings),
                "llm_meta": llm_meta,
            }
        )
    return output
