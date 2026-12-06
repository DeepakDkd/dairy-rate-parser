from __future__ import annotations

import gc
import io
from dataclasses import dataclass

import pdfplumber
import pypdfium2 as pdfium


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


def extract_pdf_tables(pdf_bytes: bytes) -> tuple[list[ExtractedRawPage], list[bytes]]:
    """
    Extract tables directly via pdfplumber for digital PDFs.
    If a page contains no native text tables (scanned PDF), render it to PNG bytes
    page-by-page using pypdfium2 with explicit garbage collection.
    """
    digital_pages: list[ExtractedRawPage] = []
    scanned_page_images: list[bytes] = []

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        total_pages = len(pdf.pages)
        pdfium_doc = None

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
                    digital_pages.append(
                        ExtractedRawPage(
                            page_number=page_num,
                            rows=cleaned_rows,
                            confidences=confs,
                            merged_rows=merged,
                        )
                    )
                    continue

            # Scanned PDF fallback: render single page to PNG bytes
            if pdfium_doc is None:
                pdfium_doc = pdfium.PdfDocument(pdf_bytes)
            if idx < len(pdfium_doc):
                pdf_page = pdfium_doc[idx]
                bitmap = pdf_page.render(scale=2.5)
                pil_img = bitmap.to_pil()
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                scanned_page_images.append(buf.getvalue())
                pil_img.close()
                bitmap.close()
                pdf_page.close()
            gc.collect()

        if pdfium_doc is not None:
            pdfium_doc.close()
            del pdfium_doc
            gc.collect()

    _ = total_pages
    return digital_pages, scanned_page_images
