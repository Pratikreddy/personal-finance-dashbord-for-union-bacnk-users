from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sqlite3
from pathlib import Path

from backend.utils.storage_paths import resolve_statement_path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - fallback when python-dotenv is unavailable
    def load_dotenv(path: Path | None = None):  # type: ignore[override]
        if not path:
            return False
        try:
            for line in Path(path).read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                os.environ.setdefault(key, value)
        except FileNotFoundError:
            return False
        return True


def _db_path() -> Path:
    base_dir = Path(__file__).resolve().parents[1]
    load_dotenv(base_dir / ".env")
    return Path(os.getenv("SQLITE_PATH", str(base_dir / "data" / "app.db")))


def _input_root() -> Path:
    base_dir = Path(__file__).resolve().parents[1]
    load_dotenv(base_dir / ".env")
    return Path(os.getenv("DATA_ROOT", str(base_dir / "input")))


def _artifact_root() -> Path:
    base_dir = Path(__file__).resolve().parents[1]
    load_dotenv(base_dir / ".env")
    return Path(os.getenv("ARTIFACT_ROOT", str(base_dir / "data" / "artifacts")))


def _hash_file(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha256(data).hexdigest()


def _choose_keep(rows, file_hash: str | None):
    if file_hash:
        for r in rows:
            if r["doc_hash"] == file_hash:
                return r
    return rows[-1]


def main():
    parser = argparse.ArgumentParser(description="Remove duplicate statements by filename/date range.")
    parser.add_argument("--email", required=True, help="User email to dedupe.")
    parser.add_argument("--apply", action="store_true", help="Apply deletions.")
    args = parser.parse_args()

    conn = sqlite3.connect(_db_path())
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    user = cur.execute("SELECT user_id FROM users WHERE email = ?", (args.email,)).fetchone()
    if not user:
        print("user not found")
        return
    user_id = user["user_id"]
    user_doc = {"user_id": user_id, "email": args.email}

    groups = cur.execute(
        """
        SELECT filename, earliest_date, latest_date, COUNT(*) AS count
        FROM statements
        WHERE user_id = ?
        GROUP BY filename, earliest_date, latest_date
        HAVING COUNT(*) > 1
        """,
        (user_id,),
    ).fetchall()

    if not groups:
        print("no duplicates found")
        return

    input_root = _input_root()
    artifact_root = _artifact_root()

    for g in groups:
        filename = g["filename"]
        rows = cur.execute(
            """
            SELECT statement_id, doc_hash, created_at
                 , storage_relpath, filename, earliest_date, latest_date
            FROM statements
            WHERE user_id = ? AND filename = ? AND earliest_date IS ? AND latest_date IS ?
            ORDER BY created_at
            """,
            (user_id, filename, g["earliest_date"], g["latest_date"]),
        ).fetchall()

        file_hash = None
        file_path = resolve_statement_path(user_doc, dict(rows[-1]))
        if file_path.exists():
            file_hash = _hash_file(file_path)

        keep = _choose_keep(rows, file_hash)
        drop = [r for r in rows if r["statement_id"] != keep["statement_id"]]

        print(f"{filename}: keep {keep['statement_id']} drop {len(drop)}")
        for d in drop:
            print(f"  drop {d['statement_id']} {d['doc_hash'][:12]} {d['created_at']}")

        if not args.apply:
            continue

        for d in drop:
            sid = d["statement_id"]
            cur.execute("DELETE FROM pages WHERE statement_id = ?", (sid,))
            cur.execute("DELETE FROM transactions WHERE statement_id = ?", (sid,))
            cur.execute("DELETE FROM alerts WHERE statement_id = ?", (sid,))
            cur.execute("DELETE FROM statements WHERE statement_id = ?", (sid,))
            artifact_dir = artifact_root / user_id / sid
            if artifact_dir.exists():
                shutil.rmtree(artifact_dir)

    if args.apply:
        conn.commit()


if __name__ == "__main__":
    main()
