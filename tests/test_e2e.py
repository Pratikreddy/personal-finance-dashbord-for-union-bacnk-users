from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

TMP_DIR = tempfile.TemporaryDirectory()
os.environ["SQLITE_PATH"] = str(Path(TMP_DIR.name) / "app.db")
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("JWT_EXP_MINUTES", "1440")

from backend.app import app  # noqa: E402
from backend.db.sqlite import init_db, execute, fetch_one  # noqa: E402
from backend.extraction.phonepe_liteparse import parse_phonepe_pages  # noqa: E402
from backend.settings import DATA_ROOT  # noqa: E402
from backend.startup import reconcile_stale_processing  # noqa: E402
from backend.utils.storage_paths import statement_storage_relpath  # noqa: E402


class TestE2E(unittest.TestCase):
    def setUp(self):
        init_db()
        self.client = TestClient(app)

    def _register_and_login(self):
        email = f"e2e_{uuid4().hex}@example.com"
        resp = self.client.post(
            "/auth/register",
            json={"email": email, "password": "pass1234"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        resp = self.client.post(
            "/auth/login",
            json={"email": email, "password": "pass1234"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        token = resp.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def test_labels_flow(self):
        headers = self._register_and_login()

        resp = self.client.post(
            "/labels/rules",
            json={"pattern": "upi", "category": "transfer"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.get("/labels/rules", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertTrue(resp.json())

        resp = self.client.post(
            "/labels/txns",
            json={"txn_key": "txn123", "category": "food", "note": "sample"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.get("/labels/txns", params={"txn_key": "txn123"}, headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = resp.json()
        self.assertTrue(any(row["txn_key"] == "txn123" for row in payload))

    def test_auth_me(self):
        headers = self._register_and_login()
        resp = self.client.get("/auth/me", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_local_mode_without_headers(self):
        resp = self.client.get("/auth/me")
        self.assertEqual(resp.status_code, 200, resp.text)
        resp = self.client.get("/statements")
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_statement_storage_relpath_uses_month_filename(self):
        relpath = statement_storage_relpath(
            {"user_id": "u1", "email": "me@example.com"},
            {
                "filename": "Statement_6253.PDF",
                "statement_meta": {
                    "statement_period_start": "2025-07-01",
                    "statement_period_end": "2025-07-31",
                },
            },
        )
        self.assertEqual(relpath, "me/2025/2025-07/2025-07.pdf")

    def test_local_settings_endpoints(self):
        headers = self._register_and_login()
        resp = self.client.get("/settings/local", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = resp.json()
        self.assertIn("account_number", payload)

        resp = self.client.post(
            "/settings/local",
            json={
                "folder_path": str(DATA_ROOT),
                "account_number": "554302010006253",
                "customer_id": "cust123",
                "account_hint": "primary",
                "extra_passwords": ["first", "second"],
            },
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = resp.json()
        self.assertEqual(payload["account_hint"], "primary")
        self.assertEqual(payload["extra_passwords"], ["first", "second"])

    def test_transactions_canonicalize_duplicate_txn_keys(self):
        headers = self._register_and_login()
        me = self.client.get("/auth/me", headers=headers).json()

        stmt1 = str(uuid4())
        stmt2 = str(uuid4())
        execute(
            """
            INSERT INTO transactions (
                txn_id, user_id, account_id, statement_id, row_hash, txn_key,
                txn_date, value_date, description, debit, credit, signed_amount, balance,
                currency, ref, source_page, source_row_idx, raw, extraction, source_kind, group_id, extraction_tool
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                me["user_id"],
                "default",
                stmt1,
                "row1",
                "dup-key",
                "2026-01-01",
                None,
                "TEST PAYMENT",
                100.0,
                0.0,
                -100.0,
                900.0,
                "INR",
                None,
                1,
                0,
                "{}",
                "{}",
                "unionbank",
                "default",
                "openai",
            ),
        )
        execute(
            """
            INSERT INTO transactions (
                txn_id, user_id, account_id, statement_id, row_hash, txn_key,
                txn_date, value_date, description, debit, credit, signed_amount, balance,
                currency, ref, source_page, source_row_idx, raw, extraction, source_kind, group_id, extraction_tool
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                me["user_id"],
                "default",
                stmt2,
                "row2",
                "dup-key",
                "2026-01-01",
                None,
                "TEST PAYMENT",
                100.0,
                0.0,
                -100.0,
                900.0,
                "INR",
                None,
                1,
                1,
                "{}",
                "{}",
                "unionbank_liteparse",
                "default",
                "liteparse_v2",
            ),
        )
        execute(
            """
            INSERT INTO transactions (
                txn_id, user_id, account_id, statement_id, row_hash, txn_key,
                txn_date, value_date, description, debit, credit, signed_amount, balance,
                currency, ref, source_page, source_row_idx, raw, extraction, source_kind, group_id, extraction_tool
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                me["user_id"],
                "default",
                stmt2,
                "row3",
                "phonepe-key",
                "2026-01-01",
                None,
                "PHONEPE MIRROR PAYMENT",
                100.0,
                0.0,
                -100.0,
                None,
                "INR",
                "UTR123",
                1,
                2,
                "{}",
                "{}",
                "phonepe",
                "phonepe",
                "liteparse_v2",
            ),
        )

        resp = self.client.get("/transactions", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = [row for row in resp.json() if row.get("txn_key") == "dup-key"]
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["occurrence_count"], 2)
        self.assertEqual(sorted(payload[0]["source_statement_ids"]), sorted([stmt1, stmt2]))
        self.assertEqual(payload[0]["source_extraction_tools"], ["liteparse_v2", "openai"])
        self.assertFalse(any(row.get("txn_key") == "phonepe-key" for row in resp.json()))

        resp = self.client.get(
            "/transactions",
            params={"canonical": "false", "extraction_tool": "liteparse_v2"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(len([row for row in resp.json() if row.get("txn_key") == "dup-key"]), 1)
        self.assertFalse(any(row.get("txn_key") == "phonepe-key" for row in resp.json()))

        resp = self.client.get(
            "/transactions",
            params={"source_group_id": "phonepe"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn("phonepe-key", [row.get("txn_key") for row in resp.json()])

    def test_manual_transaction_groups_exclude_phonepe_suggestions(self):
        headers = self._register_and_login()
        me = self.client.get("/auth/me", headers=headers).json()

        def insert_txn(txn_key, ref, source_kind="unionbank", source_group_id="default", description=None):
            execute(
                """
                INSERT INTO transactions (
                    txn_id, user_id, account_id, statement_id, row_hash, txn_key,
                    txn_date, value_date, description, debit, credit, signed_amount, balance,
                    currency, ref, source_page, source_row_idx, raw, extraction, source_kind, group_id, extraction_tool
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid4()),
                    me["user_id"],
                    "default",
                    str(uuid4()),
                    f"row-{txn_key}",
                    txn_key,
                    "2026-02-01",
                    None,
                    description or f"PAYMENT {txn_key}",
                    100.0,
                    0.0,
                    -100.0,
                    900.0,
                    "INR",
                    ref,
                    1,
                    0,
                    "{}",
                    "{}",
                    source_kind,
                    source_group_id,
                    "liteparse_v2" if source_kind != "unionbank" else "openai",
                ),
            )

        insert_txn("union-1", "UTR123")
        insert_txn("union-2", "UTR123")
        insert_txn("phonepe-1", "UTR123", "phonepe", "phonepe")
        insert_txn("swiggy-1", None, description="UPIAR DR SWIGGY FOOD ORDER")
        insert_txn("swiggy-2", None, description="UPIAR DR SWIGGY INSTAMART")
        insert_txn("phonepe-swiggy", None, "phonepe", "phonepe", "UPIAR DR SWIGGY FOOD ORDER")

        resp = self.client.post("/transaction_groups", json={"name": "Mom"}, headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        group = resp.json()

        resp = self.client.get(
            "/transaction_group_suggestions",
            params={"txn_key": "union-1", "group_id": group["group_id"]},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        suggestions = resp.json()["rows"]
        self.assertEqual([row["txn_key"] for row in suggestions], ["union-2"])

        resp = self.client.post(
            f"/transaction_groups/{group['group_id']}/members",
            json={"txn_keys": ["union-1", "union-2", "phonepe-1"]},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["matched"], 2)

        resp = self.client.get(f"/transaction_groups/{group['group_id']}/members", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        member_rows = resp.json()
        self.assertEqual(sorted(row["txn_key"] for row in member_rows), ["union-1", "union-2"])
        self.assertTrue(all(row.get("grouped_at") for row in member_rows))

        resp = self.client.get(
            "/transaction_group_suggestions",
            params={"txn_key": "swiggy-1", "group_id": group["group_id"]},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        body = resp.json()
        self.assertEqual(body["reason"], "same_counterparty_direction")
        self.assertEqual([row["txn_key"] for row in body["rows"]], ["swiggy-2"])

    def test_pages_include_extracted_rows_from_transactions(self):
        headers = self._register_and_login()
        me = self.client.get("/auth/me", headers=headers).json()
        statement_id = str(uuid4())
        page_id = str(uuid4())
        execute(
            """
            INSERT INTO statements (
                statement_id, user_id, account_id, filename, doc_hash, created_at, status,
                source_kind, group_id, extraction_tool
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                statement_id,
                me["user_id"],
                "default",
                "liteparse.pdf",
                str(uuid4()),
                "2026-02-01T00:00:00+00:00",
                "complete",
                "unionbank_liteparse",
                "default",
                "liteparse_v2",
            ),
        )
        execute(
            """
            INSERT INTO pages (page_id, statement_id, page_no, raw_json, llm_meta)
            VALUES (?, ?, ?, ?, ?)
            """,
            (page_id, statement_id, 1, "{}", "{}"),
        )
        execute(
            """
            INSERT INTO transactions (
                txn_id, user_id, account_id, statement_id, row_hash, txn_key,
                txn_date, description, debit, credit, signed_amount, balance, currency,
                ref, source_page, source_row_idx, raw, extraction, source_kind, group_id,
                extraction_tool
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid4()),
                me["user_id"],
                "default",
                statement_id,
                "page-row",
                "page-key",
                "2026-02-01",
                "LITEPARSE PAGE ROW",
                10.0,
                0.0,
                -10.0,
                90.0,
                "INR",
                "REF1",
                1,
                0,
                "{}",
                "{}",
                "unionbank_liteparse",
                "default",
                "liteparse_v2",
            ),
        )

        resp = self.client.get("/pages", params={"statement_id": statement_id}, headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = resp.json()
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["extracted_rows"][0]["description"], "LITEPARSE PAGE ROW")

    def test_phonepe_parser_handles_wrapped_amounts(self):
        text = """Transaction Statement for +919999999999
Apr 01, 2026 - Jun 01, 2026

Date             Transaction Details                        Type      Amount

Apr 01, 2026     Paid to ******6667                          Debit     INR
12:14 PM         Transaction ID : T2604011214393968637612              40000.00
                 UTR No : 777839743872
                 Debited from XX6253

Apr 01, 2026     Received from GAURI REDDY                  Credit    INR 700.00
10:42 AM         Transaction ID : T2604011042267247428494
                 UTR No : 609117870986
                 Credited to XX6253
"""
        result = parse_phonepe_pages(
            "phonepe.pdf",
            "hash",
            [{"page_no": 1, "text": text}],
            "user",
            "default",
            "statement",
        )
        self.assertEqual(result.diagnostics["transaction_starts"], 2)
        self.assertEqual(result.diagnostics["parsed_rows"], 2)
        self.assertEqual(result.rows[0]["debit"], 40000.0)
        self.assertEqual(result.rows[0]["credit"], 0.0)
        self.assertEqual(result.rows[0]["ref"], "777839743872")
        self.assertEqual(result.rows[1]["credit"], 700.0)
        self.assertEqual(result.statement_meta["statement_period_start"], "2026-04-01")

    def test_analytics_endpoints(self):
        headers = self._register_and_login()
        resp = self.client.get("/analytics/monthly", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = resp.json()
        self.assertIn("points", payload)
        self.assertIn("earliest_date", payload)
        self.assertIn("latest_date", payload)

        resp = self.client.get("/analytics/charts", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = resp.json()
        self.assertIn("monthly", payload)

        resp = self.client.get("/analytics/flow?interval=month", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.get("/analytics/txn_types", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.get("/analytics/counterparties", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.get("/analytics/counterparty_alias_candidates", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.get("/analytics/statement_metrics", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_alias_endpoints(self):
        headers = self._register_and_login()
        resp = self.client.post(
            "/aliases/counterparties",
            json={"pattern": "gauri", "canonical": "Mom"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        resp = self.client.get("/aliases/counterparties", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_bucket_entity_flow(self):
        headers = self._register_and_login()

        resp = self.client.post(
            "/buckets",
            json={"bucket_key": "family", "label": "Family"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        bucket = resp.json()
        self.assertEqual(bucket["bucket_key"], "family")

        resp = self.client.post(
            "/entities",
            json={"canonical_name": "Mom", "bucket_id": bucket["bucket_id"], "kind": "person"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        entity = resp.json()
        self.assertEqual(entity["canonical_name"], "Mom")
        self.assertEqual(entity["bucket_id"], bucket["bucket_id"])

        resp = self.client.post(
            "/aliases/counterparties",
            json={"pattern": "gauri", "canonical": "Mom", "bucket_id": bucket["bucket_id"], "kind": "person"},
            headers=headers,
        )
        self.assertEqual(resp.status_code, 200, resp.text)

        resp = self.client.get("/aliases/counterparties", headers=headers)
        self.assertEqual(resp.status_code, 200, resp.text)
        payload = resp.json()
        self.assertEqual(payload[0]["bucket_key"], "family")
        self.assertEqual(payload[0]["kind"], "person")

    def test_reconcile_stale_processing(self):
        headers = self._register_and_login()
        me = self.client.get("/auth/me", headers=headers).json()
        statement_id = str(uuid4())
        execute(
            """
            INSERT INTO statements (
                statement_id, user_id, account_id, filename, storage_relpath, doc_hash, created_at, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                statement_id,
                me["user_id"],
                "default",
                "stale.pdf",
                "stale.pdf",
                f"hash-{uuid4().hex}",
                "2026-01-01T00:00:00+00:00",
                "processing",
            ),
        )

        reconcile_stale_processing()

        stmt = fetch_one("SELECT status FROM statements WHERE statement_id = ?", (statement_id,))
        self.assertEqual(stmt["status"], "needs_review")
        alert = fetch_one(
            """
            SELECT details
            FROM alerts
            WHERE statement_id = ? AND json_extract(details, '$.type') = 'stale_processing'
            """,
            (statement_id,),
        )
        self.assertIsNotNone(alert)

    def test_extract_job_flow(self):
        headers = self._register_and_login()
        folder = DATA_ROOT / "_job_fixture"
        folder.mkdir(parents=True, exist_ok=True)
        pdf_path = folder / "job.pdf"
        pdf_path.write_bytes(b"%PDF-1.4\n")

        with patch(
            "backend.api.routes_extract._process_file",
            return_value={
                "statement_id": "stmt-job",
                "status": "processed",
                "raw_rows": 5,
                "canonical_added": 4,
                "canonical_reused": 1,
                "pages_total": 2,
                "storage_relpath": "_job_fixture/job.pdf",
                "password_source": "account_number",
                "error": None,
            },
        ):
            resp = self.client.post(
                "/extract/jobs/folder",
                json={"folder_path": str(folder), "password": None, "account_hint": "default"},
                headers=headers,
            )
            self.assertEqual(resp.status_code, 200, resp.text)
            job_id = resp.json()["job_id"]

            current = self.client.get("/extract/jobs/current", headers=headers)
            self.assertEqual(current.status_code, 200, current.text)
            self.assertEqual(current.json()["job_id"], job_id)

            for _ in range(40):
                job = self.client.get(f"/extract/jobs/{job_id}", headers=headers).json()
                if job.get("status") == "complete":
                    break
                time.sleep(0.05)
            self.assertEqual(job["status"], "complete")
            self.assertEqual(job["processed_files"], 1)
            self.assertEqual(job["raw_rows"], 5)
            self.assertEqual(job["canonical_added"], 4)
            self.assertEqual(job["files"][0]["password_source"], "account_number")

        if pdf_path.exists():
            pdf_path.unlink()
        if folder.exists():
            folder.rmdir()


if __name__ == "__main__":
    unittest.main()
