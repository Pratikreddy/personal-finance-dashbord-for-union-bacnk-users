from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader, PdfWriter


def unlock_pdf_bytes_from_raw(raw: bytes, password: str) -> bytes:
    reader = PdfReader(BytesIO(raw))
    if reader.is_encrypted:
        if not reader.decrypt(password):
            raise ValueError("Invalid PDF password")
        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        out = BytesIO()
        writer.write(out)
        return out.getvalue()
    return raw


def unlock_pdf_bytes(pdf_path: str, password: str) -> bytes:
    with open(pdf_path, "rb") as f:
        raw = f.read()
    return unlock_pdf_bytes_from_raw(raw, password)
