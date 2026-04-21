from __future__ import annotations

import argparse
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv


def _db_path() -> Path:
    base_dir = Path(__file__).resolve().parents[1]
    load_dotenv(base_dir / ".env")
    return Path(os.getenv("SQLITE_PATH", str(base_dir / "data" / "app.db")))


def _connect():
    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def _fetch_all(conn, query, params=()):
    cur = conn.execute(query, params)
    return [dict(row) for row in cur.fetchall()]


def _snapshot(conn, limit):
    totals = _fetch_all(
        conn,
        """
        SELECT
            (SELECT COUNT(*) FROM statements) AS statements,
            (SELECT COUNT(*) FROM pages) AS pages,
            (SELECT COUNT(*) FROM transactions) AS transactions
        """,
    )
    totals = totals[0] if totals else {"statements": 0, "pages": 0, "transactions": 0}

    status_counts = _fetch_all(
        conn,
        "SELECT status, COUNT(*) AS count FROM statements GROUP BY status",
    )
    status_map = {row["status"]: row["count"] for row in status_counts}

    recent = _fetch_all(
        conn,
        """
        SELECT statement_id, filename, status, created_at, alerts
        FROM statements
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (limit,),
    )

    page_counts = _fetch_all(
        conn,
        "SELECT statement_id, COUNT(*) AS pages FROM pages GROUP BY statement_id",
    )
    txn_counts = _fetch_all(
        conn,
        "SELECT statement_id, COUNT(*) AS txns FROM transactions GROUP BY statement_id",
    )
    pages_map = {row["statement_id"]: row["pages"] for row in page_counts}
    txns_map = {row["statement_id"]: row["txns"] for row in txn_counts}

    print(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    print(
        f"totals: statements={totals['statements']} pages={totals['pages']} "
        f"txns={totals['transactions']}"
    )
    if status_map:
        status_str = " ".join([f"{k}={v}" for k, v in sorted(status_map.items())])
        print(f"status: {status_str}")

    for row in recent:
        sid = row["statement_id"]
        pages = pages_map.get(sid, 0)
        txns = txns_map.get(sid, 0)
        alerts = row.get("alerts") or 0
        print(
            f"{row['created_at']} {row['status']} pages={pages} txns={txns} "
            f"alerts={alerts} file={row['filename']} id={sid}"
        )
    print("-" * 60)


def main():
    parser = argparse.ArgumentParser(description="Poll extraction status from SQLite.")
    parser.add_argument("--interval", type=int, default=5, help="Seconds between polls.")
    parser.add_argument("--limit", type=int, default=10, help="Recent statements to show.")
    parser.add_argument("--once", action="store_true", help="Run once and exit.")
    args = parser.parse_args()

    try:
        conn = _connect()
    except sqlite3.Error as exc:
        print(f"DB error: {exc}")
        return

    while True:
        try:
            _snapshot(conn, args.limit)
        except sqlite3.OperationalError as exc:
            print(f"DB error: {exc}")
            return
        if args.once or args.interval <= 0:
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
