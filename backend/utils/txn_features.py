from __future__ import annotations

import re

TYPE_PATTERNS = (
    ("UPI", "UPI"),
    ("NEFT", "NEFT"),
    ("IMPS", "IMPS"),
    ("RTGS", "RTGS"),
    ("ATM", "ATM"),
    ("POS", "CARD"),
    ("CARD", "CARD"),
    ("CASH", "CASH"),
    ("CHEQUE", "CHEQUE"),
    ("CHQ", "CHEQUE"),
)

TOKEN_STOPWORDS = {
    "UPI",
    "UPIAR",
    "UPIAB",
    "NEFT",
    "IMPS",
    "RTGS",
    "DR",
    "CR",
    "PYTM",
    "PAYTM",
    "UBIN",
    "HDFC",
    "ICIC",
    "ICI",
    "YESB",
    "SBIN",
    "AXIS",
    "KOTAK",
    "SBI",
    "BANK",
    "POS",
    "ATM",
    "CARD",
}


def txn_type(description: str | None) -> str:
    text = (description or "").upper()
    for pattern, label in TYPE_PATTERNS:
        if pattern in text:
            return label
    return "OTHER"


def extract_counterparty(description: str | None) -> str | None:
    if not description:
        return None
    parts = [p.strip() for p in description.split("/") if p.strip()]
    for idx, part in enumerate(parts):
        if part.upper() in {"DR", "CR"} and idx + 1 < len(parts):
            candidate = parts[idx + 1].strip()
            if candidate:
                return candidate
    tokens = re.split(r"[\s/:-]+", description)
    for token in tokens:
        cleaned = re.sub(r"[^A-Za-z0-9]", "", token)
        if len(cleaned) < 4:
            continue
        if cleaned.upper() in TOKEN_STOPWORDS:
            continue
        if cleaned.isdigit():
            continue
        return cleaned
    return None


def normalize_counterparty(name: str | None) -> str | None:
    if not name:
        return None
    text = re.sub(r"[^A-Za-z0-9]", " ", name.upper())
    text = re.sub(r"\d+", " ", text)
    tokens = [t for t in text.split() if t and t not in TOKEN_STOPWORDS]
    return " ".join(tokens).strip() or None


def alias_key(name: str | None) -> str | None:
    normalized = normalize_counterparty(name)
    if not normalized:
        return None
    tokens = normalized.split()
    if len(tokens) >= 2 and len(tokens[1]) <= 3 and len(tokens[0]) >= 4:
        return tokens[0]
    return normalized


def apply_alias_rules(text: str | None, rules) -> str | None:
    if not text:
        return None
    lowered = text.lower()
    for rule in rules:
        pattern = (rule.get("pattern") or "").lower()
        if pattern and pattern in lowered:
            return rule.get("canonical")
    return None
