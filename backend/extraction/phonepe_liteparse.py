from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
from typing import Iterable

from backend.utils.hashing import row_hash, sha256_bytes, txn_key


MONTH_RE = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
PERIOD_RE = re.compile(
    rf"(?P<start>{MONTH_RE} \d{{2}}, \d{{4}})\s+-\s+(?P<end>{MONTH_RE} \d{{2}}, \d{{4}})"
)
START_RE = re.compile(rf"^(?P<date>{MONTH_RE} \d{{2}}, \d{{4}})\s+(?P<body>.+)$")
TYPE_RE = re.compile(r"\b(?P<direction>Debit|Credit)\b")
TIME_RE = re.compile(r"^(?P<time>\d{2}:\d{2}\s+[AP]M)\s+(?P<body>.*)$")
AMOUNT_RE = re.compile(r"\bINR\s*(?P<amount>[0-9][0-9,]*(?:\.\d{1,2})?)?")
DECIMAL_RE = re.compile(r"\b([0-9][0-9,]*\.\d{2})\b")
TXN_ID_RE = re.compile(r"Transaction ID\s*:\s*(?P<value>[A-Z0-9]+)", re.IGNORECASE)
UTR_RE = re.compile(r"UTR No\s*:\s*(?P<value>[A-Z0-9]+)", re.IGNORECASE)
ACCOUNT_RE = re.compile(r"\b(?:Debited|Credited)\s+(?:from|to)\s+(?P<value>\S+)", re.IGNORECASE)


@dataclass
class PhonePeParseResult:
    filename: str
    doc_hash: str
    pages: list[dict]
    rows: list[dict]
    statement_meta: dict
    diagnostics: dict


def _parse_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%b %d, %Y").date().isoformat()
    except ValueError:
        return None


def _parse_amount(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value.replace(",", ""))
    except ValueError:
        return None


def _line_is_transaction_start(line: str) -> bool:
    match = START_RE.match(line.strip())
    return bool(match and TYPE_RE.search(match.group("body")))


def _extract_period(text: str) -> dict:
    match = PERIOD_RE.search(text)
    if not match:
        return {}
    return {
        "statement_period_start": _parse_date(match.group("start")),
        "statement_period_end": _parse_date(match.group("end")),
        "period_text": match.group(0),
    }


def _page_text(page) -> str:
    return getattr(page, "text", "") or ""


def _page_payload(page) -> dict:
    return {
        "page_num": getattr(page, "page_num", None),
        "width": getattr(page, "width", None),
        "height": getattr(page, "height", None),
        "text": _page_text(page),
    }


def _blocks_from_pages(pages: Iterable[dict]) -> tuple[list[dict], int]:
    blocks: list[dict] = []
    current: dict | None = None
    transaction_starts = 0

    for page in pages:
        page_no = page["page_no"]
        for raw_line in page["text"].splitlines():
            line = raw_line.rstrip()
            if not line.strip():
                continue
            if _line_is_transaction_start(line):
                transaction_starts += 1
                if current:
                    blocks.append(current)
                current = {"page_no": page_no, "lines": [line]}
                continue
            if current:
                current["lines"].append(line)

    if current:
        blocks.append(current)
    return blocks, transaction_starts


def _amount_from_block(start_tail: str, lines: list[str]) -> float | None:
    amount_match = AMOUNT_RE.search(start_tail)
    if amount_match and amount_match.group("amount"):
        return _parse_amount(amount_match.group("amount"))

    for line in lines[1:]:
        decimal_match = DECIMAL_RE.search(line)
        if decimal_match:
            return _parse_amount(decimal_match.group(1))
    return None


