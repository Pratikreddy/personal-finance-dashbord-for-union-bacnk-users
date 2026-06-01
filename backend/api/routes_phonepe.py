from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from backend.auth.routes import get_current_user
from backend.db.sqlite import execute, fetch_one
from backend.extraction.local_store import store_parsed_statement
from backend.extraction.phonepe_liteparse import parse_phonepe_pdf
from backend.settings import DEFAULT_ACCOUNT_HINT, PHONEPE_PASSWORDS

router = APIRouter(prefix="/phonepe", tags=["phonepe"])


class PhonePeImportRequest(BaseModel):
    paths: list[str]
    password: str | None = None
    account_hint: str | None = None
    group_id: str = "phonepe"


def _get_or_create_account(user_id: str, account_hint: str | None):
    account_id = (account_hint or DEFAULT_ACCOUNT_HINT or "default").strip() or "default"
    account = fetch_one("SELECT * FROM accounts WHERE user_id = ? AND account_id = ?", (user_id, account_id))
    if account:
        return account
    now = datetime.now(timezone.utc).isoformat()
    execute(
        "INSERT INTO accounts (user_id, account_id, label, created_at) VALUES (?, ?, ?, ?)",
        (user_id, account_id, account_id, now),
    )
    return {"user_id": user_id, "account_id": account_id, "label": account_id, "created_at": now}


def _password_candidates(entered: str | None) -> list[str]:
    candidates = [entered or "", *PHONEPE_PASSWORDS]
    unique = []
    seen = set()
    for candidate in candidates:
        value = (candidate or "").strip()
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def _candidate_paths(paths: list[str]) -> list[Path]:
    output = []
    for raw in paths:
        path = Path(raw).expanduser().resolve()
        if not path.exists():
            raise HTTPException(status_code=404, detail=f"File not found: {path}")
        if path.suffix.lower() != ".pdf":
            raise HTTPException(status_code=400, detail=f"Only PDF files are supported: {path}")
        output.append(path)
    return output


def _try_parse_phonepe(path: Path, passwords: list[str], user_id: str, account_id: str, statement_id: str, group_id: str):
    last_error: Exception | None = None
    for password in passwords or [""]:
        try:
            return parse_phonepe_pdf(path, password, user_id, account_id, statement_id, group_id), "entered_or_saved", password
        except Exception as exc:
            last_error = exc
            continue
    raise HTTPException(status_code=400, detail=f"PhonePe parse failed for {path.name}: {last_error}")


def import_phonepe_path(
    path: Path,
    user_id: str,
    account_id: str,
    passwords: list[str],
    group_id: str = "phonepe",
) -> dict:
    statement_id = str(uuid4())
    parsed, password_source, password = _try_parse_phonepe(path, passwords, user_id, account_id, statement_id, group_id)
    result = store_parsed_statement(path, parsed, user_id, account_id, group_id, "phonepe", source_password=password)
    result["password_source"] = password_source
    return result


@router.post("/import_paths")
def import_phonepe_paths(payload: PhonePeImportRequest, user=Depends(get_current_user)):
    if not payload.paths:
        raise HTTPException(status_code=400, detail="No PDF paths supplied")
    account = _get_or_create_account(user.get("user_id"), payload.account_hint)
    passwords = _password_candidates(payload.password)
    if not passwords:
        raise HTTPException(status_code=400, detail="PhonePe password is required")

    results = []
    for path in _candidate_paths(payload.paths):
        results.append(
            import_phonepe_path(
                path,
                user.get("user_id"),
                account["account_id"],
                passwords,
                payload.group_id or "phonepe",
            )
        )

    return {
        "processed": sum(1 for row in results if row.get("status") == "processed"),
        "skipped": sum(1 for row in results if row.get("status") == "skipped"),
        "needs_review": sum(1 for row in results if row.get("status") == "needs_review"),
        "raw_rows": sum(int(row.get("raw_rows") or 0) for row in results),
        "canonical_added": sum(int(row.get("canonical_added") or 0) for row in results),
        "canonical_reused": sum(int(row.get("canonical_reused") or 0) for row in results),
        "files": results,
    }
