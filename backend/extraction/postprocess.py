from __future__ import annotations

from datetime import datetime

from backend.utils.hashing import row_hash, txn_key

JUNK_DESCRIPTIONS = {"linked or not", "y", "n"}


def _parse_amount(value):
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).replace(",", "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_date(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def normalize_pages(pages, user_id: str, account_id: str, statement_id: str):
    rows = []
    for page in pages:
        for idx, row in enumerate(page.rows):
            txn_date = _parse_date(row.txn_date)
            value_date = _parse_date(row.value_date)
            debit = _parse_amount(row.debit)
            credit = _parse_amount(row.credit)
            balance = _parse_amount(row.balance)
            record = {
                "user_id": user_id,
                "account_id": account_id,
                "statement_id": statement_id,
                "txn_date": txn_date,
                "value_date": value_date,
                "description": row.description.strip() if row.description else "",
                "debit": debit or 0.0,
                "credit": credit or 0.0,
                "balance": balance,
                "currency": "INR",
                "ref": row.ref,
                "source_page": page.page_no,
                "source_row_idx": idx,
                "raw": row.model_dump(),
                "extraction": {"warnings": page.warnings},
            }
            desc = record["description"].strip().lower()
            if desc in JUNK_DESCRIPTIONS:
                continue
            if not record["txn_date"] and not record["debit"] and not record["credit"]:
                continue
            record["signed_amount"] = float(record["credit"] or 0.0) - float(record["debit"] or 0.0)
            record["txn_key"] = txn_key(
                account_id,
                record["txn_date"],
                record["signed_amount"],
                record["description"],
                record["balance"],
                record["ref"],
            )
            record["row_hash"] = row_hash(
                user_id,
                account_id,
                record["txn_date"] or "",
                record["description"],
                str(record["debit"]),
                str(record["credit"]),
                str(record["balance"] or ""),
            )
            rows.append(record)
    return rows
