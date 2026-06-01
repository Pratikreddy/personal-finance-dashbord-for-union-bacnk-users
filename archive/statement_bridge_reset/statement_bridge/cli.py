from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from datetime import datetime
import json
from pathlib import Path

from statement_bridge.decrypt import InvalidPasswordError, PasswordRequiredError, prompt_password, unlock_pdf_bytes
from statement_bridge.export_ofx import render_ofx
from statement_bridge.extract import extract_statement
from statement_bridge.normalize import slugify
from statement_bridge.types import StatementParseResult, Transaction


def scan_pdfs(root: Path) -> list[Path]:
    return [
        path
        for path in sorted(root.rglob("*.pdf"))
        if "_overlap" not in path.parts and "archive" not in path.parts
    ]


def write_csv(path: Path, transactions: list[Transaction]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "account_key",
                "statement_id",
                "txn_date",
                "description",
                "amount",
                "balance",
                "currency",
                "memo",
                "fitid",
                "trntype",
            ],
        )
        writer.writeheader()
        for txn in transactions:
            writer.writerow(
                {
                    "account_key": txn.account_key,
                    "statement_id": txn.statement_id,
                    "txn_date": txn.txn_date.isoformat(),
                    "description": txn.description,
                    "amount": f"{txn.amount:.2f}",
                    "balance": "" if txn.balance is None else f"{txn.balance:.2f}",
                    "currency": txn.currency,
                    "memo": txn.memo or "",
                    "fitid": txn.fitid,
                    "trntype": txn.trntype,
                }
            )


def write_review(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def statement_slug_for(source_name: str) -> str:
    return slugify(source_name.replace("/", "-"))


def summarize_result(source_name: str, result: StatementParseResult) -> dict:
    return {
        "source": source_name,
        "status": "processed" if result.transactions else "manual_review",
        "account_key": result.meta.account_key,
        "statement_id": result.transactions[0].statement_id if result.transactions else None,
        "transactions": len(result.transactions),
        "warnings": result.warnings,
    }


def dedupe_transactions(transactions: list[Transaction]) -> tuple[list[Transaction], int]:
    unique: list[Transaction] = []
    seen: set[str] = set()
    duplicates = 0
    for txn in transactions:
        if txn.fitid in seen:
            duplicates += 1
            continue
        seen.add(txn.fitid)
        unique.append(txn)
    return unique, duplicates


def ingest(input_root: Path, output_root: Path, password: str | None) -> int:
    pdfs = scan_pdfs(input_root)
    output_root.mkdir(parents=True, exist_ok=True)
    normalized_root = output_root / "normalized"
    actual_root = output_root / "actual"
    review_root = output_root / "review"
    manifest = {
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "input_root": str(input_root),
        "output_root": str(output_root),
        "files": [],
    }
    by_account: dict[str, list[Transaction]] = {}
    duplicate_transactions = 0

    for pdf_path in pdfs:
        source_name = str(pdf_path.relative_to(input_root))
        statement_slug = statement_slug_for(source_name)
        try:
            pdf_bytes = unlock_pdf_bytes(pdf_path, password)
        except (PasswordRequiredError, InvalidPasswordError) as exc:
            payload = {"source": source_name, "status": "manual_review", "reason": str(exc)}
            write_review(review_root / f"{statement_slug}.json", payload)
            manifest["files"].append(payload)
            continue
        except Exception as exc:
            payload = {"source": source_name, "status": "manual_review", "reason": f"decrypt error: {exc}"}
            write_review(review_root / f"{statement_slug}.json", payload)
            manifest["files"].append(payload)
            continue

        try:
            result = extract_statement(pdf_bytes, source_name)
        except Exception as exc:
            payload = {"source": source_name, "status": "manual_review", "reason": f"parse error: {exc}"}
            write_review(review_root / f"{statement_slug}.json", payload)
            manifest["files"].append(payload)
            continue

        summary = summarize_result(source_name, result)
        if result.transactions:
            write_csv(normalized_root / f"{statement_slug}.csv", result.transactions)
            by_account.setdefault(result.meta.account_key, []).extend(result.transactions)
        else:
            write_review(
                review_root / f"{statement_slug}.json",
                {
                    "source": source_name,
                    "status": "manual_review",
                    "warnings": result.warnings,
                    "meta": asdict(result.meta),
                },
            )
        manifest["files"].append(summary)

    for account_key, transactions in by_account.items():
        transactions.sort(key=lambda txn: (txn.txn_date, txn.fitid))
        unique_transactions, duplicates = dedupe_transactions(transactions)
        duplicate_transactions += duplicates
        ofx_bytes = render_ofx(account_key, unique_transactions)
        actual_root.mkdir(parents=True, exist_ok=True)
        (actual_root / f"{account_key}.ofx").write_bytes(ofx_bytes)

    manifest["duplicate_transactions_skipped"] = duplicate_transactions
    (output_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, default=str),
        encoding="utf-8",
    )
    processed = sum(1 for item in manifest["files"] if item.get("status") == "processed")
    review = sum(1 for item in manifest["files"] if item.get("status") == "manual_review")
    print(
        f"Processed {processed} statements; "
        f"{duplicate_transactions} duplicate-safe rows skipped; "
        f"{review} sent to manual review."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Minimal Union Bank statement bridge for Actual Budget")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", help="Convert statement PDFs into normalized CSV and OFX")
    ingest_parser.add_argument("--input", type=Path, default=Path("input"))
    ingest_parser.add_argument("--output", type=Path, default=Path("out"))
    ingest_parser.add_argument("--password")
    ingest_parser.add_argument("--password-prompt", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command != "ingest":
        parser.error(f"Unsupported command: {args.command}")
    password = args.password
    if args.password_prompt and password is None:
        password = prompt_password()
    return ingest(args.input, args.output, password)


if __name__ == "__main__":
    raise SystemExit(main())
