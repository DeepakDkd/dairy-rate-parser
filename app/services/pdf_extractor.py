from __future__ import annotations

import io
import math
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass

import pdfplumber
import pypdfium2 as pdfium

from app.services.preprocessor import ChartLimitError, check_dimensions

MAX_PAGES = 8
RENDER_SCALE = 2.5


@dataclass
class ExtractedRawPage:
    """Normalized page representation before cross-page stitching."""

    page_number: int
    rows: list[list[str]]
    confidences: list[list[float]]
    merged_rows: set[int]


def is_pdf_bytes(data: bytes, filename_or_url: str = "") -> bool:
    """Check magic bytes or extension to detect PDF documents."""
    if data[:4] == b"%PDF":
        return True
    return filename_or_url.lower().split("?", 1)[0].endswith(".pdf")


def extract_pdf_tables(pdf_bytes: bytes, remaining: int) -> Iterator[ExtractedRawPage | bytes]:
    """Yield native tables or one lossless scan at a time in document order."""
    with pdfium.PdfDocument(pdf_bytes) as doc, pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        if not 1 <= len(doc) <= remaining:
            raise ChartLimitError("Upload at most 8 pages in total.")
        if len(pdf.pages) != len(doc):
            raise ValueError("Inconsistent PDF page count.")

        for idx, page in enumerate(pdf.pages):
            page_num = idx + 1
            tables = page.extract_tables() or []

            if tables:
                # Pick the largest table on the page
                main_table = max(tables, key=lambda t: len(t))
                cleaned_rows: list[list[str]] = []
                confs: list[list[float]] = []
                merged: set[int] = set()

                for r_idx, raw_row in enumerate(main_table):
                    row_cells = [(cell or "").strip() for cell in raw_row]
                    non_empty = [c for c in row_cells if c]
                    # A single non-empty cell spanning the row indicates a banner row
                    if len(non_empty) == 1 and len(row_cells) >= 3:
                        merged.add(r_idx)
                        cleaned_rows.append([non_empty[0]])
                        confs.append([1.0])
                    elif non_empty:
                        cleaned_rows.append(row_cells)
                        confs.append([1.0] * len(row_cells))

                if cleaned_rows:
                    yield ExtractedRawPage(page_num, cleaned_rows, confs, merged)
                    continue

            for image in page.images:
                check_dimensions(*image["srcsize"])
            with closing(doc[idx]) as pdf_page:
                width, height = pdf_page.get_size()
                check_dimensions(math.ceil(width * RENDER_SCALE), math.ceil(height * RENDER_SCALE))
                with closing(pdf_page.render(scale=RENDER_SCALE)) as bitmap, bitmap.to_pil() as image:
                    buf = io.BytesIO()
                    image.save(buf, format="PNG")
            yield buf.getvalue()
