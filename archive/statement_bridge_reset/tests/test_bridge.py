from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader, PdfWriter

from statement_bridge.cli import dedupe_transactions, main
from statement_bridge.decrypt import InvalidPasswordError, unlock_pdf_bytes
from statement_bridge.export_ofx import render_ofx
from statement_bridge.extract import extract_metadata, parse_table_rows
from statement_bridge.normalize import normalize_transactions
from statement_bridge.types import StatementMeta, StatementParseResult, Transaction


class StatementBridgeTests(unittest.TestCase):
    def test_unlock_pdf_bytes_encrypted(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            writer.encrypt("secret")
            with path.open("wb") as handle:
                writer.write(handle)

            raw = unlock_pdf_bytes(path, "secret")
            reader = PdfReader(path.open("rb"))
            self.assertTrue(reader.is_encrypted)
            unlocked = PdfReader(path.open("rb"))
            self.assertTrue(unlocked.is_encrypted)
            self.assertTrue(raw.startswith(b"%PDF"))

            with self.assertRaises(InvalidPasswordError):
                unlock_pdf_bytes(path, "wrong")

    def test_parse_rows_and_normalize(self):
        meta = extract_metadata(
            "Account Number: 554302010006253\nStatement Period 01-12-2025 to 31-12-2025",
            "Account Statement.pdf",
        )
        table = [
            ["Date", "Particulars", "Withdrawal", "Deposit", "Balance"],
            ["01-12-2025", "UPI/COFFEE", "120.50", "", "1000.00"],
            ["", "SHOP CONTINUED", "", "", ""],
            ["02-12-2025", "SALARY", "", "5000.00", "6000.00"],
        ]
        raw_rows = parse_table_rows(table)
        transactions, warnings = normalize_transactions(raw_rows, meta)

        self.assertEqual(len(transactions), 2)
        self.assertEqual(transactions[0].description, "UPI/COFFEE SHOP CONTINUED")
        self.assertEqual(transactions[0].amount, Decimal("-120.50"))
        self.assertEqual(transactions[1].amount, Decimal("5000.00"))
        self.assertEqual(transactions[1].balance, Decimal("6000.00"))
        self.assertEqual(meta.account_key, "554302010006253")
        self.assertFalse(warnings)

    def test_extract_metadata_falls_back_to_filename(self):
        meta = extract_metadata("Statement without visible account number", "554302010006253.pdf")
        self.assertEqual(meta.account_key, "554302010006253")

    def test_render_ofx(self):
        transactions = [
            Transaction(
                account_key="554302010006253",
                statement_id="stmt-1",
                txn_date=date(2025, 12, 1),
                description="Coffee purchase with a very long merchant label",
                amount=Decimal("-120.50"),
                balance=Decimal("1000.00"),
                currency="INR",
                memo=None,
                fitid="fitid-1",
                trntype="DEBIT",
            ),
            Transaction(
                account_key="554302010006253",
                statement_id="stmt-1",
                txn_date=date(2025, 12, 2),
                description="Salary",
                amount=Decimal("5000.00"),
                balance=Decimal("6000.00"),
                currency="INR",
                memo=None,
                fitid="fitid-2",
                trntype="CREDIT",
            ),
        ]
        payload = render_ofx("554302010006253", transactions)
        text = payload.decode("utf-8")
        self.assertIn("OFXHEADER:100", text)
        self.assertIn("<ACCTID>554302010006253", text)
        self.assertIn("<FITID>fitid-1", text)
        self.assertIn("<FITID>fitid-2", text)
        self.assertIn("<NAME>Coffee purchase with a very lon", text)
        self.assertIn("<EXTDNAME>Coffee purchase with a very long merchant label", text)

    def test_dedupe_transactions(self):
        duplicate = Transaction(
            account_key="554302010006253",
            statement_id="stmt-1",
            txn_date=date(2025, 12, 1),
            description="Coffee",
            amount=Decimal("-120.50"),
            balance=Decimal("1000.00"),
            currency="INR",
            memo=None,
            fitid="fitid-1",
            trntype="DEBIT",
        )
        unique, duplicates = dedupe_transactions([duplicate, duplicate])
        self.assertEqual(len(unique), 1)
        self.assertEqual(duplicates, 1)

    def test_cli_ingest_smoke(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_root = root / "input"
            output_root = root / "out"
            input_root.mkdir()
            pdf_path = input_root / "statement.pdf"
            pdf_path.write_bytes(b"%PDF-1.4 test")

            result = StatementParseResult(
                meta=StatementMeta(
                    source_name="statement.pdf",
                    account_number="554302010006253",
                    account_key="554302010006253",
                    period_start=date(2025, 12, 1),
                    period_end=date(2025, 12, 31),
                ),
                transactions=[
                    Transaction(
                        account_key="554302010006253",
                        statement_id="stmt-1",
                        txn_date=date(2025, 12, 1),
                        description="Coffee",
                        amount=Decimal("-120.50"),
                        balance=Decimal("1000.00"),
                        currency="INR",
                        memo=None,
                        fitid="fitid-1",
                        trntype="DEBIT",
                    )
                ],
            )

            with patch("statement_bridge.cli.unlock_pdf_bytes", return_value=b"%PDF-1.4 clean"), patch(
                "statement_bridge.cli.extract_statement", return_value=result
            ):
                code = main(["ingest", "--input", str(input_root), "--output", str(output_root)])

            self.assertEqual(code, 0)
            self.assertTrue((output_root / "normalized" / "statement-pdf.csv").exists())
            self.assertTrue((output_root / "actual" / "554302010006253.ofx").exists())
            manifest = json.loads((output_root / "manifest.json").read_text())
            self.assertEqual(manifest["files"][0]["status"], "processed")
            self.assertEqual(manifest["duplicate_transactions_skipped"], 0)


if __name__ == "__main__":
    unittest.main()
