from __future__ import annotations

from pathlib import Path

import fitz


def render_pdf_to_images(
    pdf_bytes: bytes,
    out_dir: Path,
    dpi: int = 180,
    password: str | None = None,
) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    if doc.needs_pass:
        if not password or not doc.authenticate(password):
            raise ValueError("PDF password is required to render page images")
    image_paths = []
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    for page_index in range(doc.page_count):
        page = doc.load_page(page_index)
        pix = page.get_pixmap(matrix=mat, alpha=False)
        image_path = out_dir / f"page_{page_index + 1:04d}.png"
        pix.save(str(image_path))
        image_paths.append(str(image_path))
    return image_paths
