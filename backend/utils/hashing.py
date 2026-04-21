from __future__ import annotations

import hashlib
import re


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def row_hash(*parts: str) -> str:
    joined = "|".join(parts)
    return sha256_text(joined)


def normalize_description(value: str | None) -> str:
    text = (value or "").upper()
    text = re.sub(r"[^A-Z0-9]+", " ", text)
    return " ".join(text.split())


def txn_key(
    account_id: str,
    txn_date: str | None,
    signed_amount: float,
    description: str | None,
    balance: float | None,
    ref: str | None = None,
) -> str:
    amount_token = f"{signed_amount:.2f}"
    if ref and str(ref).strip():
        return "|".join(["REF", account_id, str(ref).strip(), txn_date or "", amount_token])
    balance_token = "" if balance is None else f"{balance:.2f}"
    return "|".join(
        [
            "CMP",
            account_id,
            txn_date or "",
            amount_token,
            normalize_description(description),
            balance_token,
        ]
    )
