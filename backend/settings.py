from __future__ import annotations

import os
from pathlib import Path
import json

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MM_MODEL = os.getenv("OPENAI_MM_MODEL", "gpt-4.1-mini")
OPENAI_EMBED_MODEL = os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small")
def _float_or_none(value: str | None):
    try:
        return float(value) if value else None
    except ValueError:
        return None


def _list_or_empty(value: str | None):
    if not value:
        return []
    try:
        parsed = json.loads(value)
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    except json.JSONDecodeError:
        pass
    return [item.strip() for item in value.split(",") if item.strip()]

OPENAI_PRICE_INPUT_PER_1M = _float_or_none(os.getenv("OPENAI_PRICE_INPUT_PER_1M"))
OPENAI_PRICE_OUTPUT_PER_1M = _float_or_none(os.getenv("OPENAI_PRICE_OUTPUT_PER_1M"))
OPENAI_FT_PRICE_INPUT_PER_1M = _float_or_none(os.getenv("OPENAI_FT_PRICE_INPUT_PER_1M"))
OPENAI_FT_PRICE_CACHED_INPUT_PER_1M = _float_or_none(os.getenv("OPENAI_FT_PRICE_CACHED_INPUT_PER_1M"))
OPENAI_FT_PRICE_OUTPUT_PER_1M = _float_or_none(os.getenv("OPENAI_FT_PRICE_OUTPUT_PER_1M"))
OPENAI_FT_PRICE_TRAINING_PER_1M = _float_or_none(os.getenv("OPENAI_FT_PRICE_TRAINING_PER_1M"))

SQLITE_PATH = Path(os.getenv("SQLITE_PATH", str(BASE_DIR / "data" / "app.db"))).resolve()

DATA_ROOT = Path(os.getenv("DATA_ROOT", str(BASE_DIR / "input"))).resolve()
ARTIFACT_ROOT = Path(
    os.getenv("ARTIFACT_ROOT", str(BASE_DIR / "data" / "artifacts"))
).resolve()

API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", "8071"))

UI_HOST = os.getenv("UI_HOST", "0.0.0.0")
UI_PORT = int(os.getenv("UI_PORT", "8072"))

JWT_SECRET = os.getenv("JWT_SECRET", "change_me")
JWT_EXP_MINUTES = int(os.getenv("JWT_EXP_MINUTES", "1440"))

DEFAULT_ACCOUNT_NUMBER = os.getenv("DEFAULT_ACCOUNT_NUMBER", "554302010006253")
DEFAULT_CUSTOMER_ID = os.getenv("DEFAULT_CUSTOMER_ID", "")
DEFAULT_ACCOUNT_HINT = os.getenv("DEFAULT_ACCOUNT_HINT", "default")
DEFAULT_EXTRA_PASSWORDS = _list_or_empty(os.getenv("DEFAULT_EXTRA_PASSWORDS"))
PHONEPE_PASSWORDS = _list_or_empty(os.getenv("PHONEPE_PASSWORDS"))
