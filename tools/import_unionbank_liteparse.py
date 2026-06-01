#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api.routes_phonepe import _get_or_create_account  # noqa: E402
from backend.auth.routes import _get_or_create_local_user  # noqa: E402
from backend.db.sqlite import init_db  # noqa: E402
from backend.extraction.local_store import store_parsed_statement  # noqa: E402
from backend.extraction.unionbank_liteparse import parse_unionbank_pdf  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Import selectable Union Bank PDFs into local SQLite with LiteParse.")
    parser.add_argument("paths", nargs="+", help="Union Bank statement PDF paths")
    parser.add_argument("--password", required=True, help="PDF password")
    parser.add_argument("--account-hint", default="default")
    parser.add_argument("--group-id", default="default")
    args = parser.parse_args()

    init_db()
    user = _get_or_create_local_user()
    account = _get_or_create_account(user["user_id"], args.account_hint)
    results = []
    for raw_path in args.paths:
        path = Path(raw_path).expanduser().resolve()
        statement_id = str(uuid4())
        parsed = parse_unionbank_pdf(path, args.password, user["user_id"], account["account_id"], statement_id, args.group_id)
        result = store_parsed_statement(
            path,
            parsed,
            user["user_id"],
            account["account_id"],
            args.group_id,
            "unionbank_liteparse",
            source_password=args.password,
        )
        results.append(result)
        diagnostics = result.get("diagnostics") or {}
        print(
            f"{result.get('status')}: {result.get('file')} "
            f"pages={result.get('pages_total') or diagnostics.get('pages_total')} "
            f"starts={diagnostics.get('transaction_starts')} "
            f"parsed={diagnostics.get('parsed_rows')} "
            f"added={result.get('canonical_added')} reused={result.get('canonical_reused')}"
        )

    print(
        json.dumps(
            {
                "processed": sum(1 for row in results if row.get("status") == "processed"),
                "skipped": sum(1 for row in results if row.get("status") == "skipped"),
                "needs_review": sum(1 for row in results if row.get("status") == "needs_review"),
                "raw_rows": sum(int(row.get("raw_rows") or 0) for row in results),
                "canonical_added": sum(int(row.get("canonical_added") or 0) for row in results),
                "canonical_reused": sum(int(row.get("canonical_reused") or 0) for row in results),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
