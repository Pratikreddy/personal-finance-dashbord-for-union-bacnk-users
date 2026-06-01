from __future__ import annotations

from pathlib import Path
import json

import streamlit as st

from backend.db.sqlite import get_local_settings
from backend.settings import ARTIFACT_ROOT, DATA_ROOT, DEFAULT_EXTRA_PASSWORDS, PHONEPE_PASSWORDS

DOWNLOADS_DIR = Path.home() / "Downloads"


def _existing(path: Path | None) -> Path | None:
    if path and path.exists():
        return path
    return None


def resolve_page_image(page: dict, statement_id: str) -> Path | None:
    image_path = page.get("image_path")
    if not image_path:
        return None
    image_file = Path(image_path)
    candidates = [
        image_file,
        ARTIFACT_ROOT / statement_id / image_file.name,
        ARTIFACT_ROOT / image_file.name,
    ]
    for candidate in candidates:
        found = _existing(candidate)
        if found:
            return found
    matches = list(ARTIFACT_ROOT.rglob(image_file.name))
    return matches[0] if matches else None


def resolve_statement_pdf(statement_row: dict) -> Path | None:
    relpath = statement_row.get("storage_relpath")
    filename = statement_row.get("filename")
    candidates = []
    if relpath:
        candidates.append(DATA_ROOT / relpath)
        candidates.append(Path(relpath))
    if filename:
        candidates.append(DATA_ROOT / filename)
        candidates.append(DOWNLOADS_DIR / filename)
    for candidate in candidates:
        found = _existing(candidate)
        if found:
            return found
    if filename:
        matches = list(DATA_ROOT.rglob(filename))
        if matches:
            return matches[0]
    return None


@st.cache_data(show_spinner=False)
def render_pdf_page_image(pdf_path: str, page_no: int, passwords: tuple[str, ...] = ()) -> str | None:
    try:
        import fitz
    except Exception:
        return None
    try:
        doc = fitz.open(pdf_path)
        if doc.needs_pass:
            for password in passwords:
                if password and doc.authenticate(password):
                    break
        page = doc.load_page(max(page_no - 1, 0))
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        out_dir = ARTIFACT_ROOT / "_ui_rendered_pages"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{Path(pdf_path).stem}_page_{page_no:04d}.png"
        pix.save(str(out_path))
        doc.close()
        return str(out_path)
    except Exception:
        return None


def candidate_passwords(statement_row: dict) -> tuple[str, ...]:
    values: list[str] = []
    values.extend(DEFAULT_EXTRA_PASSWORDS)
    values.extend(PHONEPE_PASSWORDS)
    user_id = statement_row.get("user_id")
    if user_id:
        stored = get_local_settings(user_id)
        for key in ("account_number", "customer_id", "account_hint"):
            if stored.get(key):
                values.append(stored[key])
        try:
            values.extend(json.loads(stored.get("extra_passwords") or "[]"))
        except json.JSONDecodeError:
            pass
    seen = set()
    output = []
    for value in values:
        cleaned = str(value or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            output.append(cleaned)
    return tuple(output)


def render_page_image_or_text(page: dict, statement_row: dict, statement_id: str, page_no: int) -> None:
    raw = page.get("raw_json") or {}
    page_text = raw.get("text") or ""
    image_file = resolve_page_image(page, statement_id)
    if image_file:
        st.image(str(image_file), caption=f"Page {page_no}")
        return

    pdf_file = resolve_statement_pdf(statement_row)
    if pdf_file:
        rendered = render_pdf_page_image(str(pdf_file), page_no, candidate_passwords(statement_row))
        if rendered:
            st.image(rendered, caption=f"Page {page_no} rendered from source PDF")
            return

    if page_text:
        text_label = "Extracted Page Rows" if raw.get("text_source") == "transaction_raw_lines" else "Page Text"
        st.subheader(text_label)
        st.text_area("page_text", value=page_text, height=680, label_visibility="collapsed")
    elif page.get("image_path"):
        st.warning("Image path is missing on disk and the source PDF could not be rendered.")
    else:
        st.info("No page image saved and no source PDF render was available for this extraction.")
