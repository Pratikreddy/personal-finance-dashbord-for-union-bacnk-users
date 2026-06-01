#!/usr/bin/env python3
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from pathlib import Path
import sqlite3
import sys
from uuid import uuid5, NAMESPACE_URL

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.extraction.unionbank_liteparse import parse_unionbank_pdf  # noqa: E402
from backend.settings import (  # noqa: E402
    DATA_ROOT,
    DEFAULT_ACCOUNT_NUMBER,
    DEFAULT_CUSTOMER_ID,
    DEFAULT_EXTRA_PASSWORDS,
    SQLITE_PATH,
)
from backend.utils.hashing import sha256_bytes  # noqa: E402


CORE_FIELDS = ("txn_date", "debit", "credit", "signed_amount", "balance")


@dataclass(frozen=True)
class StatementTarget:
    statement_id: str
    user_id: str
    account_id: str
    group_id: str | None
    filename: str
    doc_hash: str
    storage_relpath: str | None
    source_kind: str | None


def _money(value) -> str | None:
    if value is None or value == "":
        return None
    try:
        return str(Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, ValueError):
        return str(value)


def _norm_text(value: str | None) -> str:
    return " ".join((value or "").split()).strip().casefold()


def core_key(row: dict) -> tuple:
    return (
        row.get("txn_date") or "",
        _money(row.get("debit")),
        _money(row.get("credit")),
        _money(row.get("signed_amount")),
        _money(row.get("balance")),
    )


def compare_rows(trusted_rows: list[dict], liteparse_rows: list[dict], sample_limit: int = 5) -> dict:
    trusted_core = Counter(core_key(row) for row in trusted_rows)
    liteparse_core = Counter(core_key(row) for row in liteparse_rows)
    missing_core = trusted_core - liteparse_core
    extra_core = liteparse_core - trusted_core

    trusted_by_core: dict[tuple, list[dict]] = defaultdict(list)
    liteparse_by_core: dict[tuple, list[dict]] = defaultdict(list)
    for row in trusted_rows:
        trusted_by_core[core_key(row)].append(row)
    for row in liteparse_rows:
        liteparse_by_core[core_key(row)].append(row)

    comparable = 0
    ref_matches = 0
    description_matches = 0
    ref_mismatches: list[dict] = []
    description_mismatches: list[dict] = []

    for key in sorted((trusted_core & liteparse_core).keys()):
        pair_count = min(len(trusted_by_core[key]), len(liteparse_by_core[key]))
        trusted_group = trusted_by_core[key][:pair_count]
        liteparse_group = liteparse_by_core[key][:pair_count]
        for trusted, parsed in zip(trusted_group, liteparse_group):
            comparable += 1
            trusted_ref = _norm_text(trusted.get("ref"))
            parsed_ref = _norm_text(parsed.get("ref"))
            trusted_desc = _norm_text(trusted.get("description"))
            parsed_desc = _norm_text(parsed.get("description"))
            if trusted_ref == parsed_ref:
                ref_matches += 1
            elif len(ref_mismatches) < sample_limit:
                ref_mismatches.append(
                    {
                        "core": dict(zip(CORE_FIELDS, key)),
                        "trusted_ref": trusted.get("ref") or "",
                        "liteparse_ref": parsed.get("ref") or "",
                    }
                )
            if trusted_desc == parsed_desc:
                description_matches += 1
            elif len(description_mismatches) < sample_limit:
                description_mismatches.append(
                    {
                        "core": dict(zip(CORE_FIELDS, key)),
                        "trusted_description": trusted.get("description") or "",
                        "liteparse_description": parsed.get("description") or "",
                    }
                )

    row_count_match = len(trusted_rows) == len(liteparse_rows)
    core_match = trusted_core == liteparse_core
    return {
        "trusted_row_count": len(trusted_rows),
        "liteparse_row_count": len(liteparse_rows),
        "row_count_match": row_count_match,
        "core_ledger_multiset_match": core_match,
        "migration_ready": row_count_match and core_match,
        "core_missing_count": sum(missing_core.values()),
        "core_extra_count": sum(extra_core.values()),
        "core_missing_samples": _counter_samples(missing_core, sample_limit),
        "core_extra_samples": _counter_samples(extra_core, sample_limit),
        "comparable_core_rows": comparable,
        "ref_match_count": ref_matches,
        "ref_match_rate": _rate(ref_matches, comparable),
        "description_match_count": description_matches,
        "description_match_rate": _rate(description_matches, comparable),
        "ref_mismatch_samples": ref_mismatches,
        "description_mismatch_samples": description_mismatches,
    }


