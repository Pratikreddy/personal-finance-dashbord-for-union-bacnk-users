from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from backend.settings import DATA_ROOT


def user_slug(email: str | None, user_id: str) -> str:
    local = (email or "").split("@", 1)[0].strip().lower()
    slug = re.sub(r"[^a-z0-9]+", "-", local).strip("-")
    return slug or user_id.replace("-", "")[:12]


def parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def statement_period(statement: dict) -> tuple[date | None, date | None]:
    meta = statement.get("statement_meta")
    if isinstance(meta, str):
        try:
            meta = json.loads(meta)
        except json.JSONDecodeError:
            meta = {}
    meta = meta or {}
    start = parse_iso_date(meta.get("statement_period_start")) or parse_iso_date(statement.get("earliest_date"))
    end = parse_iso_date(meta.get("statement_period_end")) or parse_iso_date(statement.get("latest_date"))
    return start, end


def period_token(start: date | None, end: date | None) -> str | None:
    if not start and not end:
        return None
    start = start or end
    end = end or start
    if not start or not end:
        return None
    start_token = start.strftime("%Y-%m")
    end_token = end.strftime("%Y-%m")
    if start_token == end_token:
        return start_token
    return f"{start_token}__{end_token}"


def statement_storage_relpath(user: dict, statement: dict) -> str | None:
    start, end = statement_period(statement)
    token = period_token(start, end)
    if not token:
        return None
    year = (start or end).strftime("%Y")
    original = Path(statement.get("filename") or "statement.pdf")
    suffix = original.suffix or ".pdf"
    filename = f"{token}{suffix.lower()}"
    return str(Path(user_slug(user.get("email"), user.get("user_id", ""))) / year / token / filename)


def resolve_statement_path(user: dict, statement: dict) -> Path:
    relpath = statement.get("storage_relpath")
    if relpath:
        path = (DATA_ROOT / relpath).resolve()
        if path.exists():
            return path
    legacy = (DATA_ROOT / statement["filename"]).resolve()
    if legacy.exists():
        return legacy
    matches = sorted(DATA_ROOT.rglob(statement["filename"]))
    if matches:
        return matches[0].resolve()
    if relpath:
        return (DATA_ROOT / relpath).resolve()
    return legacy
