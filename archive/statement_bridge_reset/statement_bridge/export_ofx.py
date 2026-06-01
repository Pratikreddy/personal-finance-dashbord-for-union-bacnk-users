from __future__ import annotations

from datetime import datetime, time, timezone
from decimal import Decimal

from ofxtools.header import make_header
from ofxtools.models import BANKMSGSRSV1, OFX, SIGNONMSGSRSV1, FI, SONRS, STATUS
from ofxtools.models.bank import BANKACCTFROM, BANKTRANLIST, LEDGERBAL, STMTRS, STMTTRN, STMTTRNRS
from ofxtools.utils import tostring_unclosed_elements

from statement_bridge.types import Transaction


def _aware_datetime(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _date_to_dt(value) -> datetime:
    return _aware_datetime(datetime.combine(value, time.min))


def _ofx_name(description: str) -> str:
    text = " ".join(description.split())
    return text[:32]


def render_ofx(account_key: str, transactions: list[Transaction], currency: str = "INR") -> bytes:
    if not transactions:
        raise ValueError("No transactions to export")

    status = STATUS(code=0, severity="INFO")
    signon = SIGNONMSGSRSV1(
        sonrs=SONRS(
            status=status,
            dtserver=_aware_datetime(datetime.utcnow()),
            language="ENG",
            fi=FI(org="STATEMENT_BRIDGE", fid="STATEMENT_BRIDGE"),
        )
    )
    statement_rows = []
    for txn in transactions:
        statement_rows.append(
            STMTTRN(
                trntype=txn.trntype,
                dtposted=_date_to_dt(txn.txn_date),
                trnamt=str(txn.amount.quantize(Decimal("0.01"))),
                fitid=txn.fitid,
                name=_ofx_name(txn.description),
                extdname=txn.description[:100],
                memo=(txn.memo or txn.description)[:255],
            )
        )
    balances = [txn.balance for txn in transactions if txn.balance is not None]
    ledger_balance = balances[-1] if balances else sum((txn.amount for txn in transactions), Decimal("0"))
    statement = STMTRS(
        curdef=currency,
        bankacctfrom=BANKACCTFROM(bankid="000000", acctid=account_key, accttype="CHECKING"),
        banktranlist=BANKTRANLIST(
            *statement_rows,
            dtstart=_date_to_dt(transactions[0].txn_date),
            dtend=_date_to_dt(transactions[-1].txn_date),
        ),
        ledgerbal=LEDGERBAL(
            balamt=str(ledger_balance.quantize(Decimal("0.01"))),
            dtasof=_date_to_dt(transactions[-1].txn_date),
        ),
    )
    bank_msgs = BANKMSGSRSV1(STMTTRNRS(trnuid="0", status=status, stmtrs=statement))
    ofx = OFX(signonmsgsrsv1=signon, bankmsgsrsv1=bank_msgs)
    header = str(make_header(102)).encode("ascii")
    body = tostring_unclosed_elements(ofx.to_etree())
    return header + body + b"\n"
