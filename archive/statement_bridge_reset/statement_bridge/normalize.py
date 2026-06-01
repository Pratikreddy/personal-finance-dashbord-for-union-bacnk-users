from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from statement_bridge.types import RawTransaction, StatementMeta, Transaction

DATE_FORMATS = (
    "%Y-%m-%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%d-%b-%Y",
    "%d %b %Y",
    "%d-%B-%Y",
    "%d %B %Y",
)
PARTIAL_DATE_FORMATS = ("%d-%m", "%d/%m", "%d-%b", "%d %b")


def clean_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).replace("\n", " ").split())


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "statement"


def sanitize_account_key(account_number: str | None) -> str:
    text = re.sub(r"[^A-Za-z0-9]", "", account_number or "").upper()
    return text or "default"


def parse_amount(value: str | None) -> Decimal | None:
    text = clean_text(value)
    if not text:
        return None
    negative = False
    if "(" in text and ")" in text:
        negative = True
    cleaned = (
        text.replace(",", "")
        .replace("(", "")
        .replace(")", "")
        .replace("CR", "")
        .replace("DR", "")
        .replace("INR", "")
        .replace("Rs.", "")
        .replace("Rs", "")
        .replace("₹", "")
        .strip()
    )
    cleaned = cleaned.rstrip("-").lstrip("+")
    if not cleaned:
        return None
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def parse_date(value: str | None, meta: StatementMeta) -> date | None:
    text = clean_text(value)
    if not text:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    years: list[int] = []
    if meta.period_start:
        years.append(meta.period_start.year)
    if meta.period_end and meta.period_end.year not in years:
        years.append(meta.period_end.year)
    for fmt in PARTIAL_DATE_FORMATS:
        for year in years:
            try:
                candidate = datetime.strptime(f"{text}-{year}", f"{fmt}-%Y").date()
            except ValueError:
                continue
            if meta.period_start and meta.period_end:
                if meta.period_start <= candidate <= meta.period_end:
                    return candidate
                alt = candidate.replace(year=meta.period_end.year)
                if meta.period_start <= alt <= meta.period_end:
                    return alt
            return candidate
    return None


def make_statement_id(source_name: str, meta: StatementMeta) -> str:
    base = "|".join(
        [
            source_name,
            meta.account_key,
            meta.period_start.isoformat() if meta.period_start else "",
            meta.period_end.isoformat() if meta.period_end else "",
        ]
    )
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


def make_fitid(account_key: str, txn_date: date, amount: Decimal, description: str, balance: Decimal | None) -> str:
    parts = [
        account_key,
        txn_date.isoformat(),
        f"{amount:.2f}",
        clean_text(description),
        "" if balance is None else f"{balance:.2f}",
    ]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()


def normalize_transactions(raw_rows: list[RawTransaction], meta: StatementMeta) -> tuple[list[Transaction], list[str]]:
    statement_id = make_statement_id(meta.source_name, meta)
    warnings: list[str] = []
    transactions: list[Transaction] = []
    for row in raw_rows:
        txn_date = parse_date(row.txn_date, meta)
        if txn_date is None:
            warnings.append(f"Skipped row with unreadable date: {row.txn_date!r}")
            continue

        debit = parse_amount(row.debit)
        credit = parse_amount(row.credit)
        amount = parse_amount(row.amount)
        marker = clean_text(row.marker).upper()
        if debit is not None:
            signed_amount = -abs(debit)
        elif credit is not None:
            signed_amount = abs(credit)
        elif amount is not None:
            signed_amount = amount
            if marker in {"DR", "DEBIT", "WDR"}:
                signed_amount = -abs(amount)
            elif marker in {"CR", "CREDIT", "DEP"}:
                signed_amount = abs(amount)
        else:
            warnings.append(f"Skipped row with no amount: {row.description!r}")
            continue

        description = clean_text(row.description)
        if not description:
            warnings.append(f"Skipped row with no description on {txn_date.isoformat()}")
            continue

        balance = parse_amount(row.balance)
        trntype = "CREDIT" if signed_amount >= 0 else "DEBIT"
        fitid = make_fitid(meta.account_key, txn_date, signed_amount, description, balance)
        transactions.append(
            Transaction(
                account_key=meta.account_key,
                statement_id=statement_id,
                txn_date=txn_date,
                description=description,
                amount=signed_amount,
                balance=balance,
                currency=meta.currency,
                memo=clean_text(row.memo) or None,
                fitid=fitid,
                trntype=trntype,
            )
        )

    transactions.sort(key=lambda txn: (txn.txn_date, txn.fitid))
    if transactions:
        if meta.period_start is None:
            meta.period_start = transactions[0].txn_date
        if meta.period_end is None:
            meta.period_end = transactions[-1].txn_date
    return transactions, warnings

