from __future__ import annotations

from getpass import getpass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader, PdfWriter


class PasswordRequiredError(ValueError):
    pass


class InvalidPasswordError(ValueError):
    pass


def prompt_password(prompt: str = "PDF password: ") -> str:
    return getpass(prompt)


def unlock_pdf_bytes(path: Path, password: str | None = None) -> bytes:
    raw = path.read_bytes()
    reader = PdfReader(BytesIO(raw))
    if not reader.is_encrypted:
        return raw
    if not password:
        raise PasswordRequiredError(f"Password required for {path.name}")
    if not reader.decrypt(password):
        raise InvalidPasswordError(f"Invalid PDF password for {path.name}")
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()

