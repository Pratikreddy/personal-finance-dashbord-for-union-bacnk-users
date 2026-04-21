from __future__ import annotations

import os
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path


def _db_path() -> Path:
    base_dir = Path(__file__).resolve().parents[1]
    env_path = base_dir / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key, value)
    return Path(os.getenv("SQLITE_PATH", str(base_dir / "data" / "app.db")))


TYPE_PATTERNS = (
    ("UPI", "UPI"),
    ("NEFT", "NEFT"),
    ("IMPS", "IMPS"),
    ("RTGS", "RTGS"),
    ("ATM", "ATM"),
    ("POS", "CARD"),
    ("CARD", "CARD"),
    ("CASH", "CASH"),
    ("CHEQUE", "CHEQUE"),
    ("CHQ", "CHEQUE"),
)
TOKEN_STOPWORDS = {
    "UPI",
    "UPIAR",
    "UPIAB",
    "NEFT",
    "IMPS",
    "RTGS",
    "DR",
    "CR",
    "PYTM",
    "PAYTM",
    "UBIN",
    "HDFC",
    "ICIC",
    "ICI",
    "YESB",
    "SBIN",
    "AXIS",
    "KOTAK",
    "SBI",
    "BANK",
    "POS",
    "ATM",
    "CARD",
}


def _txn_type(desc: str | None) -> str:
    text = (desc or "").upper()
    for pattern, label in TYPE_PATTERNS:
        if pattern in text:
            return label
    return "OTHER"


def _extract_counterparty(desc: str | None) -> str | None:
    if not desc:
        return None
    parts = [p.strip() for p in desc.split("/") if p.strip()]
    for idx, part in enumerate(parts):
        if part.upper() in {"DR", "CR"} and idx + 1 < len(parts):
            candidate = parts[idx + 1].strip()
            if candidate:
                return candidate
    tokens = re.split(r"[\s/:-]+", desc)
    for token in tokens:
        cleaned = re.sub(r"[^A-Za-z0-9]", "", token)
        if len(cleaned) < 4:
            continue
        if cleaned.upper() in TOKEN_STOPWORDS:
            continue
        if cleaned.isdigit():
            continue
        return cleaned
    return None


def _normalize_name(name: str | None) -> str | None:
    if not name:
        return None
    text = re.sub(r"[^A-Za-z0-9]", " ", name.upper())
    text = re.sub(r"\d+", " ", text)
    text = " ".join([t for t in text.split() if t not in TOKEN_STOPWORDS])
    return text.strip() or None


def main():
    db_path = _db_path()
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    user = cur.execute(
        "SELECT user_id FROM users WHERE email = ?",
        ("ps41066@gmail.com",),
    ).fetchone()
    if not user:
        print("user not found")
        return
    user_id = user["user_id"]

    rows = cur.execute(
        """
        SELECT txn_date, description, debit, credit
        FROM transactions
        WHERE user_id = ?
        """,
        (user_id,),
    ).fetchall()

    type_counts = Counter()
    credit_totals = defaultdict(float)
    debit_totals = defaultdict(float)
    name_variants = defaultdict(set)

    for row in rows:
        desc = row["description"]
        txn_type = _txn_type(desc)
        type_counts[txn_type] += 1

        counterparty = _extract_counterparty(desc)
        norm = _normalize_name(counterparty)
        if counterparty and norm:
            name_variants[norm].add(counterparty)

        credit = row["credit"] or 0.0
        debit = row["debit"] or 0.0
        if counterparty:
            credit_totals[counterparty] += credit
            debit_totals[counterparty] += debit

    print("Top txn types:")
    for label, count in type_counts.most_common(10):
        print(f"  {label}: {count}")

    print("\nTop creditors (by total credit):")
    for name, total in sorted(credit_totals.items(), key=lambda x: x[1], reverse=True)[:10]:
        print(f"  {name}: {total:.2f}")

    print("\nTop debitors (by total debit):")
    for name, total in sorted(debit_totals.items(), key=lambda x: x[1], reverse=True)[:10]:
        print(f"  {name}: {total:.2f}")

    print("\nAlias candidates (normalized -> variants, count):")
    alias_candidates = sorted(
        ((norm, variants) for norm, variants in name_variants.items() if len(variants) > 1),
        key=lambda x: len(x[1]),
        reverse=True,
    )
    for norm, variants in alias_candidates[:15]:
        variants_list = sorted(variants)
        print(f"  {norm}: {len(variants_list)} -> {', '.join(variants_list[:6])}")


if __name__ == "__main__":
    main()
