from __future__ import annotations

import unittest

from backend.extraction.unionbank_liteparse import parse_unionbank_pages
from tools.validate_unionbank_liteparse import compare_rows


class UnionBankLiteParseValidationTest(unittest.TestCase):
    def test_unionbank_parser_handles_date_first_legacy_rows(self):
        text = """
DETAILS OF STATEMENT
STATEMENT OF ACCOUNT FOR THE PERIOD FROM 01-03-2021 TO 31-03-2021
DATE              PARTICULARS        CHQ NO                    WITHDRAWAL    DEPOSITS      BALANCE
01-03-2021     UPIAR/106091734623/DR/Avighna                  400 .00                           10.19cr
               /PYTM/paytmqr2810050
02-03-2021     UPIAB/106106196971/CR/GAURI                                        1000.00     1010.19cr
               SA/UBIN/gaurisatishok
"""
        parsed = parse_unionbank_pages(
            "legacy.pdf",
            "hash",
            [{"page_no": 1, "text": text}],
            "user",
            "account",
            "statement",
        )

        self.assertEqual(parsed.diagnostics["parsed_rows"], 2)
        self.assertEqual(parsed.rows[0]["debit"], 400.0)
        self.assertEqual(parsed.rows[0]["credit"], 0.0)
        self.assertEqual(parsed.rows[0]["balance"], 10.19)
        self.assertEqual(parsed.rows[1]["debit"], 0.0)
        self.assertEqual(parsed.rows[1]["credit"], 1000.0)
        self.assertEqual(parsed.rows[1]["balance"], 1010.19)

    def test_unionbank_parser_handles_slash_dates_and_amount_direction_suffix(self):
        text = """
S.No    Date  Transaction Id          Remarks                                         Amount(Rs.)     Balance(Rs.)
  1  12/09/2023  S9501539         UPIAR/325518230360/DR/HARIPRAS/PYTM                       70.00 (Dr)          767.64 (Cr)
                                  /paytmqr2810050
  2  12/09/2023  S98724681        NEFT:ZERODHA BROKING LTD-DSCNB A/C                       925.43 (Cr)         1107.64 (Cr)
                                  YESB32556081258
"""
        parsed = parse_unionbank_pages(
            "slash.pdf",
            "hash",
            [{"page_no": 1, "text": text}],
            "user",
            "account",
            "statement",
        )

        self.assertEqual(parsed.diagnostics["parsed_rows"], 2)
        self.assertEqual(parsed.rows[0]["txn_date"], "2023-09-12")
        self.assertEqual(parsed.rows[0]["debit"], 70.0)
        self.assertEqual(parsed.rows[0]["credit"], 0.0)
        self.assertEqual(parsed.rows[1]["debit"], 0.0)
        self.assertEqual(parsed.rows[1]["credit"], 925.43)
        self.assertEqual(parsed.rows[1]["balance"], 1107.64)

    def test_core_multiset_and_text_stats_match_with_duplicate_rows(self):
        trusted = [
            {
                "txn_date": "2026-01-01",
                "debit": 10,
                "credit": 0,
                "signed_amount": -10,
                "balance": 90,
                "ref": "ABC",
                "description": "UPI payment",
            },
            {
                "txn_date": "2026-01-01",
                "debit": 10,
                "credit": 0,
                "signed_amount": -10,
                "balance": 90,
                "ref": "DEF",
                "description": "Second payment",
            },
        ]
        parsed = [
            {
                "txn_date": "2026-01-01",
                "debit": 10.0,
                "credit": 0.0,
                "signed_amount": -10.0,
                "balance": 90.0,
                "ref": "abc",
                "description": "UPI   payment",
            },
            {
                "txn_date": "2026-01-01",
                "debit": 10,
                "credit": 0,
                "signed_amount": -10,
                "balance": 90,
                "ref": "XYZ",
                "description": "Different text",
            },
        ]

        report = compare_rows(trusted, parsed)

        self.assertTrue(report["row_count_match"])
        self.assertTrue(report["core_ledger_multiset_match"])
        self.assertTrue(report["migration_ready"])
        self.assertEqual(report["comparable_core_rows"], 2)
        self.assertEqual(report["ref_match_count"], 1)
        self.assertEqual(report["description_match_count"], 1)
        self.assertEqual(report["ref_mismatch_samples"][0]["trusted_ref"], "DEF")

    def test_core_multiset_reports_missing_and_extra_rows(self):
        trusted = [
            {
                "txn_date": "2026-01-01",
                "debit": 10,
                "credit": 0,
                "signed_amount": -10,
                "balance": 90,
                "ref": "A",
                "description": "Trusted row",
            }
        ]
        parsed = [
            {
                "txn_date": "2026-01-02",
                "debit": 0,
                "credit": 25,
                "signed_amount": 25,
                "balance": 115,
                "ref": "B",
                "description": "Parsed row",
            }
        ]

        report = compare_rows(trusted, parsed)

        self.assertTrue(report["row_count_match"])
        self.assertFalse(report["core_ledger_multiset_match"])
        self.assertFalse(report["migration_ready"])
        self.assertEqual(report["core_missing_count"], 1)
        self.assertEqual(report["core_extra_count"], 1)
        self.assertEqual(report["comparable_core_rows"], 0)


if __name__ == "__main__":
    unittest.main()