def _counter_samples(counter: Counter, sample_limit: int) -> list[dict]:
    samples = []
    for key, count in counter.most_common(sample_limit):
        samples.append({"count": count, "core": dict(zip(CORE_FIELDS, key))})
    return samples


def _rate(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def load_targets(conn: sqlite3.Connection, source_kind: str, statement_ids: list[str]) -> list[StatementTarget]:
    where = ["coalesce(source_kind, 'unionbank') = ?"]
    params: list[str] = [source_kind]
    if statement_ids:
        where.append("statement_id IN ({})".format(",".join("?" for _ in statement_ids)))
        params.extend(statement_ids)
    rows = conn.execute(
        f"""
        SELECT statement_id, user_id, account_id, group_id, filename, doc_hash, storage_relpath, source_kind
        FROM statements
        WHERE {" AND ".join(where)}
        ORDER BY earliest_date, created_at, filename
        """,
        params,
    ).fetchall()
    return [StatementTarget(**dict(row)) for row in rows]


def load_trusted_rows(conn: sqlite3.Connection, statement_id: str) -> list[dict]:
    rows = conn.execute(
        """
        SELECT txn_date, description, debit, credit, signed_amount, balance, ref, source_page, source_row_idx
        FROM transactions
        WHERE statement_id = ?
        ORDER BY source_page, source_row_idx, txn_date, rowid
        """,
        (statement_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def load_password_candidates(conn: sqlite3.Connection, explicit_passwords: list[str]) -> list[str]:
    candidates: list[str] = []
    candidates.extend(explicit_passwords)
    rows = conn.execute(
        """
        SELECT setting_key, setting_value
        FROM local_settings
        WHERE setting_key IN ('account_number', 'customer_id', 'extra_passwords')
        ORDER BY setting_key
        """
    ).fetchall()
    for row in rows:
        key = row["setting_key"]
        value = (row["setting_value"] or "").strip()
        if key == "extra_passwords":
            try:
                candidates.extend(str(item).strip() for item in json.loads(value) if str(item).strip())
            except json.JSONDecodeError:
                candidates.extend(item.strip() for item in value.split(",") if item.strip())
        elif value:
            candidates.append(value)
    candidates.extend([DEFAULT_ACCOUNT_NUMBER, DEFAULT_CUSTOMER_ID, *DEFAULT_EXTRA_PASSWORDS])

    unique = []
    seen = set()
    for candidate in candidates:
        candidate = (candidate or "").strip()
        if candidate and candidate not in seen:
            seen.add(candidate)
            unique.append(candidate)
    return unique


def build_pdf_hash_index(input_root: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for path in sorted(input_root.rglob("*.pdf")):
        try:
            index.setdefault(sha256_bytes(path.read_bytes()), path.resolve())
        except OSError:
            continue
    return index


def resolve_pdf_path(target: StatementTarget, input_root: Path, hash_index: dict[str, Path]) -> Path | None:
    candidates = []
    if target.storage_relpath:
        candidates.append(input_root / target.storage_relpath)
    candidates.append(input_root / target.filename)
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved.exists():
            try:
                if sha256_bytes(resolved.read_bytes()) == target.doc_hash:
                    return resolved
            except OSError:
                continue
    return hash_index.get(target.doc_hash)


def parse_with_candidates(path: Path, passwords: list[str], target: StatementTarget):
    last_error = None
    statement_id = str(uuid5(NAMESPACE_URL, f"liteparse-validation:{target.doc_hash}"))
    for password in passwords or [""]:
        try:
            return parse_unionbank_pdf(
                path,
                password,
                target.user_id,
                target.account_id,
                statement_id,
                target.group_id or "default",
            )
        except Exception as exc:  # LiteParse raises several PDF/password exceptions.
            last_error = exc
    raise RuntimeError(str(last_error) if last_error else "parse failed")


def validate_targets(
    conn: sqlite3.Connection,
    targets: list[StatementTarget],
    input_root: Path,
    passwords: list[str],
    sample_limit: int,
) -> list[dict]:
    hash_index = build_pdf_hash_index(input_root)
    results = []
    for target in targets:
        pdf_path = resolve_pdf_path(target, input_root, hash_index)
        trusted_rows = load_trusted_rows(conn, target.statement_id)
        result = {
            "source_file_path": str(pdf_path) if pdf_path else None,
            "trusted_statement_id": target.statement_id,
            "trusted_filename": target.filename,
            "doc_hash": target.doc_hash,
            "trusted_row_count": len(trusted_rows),
            "status": "missing_source_pdf" if not pdf_path else "pending",
        }
        if not pdf_path:
            results.append(result)
            continue
        try:
            parsed = parse_with_candidates(pdf_path, passwords, target)
        except Exception as exc:
            result.update({"status": "parse_failed", "error": str(exc)})
            results.append(result)
            continue
        comparison = compare_rows(trusted_rows, parsed.rows, sample_limit=sample_limit)
        result.update(
            {
                "status": "validated",
                "liteparse_parsed_rows": len(parsed.rows),
                "liteparse_diagnostics": parsed.diagnostics,
                **comparison,
            }
        )
        result["migration_ready"] = bool(
            result["row_count_match"] and result["core_ledger_multiset_match"]
        )
        results.append(result)
    return results


def print_text_report(results: list[dict]) -> None:
    for row in results:
        print(f"\n{row['trusted_statement_id']} | {row['trusted_filename']}")
        print(f"  source_file_path: {row.get('source_file_path') or 'MISSING'}")
        print(f"  trusted_row_count: {row.get('trusted_row_count')}")
        if row["status"] != "validated":
            print(f"  status: {row['status']}")
            if row.get("error"):
                print(f"  error: {row['error']}")
            continue
        print(
            "  liteparse_parsed_rows: {liteparse_parsed_rows} | row_count_match: {row_count_match} | "
            "core_ledger_multiset_match: {core_ledger_multiset_match} | migration_ready: {migration_ready}".format(**row)
        )
        print(
            "  ref_match: {}/{} ({}) | description_match: {}/{} ({})".format(
                row["ref_match_count"],
                row["comparable_core_rows"],
                row["ref_match_rate"],
                row["description_match_count"],
                row["comparable_core_rows"],
                row["description_match_rate"],
            )
        )
        if row["core_missing_count"] or row["core_extra_count"]:
            print(f"  core_missing_count: {row['core_missing_count']} | core_extra_count: {row['core_extra_count']}")
            print(f"  core_missing_samples: {json.dumps(row['core_missing_samples'], ensure_ascii=False)}")
            print(f"  core_extra_samples: {json.dumps(row['core_extra_samples'], ensure_ascii=False)}")
        if row["ref_mismatch_samples"]:
            print(f"  ref_mismatch_samples: {json.dumps(row['ref_mismatch_samples'], ensure_ascii=False)}")
        if row["description_mismatch_samples"]:
            print(
                "  description_mismatch_samples: "
                f"{json.dumps(row['description_mismatch_samples'], ensure_ascii=False)}"
            )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate Union Bank LiteParse rows against trusted stored extraction rows without importing."
    )
    parser.add_argument("--db", type=Path, default=SQLITE_PATH)
    parser.add_argument("--input-root", type=Path, default=DATA_ROOT)
    parser.add_argument("--password", action="append", default=[], help="PDF password candidate; can be repeated.")
    parser.add_argument("--statement-id", action="append", default=[], help="Restrict validation to a statement id.")
    parser.add_argument("--source-kind", default="unionbank", help="Trusted statement source_kind to validate.")
    parser.add_argument("--sample-limit", type=int, default=5)
    parser.add_argument("--json", action="store_true", help="Emit JSON report.")
    parser.add_argument(
        "--fail-on-mismatch",
        action="store_true",
        help="Exit 1 unless every target is present, parses, and has a matching core ledger.",
    )
    args = parser.parse_args()

    conn = _connect_ro(args.db)
    targets = load_targets(conn, args.source_kind, args.statement_id)
    passwords = load_password_candidates(conn, args.password)
    results = validate_targets(conn, targets, args.input_root, passwords, args.sample_limit)
    if args.json:
        print(json.dumps(results, indent=2, ensure_ascii=False))
    else:
        print_text_report(results)
        validated = sum(1 for row in results if row["status"] == "validated")
        missing = [row for row in results if row["status"] == "missing_source_pdf"]
        failed = [row for row in results if row["status"] == "parse_failed"]
        row_matches = sum(1 for row in results if row.get("row_count_match") is True)
        core_matches = sum(1 for row in results if row.get("core_ledger_multiset_match") is True)
        ready = sum(1 for row in results if row.get("migration_ready") is True)
        print(
            f"\nSummary: targets={len(results)} validated={validated} missing_source_pdfs={len(missing)} "
            f"parse_failed={len(failed)} row_count_matches={row_matches} core_matches={core_matches} "
            f"migration_ready={ready}"
        )
        if missing:
            print("Missing source PDFs:")
            for row in missing:
                print(f"  {row['trusted_statement_id']} | {row['trusted_filename']} | {row['doc_hash']}")
    if args.fail_on_mismatch and not all(row.get("migration_ready") is True for row in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
