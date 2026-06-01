from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(slots=True)
class StatementMeta:
    source_name: str
    account_number: str | None = None
    account_key: str = "default"
    period_start: date | None = None
    period_end: date | None = None
    currency: str = "INR"
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RawTransaction:
    txn_date: str | None
    description: str
    debit: str | None = None
    credit: str | None = None
    amount: str | None = None
    balance: str | None = None
    marker: str | None = None
    memo: str | None = None


@dataclass(slots=True)
class Transaction:
    account_key: str
    statement_id: str
    txn_date: date
    description: str
    amount: Decimal
    balance: Decimal | None
    currency: str
    memo: str | None
    fitid: str
    trntype: str


@dataclass(slots=True)
class StatementParseResult:
    meta: StatementMeta
    transactions: list[Transaction]
    warnings: list[str] = field(default_factory=list)

