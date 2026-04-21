from __future__ import annotations

import argparse
import calendar
import os
import shutil
import sqlite3
from datetime import date, datetime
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


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def _month_iter(start: date, end: date):
    cursor = date(start.year, start.month, 1)
    while cursor <= end:
        yield cursor.year, cursor.month
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)


def _month_bounds(year: int, month: int):
    first = date(year, month, 1)
    last_day = calendar.monthrange(year, month)[1]
    last = date(year, month, last_day)
    return first, last


def _range_days(start: date, end: date) -> int:
    return (end - start).days + 1


def _created_ts(value: str | None) -> float:
    if not value:
        return 0.0
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return 0.0


def _pick_winners(statements):
    by_month = {}
    for stmt in statements:
        start = stmt["start"]
        end = stmt["end"]
        for year, month in _month_iter(start, end):
            month_start, month_end = _month_bounds(year, month)
            if end < month_start or start > month_end:
                continue
            full = start <= month_start and end >= month_end
            score = 2 if full else 1
            key = f"{year:04d}-{month:02d}"
            by_month.setdefault(key, []).append(
                {
                    "statement_id": stmt["statement_id"],
                    "score": score,
                    "range_days": stmt["range_days"],
                    "created_ts": stmt["created_ts"],
                }
            )

    winners = set()
    for month, candidates in by_month.items():
        candidates.sort(
            key=lambda c: (
                -c["score"],
                c["range_days"],
                -c["created_ts"],
                c["statement_id"],
            )
        )
        winners.add(candidates[0]["statement_id"])
        if len(candidates) > 1:
            for c in candidates[1:]:
                c["loses_to"] = candidates[0]["statement_id"]
    return winners


def _archive_path(root: Path, filename: str, statement_id: str) -> Path:
    dest = root / filename
    if dest.exists():
        stem = dest.stem
        suffix = dest.suffix
        dest = root / f"{stem}__{statement_id}{suffix}"
    return dest


def main():
    parser = argparse.ArgumentParser(
        description="Remove overlapping statements (keep best coverage per month)."
    )
    parser.add_argument("--email", required=True, help="User email to process.")
    parser.add_argument("--apply", action="store_true", help="Apply deletions.")
    parser.add_argument(
        "--archive",
        action="store_true",
        help="Move dropped PDFs into input/_overlap to avoid reprocessing.",
    )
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

    rows = cur.execute(
        """
        SELECT statement_id, filename, storage_relpath, doc_hash, created_at, earliest_date, latest_date
        FROM statements
        WHERE user_id = ? AND earliest_date IS NOT NULL AND latest_date IS NOT NULL
        ORDER BY created_at ASC
        """,
        (user_id,),
    ).fetchall()

    statements = []
    for row in rows:
        start = _parse_date(row["earliest_date"])
        end = _parse_date(row["latest_date"])
        if not start or not end:
            continue
        statements.append(
            {
                "statement_id": row["statement_id"],
                "filename": row["filename"],
                "doc_hash": row["doc_hash"],
                "created_at": row["created_at"],
                "start": start,
                "end": end,
                "range_days": _range_days(start, end),
                "created_ts": _created_ts(row["created_at"]),
            }
        )

    if not statements:
        print("no statements with date ranges found")
        return

    winners = _pick_winners(statements)
    keep = [s for s in statements if s["statement_id"] in winners]
    drop = [s for s in statements if s["statement_id"] not in winners]

    print(f"keep {len(keep)} drop {len(drop)}")
    for stmt in drop:
        print(
            f"drop {stmt['statement_id']} {stmt['filename']} "
            f"{stmt['start']}..{stmt['end']}"
        )

    if not args.apply or not drop:
        return

    artifact_root = _artifact_root()
    input_root = _input_root()
    archive_root = input_root / "_overlap"
    if args.archive:
        archive_root.mkdir(parents=True, exist_ok=True)

    keep_filenames = {s["filename"] for s in keep}

    for stmt in drop:
        sid = stmt["statement_id"]
        cur.execute("DELETE FROM pages WHERE statement_id = ?", (sid,))
        cur.execute("DELETE FROM transactions WHERE statement_id = ?", (sid,))
        cur.execute("DELETE FROM alerts WHERE statement_id = ?", (sid,))
        cur.execute("DELETE FROM statements WHERE statement_id = ?", (sid,))
        artifact_dir = artifact_root / user_id / sid
        if artifact_dir.exists():
            shutil.rmtree(artifact_dir)

        if args.archive and stmt["filename"] not in keep_filenames:
            src = resolve_statement_path(user_doc, stmt)
            if src.exists():
                dst = _archive_path(archive_root, stmt["filename"], sid)
                shutil.move(str(src), str(dst))

    conn.commit()


if __name__ == "__main__":
    main()
