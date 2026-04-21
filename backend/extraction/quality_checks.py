from __future__ import annotations

from datetime import datetime

from backend.utils.hashing import sha256_text

COLUMN_SYNONYMS = {
    "sl": "serial",
    "sno": "serial",
    "s no": "serial",
    "s.no": "serial",
    "s.no.": "serial",
    "serial no": "serial",
    "date": "date",
    "txn date": "date",
    "transaction date": "date",
    "particulars": "description",
    "description": "description",
    "remarks": "description",
    "narration": "description",
    "withdrawal": "debit",
    "debit": "debit",
    "amount dr": "debit",
    "amountdr": "debit",
    "deposit": "credit",
    "credit": "credit",
    "amount cr": "credit",
    "amountcr": "credit",
    "balance": "balance",
    "balance rs": "balance",
    "balance rs.": "balance",
    "balance rs )": "balance",
    "chq num": "ref",
    "cheque no": "ref",
    "ref": "ref",
    "transaction id": "ref",
}

NON_TRANSACTION_HINTS = {
    "scheme type",
    "account number",
    "account open date",
    "sanctioned limit rs",
    "outstanding rs",
    "overdue rs",
    "asset class",
    "roi",
}


def canonicalize_column_name(value: str) -> str:
    normalized = " ".join(value.strip().lower().replace("_", " ").replace("(", " ").replace(")", " ").replace(".", " ").split())
    return COLUMN_SYNONYMS.get(normalized, normalized)


def canonical_columns(columns) -> list[str]:
    return [canonicalize_column_name(col) for col in (columns or []) if col and col.strip()]


def is_transaction_page(page) -> bool:
    columns = set(canonical_columns(getattr(page, "columns", []) or []))
    if not columns:
        return bool(getattr(page, "rows", []))
    if NON_TRANSACTION_HINTS & columns:
        return False
    return "date" in columns and "description" in columns


def _month_range(start: datetime, end: datetime):
    months = []
    cur = datetime(start.year, start.month, 1)
    end_m = datetime(end.year, end.month, 1)
    while cur <= end_m:
        months.append(cur.strftime("%Y-%m"))
        year = cur.year + (cur.month // 12)
        month = 1 if cur.month == 12 else cur.month + 1
        cur = datetime(year, month, 1)
    return months


def missing_months(rows):
    dates = [r.get("txn_date") for r in rows if r.get("txn_date")]
    if not dates:
        return None, None, []
    parsed = [datetime.fromisoformat(d) for d in dates]
    earliest = min(parsed)
    latest = max(parsed)
    all_months = set(_month_range(earliest, latest))
    present = set(d[:7] for d in dates)
    missing = sorted(list(all_months - present))
    return earliest.date().isoformat(), latest.date().isoformat(), missing


def column_mismatch(pages, allowed_signatures):
    alerts = []
    new_signatures = []
    if not allowed_signatures:
        for page in pages:
            signature = sha256_text("|".join(canonical_columns(page.columns)))
            new_signatures.append(signature)
        return alerts, new_signatures
    grouped = {}
    for page in pages:
        columns = canonical_columns(page.columns)
        signature = sha256_text("|".join(columns))
        if signature not in allowed_signatures:
            grouped.setdefault(signature, {"pages": [], "columns": columns})
            grouped[signature]["pages"].append(page.page_no)
            new_signatures.append(signature)
    for signature, group in grouped.items():
        alerts.append(
            {
                "type": "column_mismatch",
                "message": "Unexpected column layout detected",
                "pages": group["pages"],
                "columns": group["columns"],
                "signature": signature,
            }
        )
    return alerts, new_signatures


def row_count_alerts(pages, min_rows: int = 3):
    alerts = []
    for page in pages:
        if not is_transaction_page(page):
            continue
        if len(page.rows) < min_rows:
            alerts.append(
                {
                    "type": "under_extraction",
                    "message": "Very few rows extracted on page",
                    "page_no": page.page_no,
                    "row_count": len(page.rows),
                }
            )
    return alerts


def duplicate_row_hashes(rows):
    seen = set()
    dups = []
    for row in rows:
        rh = row.get("row_hash")
        if not rh:
            continue
        if rh in seen:
            dups.append(rh)
        seen.add(rh)
    return dups


def date_parse_sanity(rows, threshold: float = 0.3):
    if not rows:
        return False
    invalid = [r for r in rows if not r.get("txn_date")]
    ratio = len(invalid) / max(len(rows), 1)
    return ratio > threshold
