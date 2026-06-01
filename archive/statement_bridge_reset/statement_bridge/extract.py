from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re

import pdfplumber

from statement_bridge.normalize import clean_text, normalize_transactions, sanitize_account_key
from statement_bridge.types import RawTransaction, StatementMeta, StatementParseResult

HEADER_ALIASES = {
    "date": "date",
    "txn date": "date",
    "transaction date": "date",
    "particulars": "description",
    "description": "description",
    "remarks": "description",
    "narration": "description",
    "transaction id": "memo",
    "ref": "memo",
    "chq num": "memo",
    "cheque no": "memo",
    "withdrawal": "debit",
    "debit": "debit",
    "withdrawals": "debit",
    "deposit": "credit",
    "credit": "credit",
    "deposits": "credit",
    "amount": "amount",
    "amount rs": "amount",
    "balance": "balance",
    "balance rs": "balance",
    "dr/cr": "marker",
    "cr/dr": "marker",
    "crdr": "marker",
    "drcr": "marker",
}
TABLE_SETTINGS = (
    {"vertical_strategy": "lines", "horizontal_strategy": "lines"},
    {"vertical_strategy": "text", "horizontal_strategy": "text"},
    {"vertical_strategy": "lines", "horizontal_strategy": "text"},
)
ACCOUNT_PATTERNS = (
    re.compile(r"(?i)\baccount(?: number| no)?\s*[:\-]?\s*([A-Z0-9X]{8,})"),
    re.compile(r"(?i)\bacct(?: number| no| id)?\s*[:\-]?\s*([A-Z0-9X]{8,})"),
)
PERIOD_PATTERNS = (
    re.compile(
        r"(?is)(?:statement period|period|from)\D{0,20}"
        r"(\d{2}[/-]\d{2}[/-]\d{4}|\d{2}[- ][A-Za-z]{3,9}[- ]\d{4})"
        r".{0,40}?(?:to|till|-)\D{0,20}"
        r"(\d{2}[/-]\d{2}[/-]\d{4}|\d{2}[- ][A-Za-z]{3,9}[- ]\d{4})"
    ),
)
SOURCE_ACCOUNT_PATTERN = re.compile(r"([A-Z0-9X]{8,})")


def canonicalize_header(value: str | None) -> str:
    text = clean_text(value).lower()
    text = text.replace(".", " ").replace("(", " ").replace(")", " ")
    text = " ".join(text.split())
    return HEADER_ALIASES.get(text, text)


def _parse_meta_date(text: str | None):
    from statement_bridge.normalize import parse_date

    dummy = StatementMeta(source_name="meta")
    return parse_date(text, dummy)


def extract_metadata(text: str, source_name: str) -> StatementMeta:
    meta = StatementMeta(source_name=source_name)
    for pattern in ACCOUNT_PATTERNS:
        match = pattern.search(text)
        if match:
            meta.account_number = match.group(1)
            meta.account_key = sanitize_account_key(meta.account_number)
            break
    if meta.account_number is None:
        match = SOURCE_ACCOUNT_PATTERN.search(Path(source_name).stem.upper())
        if match:
            meta.account_number = match.group(1)
            meta.account_key = sanitize_account_key(meta.account_number)
    for pattern in PERIOD_PATTERNS:
        match = pattern.search(text)
        if match:
            meta.period_start = _parse_meta_date(match.group(1))
            meta.period_end = _parse_meta_date(match.group(2))
            if meta.period_start or meta.period_end:
                break
    return meta


def table_score(table: list[list[str]]) -> int:
    if not table:
        return -1
    header = [canonicalize_header(cell) for cell in table[0]]
    score = 0
    if "date" in header:
        score += 3
    if "description" in header:
        score += 3
    if "debit" in header or "credit" in header or "amount" in header:
        score += 3
    if "balance" in header:
        score += 1
    score += max(len(table) - 1, 0)
    return score


def pick_transaction_table(page) -> list[list[str]] | None:
    best: list[list[str]] | None = None
    best_score = -1
    for settings in TABLE_SETTINGS:
        try:
            tables = page.extract_tables(table_settings=settings) or []
        except Exception:
            continue
        for table in tables:
            score = table_score(table)
            if score > best_score:
                best = table
                best_score = score
    return best if best_score >= 8 else None


def parse_table_rows(table: list[list[str]]) -> list[RawTransaction]:
    header = [canonicalize_header(cell) for cell in table[0]]
    index_map = {name: idx for idx, name in enumerate(header) if name}
    rows: list[RawTransaction] = []
    for cells in table[1:]:
        values = [clean_text(cell) for cell in cells]
        if not any(values):
            continue
        description = values[index_map["description"]] if "description" in index_map else ""
        txn_date = values[index_map["date"]] if "date" in index_map else ""
        debit = values[index_map["debit"]] if "debit" in index_map else ""
        credit = values[index_map["credit"]] if "credit" in index_map else ""
        amount = values[index_map["amount"]] if "amount" in index_map else ""
        balance = values[index_map["balance"]] if "balance" in index_map else ""
        memo = values[index_map["memo"]] if "memo" in index_map else ""
        marker = values[index_map["marker"]] if "marker" in index_map else ""

        if not txn_date and description and not any([debit, credit, amount]):
            if rows:
                suffix = description if not memo else f"{description} {memo}".strip()
                rows[-1].description = f"{rows[-1].description} {suffix}".strip()
            continue

        if not txn_date and not description:
            continue

        rows.append(
            RawTransaction(
                txn_date=txn_date or None,
                description=description,
                debit=debit or None,
                credit=credit or None,
                amount=amount or None,
                balance=balance or None,
                marker=marker or None,
                memo=memo or None,
            )
        )
    return rows


def extract_statement(pdf_bytes: bytes, source_name: str) -> StatementParseResult:
    with pdfplumber.open(BytesIO(pdf_bytes)) as pdf:
        text = "\n".join(clean_text(page.extract_text() or "") for page in pdf.pages[:2])
        meta = extract_metadata(text, source_name)
        raw_rows: list[RawTransaction] = []
        warnings: list[str] = []
        for page_no, page in enumerate(pdf.pages, start=1):
            table = pick_transaction_table(page)
            if table is None:
                continue
            page_rows = parse_table_rows(table)
            if not page_rows:
                warnings.append(f"page {page_no}: no transaction rows found")
                continue
            raw_rows.extend(page_rows)

    transactions, normalize_warnings = normalize_transactions(raw_rows, meta)
    warnings.extend(normalize_warnings)
    if not transactions:
        warnings.append("No transactions parsed from statement")
    meta.warnings.extend(warnings)
    return StatementParseResult(meta=meta, transactions=transactions, warnings=warnings)
