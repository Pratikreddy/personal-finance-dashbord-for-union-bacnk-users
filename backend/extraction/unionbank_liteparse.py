from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re

from backend.utils.hashing import row_hash, sha256_bytes, txn_key


PERIOD_RE = re.compile(r"PERIOD FROM (?P<start>\d{2}-\d{2}-\d{4}) TO (?P<end>\d{2}-\d{2}-\d{4})")
DATE_TOKEN_RE = r"\d{2}[-/]\d{2}[-/]\d{4}"
SERIAL_ROW_RE = re.compile(
    rf"^\s*(?P<sno>\d+)\s+(?P<date>{DATE_TOKEN_RE})\s+(?:(?P<transaction_id>[A-Z]\d+)\s+)?(?P<body>.+)$"
)
DATE_ROW_RE = re.compile(rf"^\s*(?P<date>{DATE_TOKEN_RE})\s+(?P<body>.+)$")
AMOUNT_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<amount>[0-9][0-9,]*\s*\.\d{2})(?P<suffix>\s*\(?(?:cr|dr)\)?)?(?![A-Za-z0-9])",
    re.IGNORECASE,
)
UPI_REF_RE = re.compile(r"\bUPI[A-Z]{2}/(?P<value>\d{12})/(?:DR|CR)\b")
NEFT_REF_RE = re.compile(r"\b(?:IN|YESF|UBIN|HDFC|SBIN|CNRB)[A-Z0-9]{8,}\b")
FOOTER_RE = re.compile(
    r"Overall Summary|Summary\s*:|Total Debits|Opening Balance|Closing Balance|"
    r"LINKED CASA|LINKED DEPOSITS|LINKED LOAN|LINKED LOCKERS|"
    r"OTHER DIGITAL PRODUCTS|Disclaimer:|No Records Found|Linked or not|"
    r"SI\s+Scheme|Facility\s+SMS\s+Alert|This statement includes|"
    r"Further it does not include|If any discrepancy|"
    r"Account Balance|Maturity Date|Sanctioned Limit|Overdue Rent|"
    r"^\s*S\.?NO\s+DATE|^\s*SI\s+Date\s+Particulars|"
    r"Particulars\s+Chq\s+Num\s+Withdrawal\s+Deposit\s+Balance|"
    r"^\s*\d+\s+of\s+\d+\s*$",
    re.IGNORECASE,
)


@dataclass
class UnionBankLiteParseResult:
    filename: str
    doc_hash: str
    pages: list[dict]
    rows: list[dict]
    statement_meta: dict
    diagnostics: dict