def _parse_block(block: dict, row_idx: int, user_id: str, account_id: str, statement_id: str) -> tuple[dict | None, dict | None]:
    lines = block["lines"]
    start = START_RE.match(lines[0].strip())
    if not start:
        return None, {"row_idx": row_idx, "page_no": block["page_no"], "reason": "start_parse_failed", "lines": lines}

    body = start.group("body")
    direction_match = TYPE_RE.search(body)
    if not direction_match:
        return None, {"row_idx": row_idx, "page_no": block["page_no"], "reason": "direction_missing", "lines": lines}

    direction = direction_match.group("direction")
    description = body[: direction_match.start()].strip()
    tail = body[direction_match.end() :].strip()
    amount = _amount_from_block(tail, lines)
    if amount is None:
        return None, {"row_idx": row_idx, "page_no": block["page_no"], "reason": "amount_missing", "lines": lines}

    block_text = "\n".join(lines)
    time_value = None
    for line in lines[1:]:
        time_match = TIME_RE.match(line.strip())
        if time_match:
            time_value = time_match.group("time")
            break

    txn_id_match = TXN_ID_RE.search(block_text)
    utr_match = UTR_RE.search(block_text)
    account_match = ACCOUNT_RE.search(block_text)
    txn_date = _parse_date(start.group("date"))
    debit = amount if direction == "Debit" else 0.0
    credit = amount if direction == "Credit" else 0.0
    signed_amount = credit - debit
    ref = (utr_match.group("value") if utr_match else "") or (txn_id_match.group("value") if txn_id_match else "")
    raw = {
        "date_text": start.group("date"),
        "time_text": time_value,
        "direction": direction,
        "transaction_id": txn_id_match.group("value") if txn_id_match else None,
        "utr": utr_match.group("value") if utr_match else None,
        "account_token": account_match.group("value") if account_match else None,
        "lines": lines,
    }
    row_hash_value = row_hash(
        account_id,
        txn_date or "",
        description,
        f"{signed_amount:.2f}",
        ref,
        str(block["page_no"]),
        str(row_idx),
    )
    return (
        {
            "user_id": user_id,
            "account_id": account_id,
            "statement_id": statement_id,
            "row_hash": row_hash_value,
            "txn_key": txn_key(account_id, txn_date, signed_amount, description, None, ref),
            "txn_date": txn_date,
            "value_date": None,
            "description": description,
            "debit": debit,
            "credit": credit,
            "signed_amount": signed_amount,
            "balance": None,
            "currency": "INR",
            "ref": ref,
            "source_page": block["page_no"],
            "source_row_idx": row_idx,
            "source_kind": "phonepe",
            "group_id": "phonepe",
            "extraction_tool": "liteparse_v2",
            "raw": raw,
            "extraction": {
                "parser": "liteparse",
                "extraction_tool": "liteparse_v2",
                "source_kind": "phonepe",
                "confidence": 1.0,
            },
        },
        None,
    )


def parse_phonepe_pages(
    filename: str,
    doc_hash: str,
    pages: list[dict],
    user_id: str,
    account_id: str,
    statement_id: str,
    group_id: str = "phonepe",
) -> PhonePeParseResult:
    all_text = "\n".join(page["text"] for page in pages)
    statement_meta = {
        "source_kind": "phonepe",
        "parser": "liteparse",
        "extraction_tool": "liteparse_v2",
        **_extract_period(all_text),
    }
    blocks, transaction_starts = _blocks_from_pages(pages)
    rows: list[dict] = []
    rejected: list[dict] = []
    for row_idx, block in enumerate(blocks):
        row, error = _parse_block(block, row_idx, user_id, account_id, statement_id)
        if row:
            row["group_id"] = group_id
            rows.append(row)
        if error:
            rejected.append(error)

    rows_with_ref = sum(1 for row in rows if row.get("ref"))
    diagnostics = {
        "parser": "liteparse",
        "source_kind": "phonepe",
        "pages_total": len(pages),
        "transaction_starts": transaction_starts,
        "blocks": len(blocks),
        "parsed_rows": len(rows),
        "rejected_rows": len(rejected),
        "rows_with_ref": rows_with_ref,
        "rows_without_ref": len(rows) - rows_with_ref,
        "rejected": rejected[:25],
    }
    return PhonePeParseResult(
        filename=filename,
        doc_hash=doc_hash,
        pages=pages,
        rows=rows,
        statement_meta=statement_meta,
        diagnostics=diagnostics,
    )


def parse_phonepe_pdf(
    pdf_path: Path,
    password: str,
    user_id: str,
    account_id: str,
    statement_id: str,
    group_id: str = "phonepe",
) -> PhonePeParseResult:
    try:
        from liteparse import LiteParse
    except ImportError as exc:
        raise RuntimeError("LiteParse is not installed. Run pip install -r requirements.txt.") from exc

    raw_bytes = pdf_path.read_bytes()
    parser = LiteParse(
        password=password,
        ocr_enabled=False,
        quiet=True,
        output_format="text",
    )
    parsed = parser.parse(str(pdf_path))
    pages = [
        {
            "page_no": idx,
            **_page_payload(page),
        }
        for idx, page in enumerate(parsed.pages, start=1)
    ]
    return parse_phonepe_pages(
        filename=pdf_path.name,
        doc_hash=sha256_bytes(raw_bytes),
        pages=pages,
        user_id=user_id,
        account_id=account_id,
        statement_id=statement_id,
        group_id=group_id,
    )