def _parse_date(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def _parse_amount(value: str | None) -> float | None:
    if not value:
        return None
    return float(value.replace(",", "").replace(" ", ""))


def _extract_period(text: str) -> dict:
    match = PERIOD_RE.search(text)
    if not match:
        return {}
    return {
        "statement_period_start": _parse_date(match.group("start")),
        "statement_period_end": _parse_date(match.group("end")),
        "period_text": match.group(0),
    }


def _page_payload(page, idx: int) -> dict:
    return {
        "page_no": idx,
        "page_num": getattr(page, "page_num", None),
        "width": getattr(page, "width", None),
        "height": getattr(page, "height", None),
        "text": getattr(page, "text", "") or "",
    }


def _row_start_match(line: str):
    return SERIAL_ROW_RE.match(line) or DATE_ROW_RE.match(line)


def _blocks_from_pages(pages: list[dict]) -> list[dict]:
    blocks: list[dict] = []
    current: dict | None = None
    for page in pages:
        for line in page["text"].splitlines():
            if _row_start_match(line):
                if current:
                    blocks.append(current)
                current = {"page_no": page["page_no"], "lines": [line.rstrip()]}
            elif current and line.strip() and not FOOTER_RE.search(line):
                current["lines"].append(line.rstrip())
    if current:
        blocks.append(current)
    return blocks


def _description_from_lines(body: str, continuation: list[str]) -> str:
    body_without_amounts = AMOUNT_RE.sub(" ", body)
    body_without_amounts = re.sub(r"\b[A-Z]\d{5,}\b", " ", body_without_amounts)
    body_without_amounts = re.sub(r"\bCr\b", " ", body_without_amounts)
    clean_lines = [body_without_amounts, *continuation]
    clean = " ".join(part.strip() for part in clean_lines if part.strip())
    clean = re.sub(r"\s+", " ", clean)
    clean = re.sub(r"\bOverall Summary\b.*$", "", clean, flags=re.IGNORECASE).strip()
    return clean


def _ref_from_description(description: str) -> str:
    upi = UPI_REF_RE.search(description)
    if upi:
        return upi.group("value")
    neft = NEFT_REF_RE.search(description)
    return neft.group(0) if neft else ""


def _parse_block(block: dict, row_idx: int, user_id: str, account_id: str, statement_id: str, group_id: str):
    first = block["lines"][0]
    match = _row_start_match(first)
    if not match:
        return None, {"row_idx": row_idx, "page_no": block["page_no"], "reason": "row_start_failed", "lines": block["lines"]}

    body = match.group("body")
    amounts = list(AMOUNT_RE.finditer(body))
    if len(amounts) < 2:
        return None, {"row_idx": row_idx, "page_no": block["page_no"], "reason": "amount_columns_missing", "lines": block["lines"]}

    balance = _parse_amount(amounts[-1].group("amount"))
    txn_amount = _parse_amount(amounts[-2].group("amount"))
    description = _description_from_lines(body, block["lines"][1:])
    direction_token = "/CR/" if "/CR/" in description else "/DR/" if "/DR/" in description else ""
    txn_suffix = (amounts[-2].group("suffix") or "").lower()
    txn_amount_column = match.start("body") + amounts[-2].start()
    if "cr" in txn_suffix:
        debit = 0.0
        credit = txn_amount
    elif "dr" in txn_suffix:
        debit = txn_amount
        credit = 0.0
    elif direction_token == "/CR/" or (not direction_token and txn_amount_column >= 70):
        debit = 0.0
        credit = txn_amount
    else:
        debit = txn_amount
        credit = 0.0

    signed_amount = credit - debit
    txn_date = _parse_date(match.group("date"))
    ref = _ref_from_description(description)
    row_hash_value = row_hash(
        account_id,
        txn_date or "",
        description,
        f"{signed_amount:.2f}",
        f"{balance:.2f}" if balance is not None else "",
        ref,
        str(row_idx),
    )
    return (
        {
            "user_id": user_id,
            "account_id": account_id,
            "statement_id": statement_id,
            "row_hash": row_hash_value,
            "txn_key": txn_key(account_id, txn_date, signed_amount, description, balance, ref),
            "txn_date": txn_date,
            "value_date": None,
            "description": description,
            "debit": debit,
            "credit": credit,
            "signed_amount": signed_amount,
            "balance": balance,
            "currency": "INR",
            "ref": ref,
            "source_page": block["page_no"],
            "source_row_idx": row_idx,
            "source_kind": "unionbank_liteparse",
            "group_id": group_id,
            "extraction_tool": "liteparse_v2",
            "raw": {
                "serial_no": match.groupdict().get("sno"),
                "transaction_id": match.groupdict().get("transaction_id"),
                "date_text": match.group("date"),
                "lines": block["lines"],
            },
            "extraction": {
                "parser": "liteparse",
                "extraction_tool": "liteparse_v2",
                "source_kind": "unionbank",
                "confidence": 0.95,
            },
        },
        None,
    )


def parse_unionbank_pages(
    filename: str,
    doc_hash: str,
    pages: list[dict],
    user_id: str,
    account_id: str,
    statement_id: str,
    group_id: str = "default",
) -> UnionBankLiteParseResult:
    all_text = "\n".join(page["text"] for page in pages)
    blocks = _blocks_from_pages(pages)
    rows: list[dict] = []
    rejected: list[dict] = []
    for row_idx, block in enumerate(blocks):
        row, error = _parse_block(block, row_idx, user_id, account_id, statement_id, group_id)
        if row:
            rows.append(row)
        if error:
            rejected.append(error)

    rows_with_ref = sum(1 for row in rows if row.get("ref"))
    diagnostics = {
        "parser": "liteparse",
        "source_kind": "unionbank",
        "pages_total": len(pages),
        "transaction_starts": len(blocks),
        "blocks": len(blocks),
        "parsed_rows": len(rows),
        "rejected_rows": len(rejected),
        "rows_with_ref": rows_with_ref,
        "rows_without_ref": len(rows) - rows_with_ref,
        "rejected": rejected[:25],
    }
    return UnionBankLiteParseResult(
        filename=filename,
        doc_hash=doc_hash,
        pages=pages,
        rows=rows,
        statement_meta={
            "source_kind": "unionbank_liteparse",
            "parser": "liteparse",
            "extraction_tool": "liteparse_v2",
            **_extract_period(all_text),
        },
        diagnostics=diagnostics,
    )


def parse_unionbank_pdf(
    pdf_path: Path,
    password: str,
    user_id: str,
    account_id: str,
    statement_id: str,
    group_id: str = "default",
) -> UnionBankLiteParseResult:
    try:
        from liteparse import LiteParse
    except ImportError as exc:
        raise RuntimeError("LiteParse is not installed. Run pip install -r requirements.txt.") from exc

    raw_bytes = pdf_path.read_bytes()
    parsed = LiteParse(
        password=password,
        ocr_enabled=False,
        quiet=True,
        output_format="text",
    ).parse(str(pdf_path))
    pages = [_page_payload(page, idx) for idx, page in enumerate(parsed.pages, start=1)]
    return parse_unionbank_pages(
        filename=pdf_path.name,
        doc_hash=sha256_bytes(raw_bytes),
        pages=pages,
        user_id=user_id,
        account_id=account_id,
        statement_id=statement_id,
        group_id=group_id,
    )
