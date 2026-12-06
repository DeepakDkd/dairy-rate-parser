from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np

from app.models.schemas import FatRange, MilkType, MilkTypeInput, RateMethodInput
from app.services.ocr_extractor import OcrBox, OcrExtractor
from app.services.pdf_extractor import ExtractedRawPage
from app.services.preprocessor import GridGeometry, prepare_cell_crop


@dataclass
class CellRecord:
    """Single parsed numeric cell with provenance and OCR confidence."""

    page: int
    fat: float
    x: float
    value: float
    confidence: float


@dataclass
class ReconstructedSection:
    """Intermediate section container prior to validation."""

    milk_type: MilkType
    banner_text: str | None
    x_values: list[float]
    cells: list[CellRecord] = field(default_factory=list)


def format_fat_key(fat: float) -> str:
    """Canonical 1-decimal string key for Fat % (e.g. '3.2', '5.0', '10.0')."""
    return f"{round(fat, 1):.1f}"


def format_x_key(val: float) -> str:
    """Canonical string key for LR/SNF (e.g. '25', '25.5', '8.2')."""
    rounded = round(val, 2)
    if abs(rounded - round(rounded)) < 1e-6:
        return str(int(round(rounded)))
    return f"{rounded:.1f}"


def parse_numeric_text(raw: str) -> float | None:
    """Normalize common OCR digit/decimal noise and parse as float."""
    if not raw:
        return None
    cleaned = raw.strip()
    # Strip currency symbols and percent signs
    cleaned = re.sub(r"[₹$%RsRS\s]", "", cleaned)
    if not cleaned:
        return None
    # Common OCR substitutions in numeric cells
    cleaned = (
        cleaned.replace(",", ".")
        .replace(":", ".")
        .replace(";", ".")
        .replace("O", "0")
        .replace("o", "0")
        .replace("l", "1")
        .replace("I", "1")
        .replace("|", "1")
    )
    # Keep only valid float pattern
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _is_banner_text(text: str) -> MilkType | None:
    """Detect COW or BUFFALO keywords in English or Hindi Devanagari."""
    low = text.lower()
    if "गाय" in text or "cow" in low:
        return "COW"
    if "भैंस" in text or "भैस" in text or "buffalo" in low or "buf" in low:
        return "BUFFALO"
    return None


def _find_interval(coord: float, edges: list[int]) -> int | None:
    """Find index i such that edges[i] <= coord < edges[i+1], with small edge tolerance."""
    if not edges or len(edges) < 2:
        return None
    if coord < edges[0] - 8 or coord > edges[-1] + 8:
        return None
    for i in range(len(edges) - 1):
        if edges[i] - 4 <= coord <= edges[i + 1] + 4:
            return i
    return None


def map_ocr_to_raw_page(
    page_number: int,
    table_bgr: np.ndarray,
    geometry: GridGeometry | None,
    ocr: OcrExtractor,
) -> ExtractedRawPage:
    """Map OCR detections onto detected OpenCV grid geometry with targeted cell fallback."""
    boxes = ocr.extract_boxes(table_bgr)

    if geometry is None:
        return _cluster_borderless_boxes(page_number, boxes)

    n_rows = len(geometry.y_lines) - 1
    n_cols = len(geometry.x_lines) - 1

    grid_texts: list[list[list[OcrBox]]] = [[[] for _ in range(n_cols)] for _ in range(n_rows)]
    merged_texts: dict[int, list[OcrBox]] = {r: [] for r in geometry.merged_rows}

    for box in boxes:
        r = _find_interval(box.cy, geometry.y_lines)
        if r is None or r < 0 or r >= n_rows:
            continue
        if r in geometry.merged_rows:
            merged_texts[r].append(box)
            continue
        c = _find_interval(box.cx, geometry.x_lines)
        if c is None or c < 0 or c >= n_cols:
            continue
        grid_texts[r][c].append(box)

    rows: list[list[str]] = []
    confs: list[list[float]] = []

    for r in range(n_rows):
        if r in geometry.merged_rows:
            line_boxes = sorted(merged_texts[r], key=lambda b: b.x0)
            banner = " ".join(b.text for b in line_boxes).strip()
            avg_conf = (
                sum(b.confidence for b in line_boxes) / len(line_boxes)
                if line_boxes
                else 1.0
            )
            rows.append([banner])
            confs.append([avg_conf])
            continue

        row_str: list[str] = []
        row_conf: list[float] = []
        for c in range(n_cols):
            cell_boxes = sorted(grid_texts[r][c], key=lambda b: b.x0)
            if cell_boxes:
                txt = "".join(b.text for b in cell_boxes).strip()
                conf = sum(b.confidence for b in cell_boxes) / len(cell_boxes)
            else:
                txt = ""
                conf = 0.0
            row_str.append(txt)
            row_conf.append(conf)

        # Fallback OCR for any missing cell in a row that already looks like a data/header row
        non_empty_count = sum(1 for val in row_str if val)
        if 0 < non_empty_count < n_cols and non_empty_count >= 2:
            for c in range(n_cols):
                if not row_str[c]:
                    cell_crop = prepare_cell_crop(
                        table_bgr,
                        geometry.x_lines[c],
                        geometry.y_lines[r],
                        geometry.x_lines[c + 1],
                        geometry.y_lines[r + 1],
                    )
                    fb_text, fb_conf = ocr.recognize_single_crop(cell_crop)
                    if fb_text:
                        row_str[c] = fb_text
                        row_conf[c] = fb_conf

        rows.append(row_str)
        confs.append(row_conf)

    return ExtractedRawPage(
        page_number=page_number,
        rows=rows,
        confidences=confs,
        merged_rows=geometry.merged_rows,
    )


def _cluster_borderless_boxes(page_number: int, boxes: list[OcrBox]) -> ExtractedRawPage:
    """Fallback row/column clustering when table borders cannot be detected."""
    if not boxes:
        return ExtractedRawPage(page_number=page_number, rows=[], confidences=[], merged_rows=set())

    heights = [b.y1 - b.y0 for b in boxes if b.y1 > b.y0]
    row_tol = (float(np.median(heights)) * 0.6) if heights else 12.0

    sorted_boxes = sorted(boxes, key=lambda b: b.cy)
    row_clusters: list[list[OcrBox]] = [[sorted_boxes[0]]]
    for box in sorted_boxes[1:]:
        mean_y = sum(b.cy for b in row_clusters[-1]) / len(row_clusters[-1])
        if abs(box.cy - mean_y) <= row_tol:
            row_clusters[-1].append(box)
        else:
            row_clusters.append([box])

    rows: list[list[str]] = []
    confs: list[list[float]] = []
    merged_rows: set[int] = set()

    for idx, cluster in enumerate(row_clusters):
        cluster.sort(key=lambda b: b.x0)
        if len(cluster) == 1 and _is_banner_text(cluster[0].text):
            merged_rows.add(idx)
        rows.append([b.text for b in cluster])
        confs.append([b.confidence for b in cluster])

    return ExtractedRawPage(
        page_number=page_number,
        rows=rows,
        confidences=confs,
        merged_rows=merged_rows,
    )


def _is_valid_axis_sequence(nums: list[float]) -> bool:
    """Check if sequence is strictly ascending, uniform-step, and within LR/SNF bounds."""
    if len(nums) < 3:
        return False
    diffs = [round(nums[i + 1] - nums[i], 2) for i in range(len(nums) - 1)]
    if any(d <= 0 for d in diffs):
        return False
    if max(diffs) - min(diffs) > 0.05:
        return False
    min_x, max_x = nums[0], nums[-1]
    is_lr = 15.0 <= min_x and max_x <= 45.0
    is_snf = 5.0 <= min_x and max_x <= 15.0
    return is_lr or is_snf


def _detect_header_x_values(row: list[str]) -> list[float] | None:
    """
    Detect header row containing x-axis values (e.g. ['फेट प्रतिशत', '25', '26', '27', '28', '29', '30']
    or ['', '25', '26', ...] or ['25', '26', ...] if col 0 label wasn't recognized).
    Returns list of x floats if valid ascending uniform axis header, else None.
    """
    if len(row) < 3:
        return None

    # Data rows always start with a Fat % number in [1.5, 15.0]
    first_num = parse_numeric_text(row[0])
    if first_num is not None and 1.5 <= first_num <= 15.0:
        return None

    # Case A: All cells in row are pure numeric axis values (e.g. col 0 Devanagari label dropped in borderless mode)
    if all(re.fullmatch(r"\d+(?:\.\d+)?", cell.strip()) for cell in row):
        full_seq = [float(cell.strip()) for cell in row]
        if _is_valid_axis_sequence(full_seq):
            return full_seq

    # Case B: Col 0 is label/empty, cols 1..N are axis values
    tail_nums: list[float] = []
    for cell in row[1:]:
        num = parse_numeric_text(cell)
        if num is None:
            return None
        tail_nums.append(num)

    if _is_valid_axis_sequence(tail_nums):
        return tail_nums
    return None


def _infer_page_min_fat(page: ExtractedRawPage) -> float:
    """Peek at first valid Fat value on a page to order out-of-order multi-image uploads."""
    for r_idx, row in enumerate(page.rows):
        if r_idx in page.merged_rows or not row:
            continue
        if _detect_header_x_values(row) is not None:
            continue
        fat = parse_numeric_text(row[0])
        if fat is not None and 1.5 <= fat <= 15.0:
            # Ensure row also has numeric rates
            if len(row) >= 3 and parse_numeric_text(row[1]) is not None:
                return fat
    return 999.0


def _infer_axis_x(x_values: list[float], requested_method: RateMethodInput) -> tuple[str, str]:
    """Return (method, axis_x) honoring explicit request or inferring from x_values."""
    if requested_method == "FAT_LR":
        return "FAT_LR", "LR"
    if requested_method == "FAT_SNF":
        return "FAT_SNF", "SNF"
    if x_values and x_values[0] >= 15.0:
        return "FAT_LR", "LR"
    return "FAT_SNF", "SNF"


def _heal_sequential_fat_labels(
    rows: list[tuple[int, float, list[tuple[int, float, float]]]]
) -> list[tuple[int, float, list[tuple[int, float, float]]]]:
    """
    Heal isolated Fat-axis OCR digit misreads (e.g. '9.9' misread as '9.6' between '9.8' and '10.0')
    when the row's prices sit monotonically between its immediate vertical neighbors.
    """
    if len(rows) < 3:
        return rows

    diffs = [
        round(rows[i + 1][1] - rows[i][1], 1)
        for i in range(len(rows) - 1)
        if 0.05 <= round(rows[i + 1][1] - rows[i][1], 1) <= 1.0
    ]
    if not diffs:
        return rows

    # Dominant step size (typically 0.1)
    step = max(set(diffs), key=diffs.count)
    healed = list(rows)

    for i in range(1, len(healed) - 1):
        prev_f = healed[i - 1][1]
        curr_f = healed[i][1]
        next_f = healed[i + 1][1]
        expected_f = round(prev_f + step, 1)

        if round(next_f - prev_f, 1) == round(2 * step, 1) and curr_f != expected_f:
            prev_avg = sum(p[1] for p in healed[i - 1][2]) / len(healed[i - 1][2])
            curr_avg = sum(p[1] for p in healed[i][2]) / len(healed[i][2])
            next_avg = sum(p[1] for p in healed[i + 1][2]) / len(healed[i + 1][2])
            if prev_avg - 0.05 <= curr_avg <= next_avg + 0.05:
                page_num, _, prices = healed[i]
                healed[i] = (page_num, expected_f, prices)

    return healed


def reconstruct_sections(
    pages: list[ExtractedRawPage],
    requested_milk_type: MilkTypeInput = "AUTO",
    requested_method: RateMethodInput = "FAT_LR",
) -> tuple[str, str, list[ReconstructedSection]]:
    """
    Stitch multi-page raw rows into clean, section-separated rate matrices.
    Handles combined Cow + Buffalo charts (like rate1.jpeg + rate2.jpeg) and out-of-order uploads.
    """
    ordered_pages = sorted(pages, key=_infer_page_min_fat)

    active_x_values: list[float] = []
    raw_sections: list[tuple[MilkType | None, str | None, list[tuple[int, float, list[tuple[int, float, float]]]]]] = []

    current_milk_type: MilkType | None = (
        None if requested_milk_type == "AUTO" else requested_milk_type
    )
    current_banner: str | None = None
    current_rows: list[tuple[int, float, list[tuple[int, float, float]]]] = []

    def flush_section() -> None:
        nonlocal current_rows, current_banner, current_milk_type
        if current_rows:
            raw_sections.append((current_milk_type, current_banner, current_rows))
            current_rows = []

    for page in ordered_pages:
        for r_idx, row in enumerate(page.rows):
            if not row or all(not c.strip() for c in row):
                continue

            # 1. Check merged banner row (mid-table Cow / Buffalo splitter), ignoring outer titles before header
            if r_idx in page.merged_rows or (len(row) == 1 and row[0].strip()):
                banner_str = " ".join(c for c in row if c.strip()).strip()
                detected_type = _is_banner_text(banner_str)

                if requested_milk_type == "AUTO" and (active_x_values or detected_type is not None):
                    if current_rows:
                        flush_section()
                    current_milk_type = detected_type
                    current_banner = banner_str or None
                continue

            # 2. Check header row (e.g. Fat % | 25 | 26 | 27 | 28 | 29 | 30)
            header_xs = _detect_header_x_values(row)
            if header_xs is not None:
                if not active_x_values:
                    active_x_values = header_xs
                continue

            # Ignore rows appearing before the table header
            if not active_x_values:
                continue

            # 3. Parse data row: [Fat, rate_1, rate_2, ...]
            fat_val = parse_numeric_text(row[0])
            if fat_val is None or not (1.5 <= fat_val <= 15.0):
                continue

            row_confs = page.confidences[r_idx] if r_idx < len(page.confidences) else [1.0] * len(row)
            cols_to_read = row[1:]
            parsed_prices: list[tuple[int, float, float]] = []

            for c_idx, cell_text in enumerate(cols_to_read):
                if c_idx >= len(active_x_values):
                    break
                price_val = parse_numeric_text(cell_text)
                if price_val is None or price_val <= 0:
                    continue
                conf = row_confs[c_idx + 1] if (c_idx + 1) < len(row_confs) else 0.8
                parsed_prices.append((c_idx, price_val, float(conf)))

            # Require at least half the columns to contain valid rates (filters out footer notes)
            if len(parsed_prices) < max(2, len(active_x_values) // 2):
                continue

            current_rows.append((page.page_number, round(fat_val, 1), parsed_prices))

    flush_section()

    def rows_to_cells(
        rows_list: list[tuple[int, float, list[tuple[int, float, float]]]]
    ) -> list[CellRecord]:
        healed = _heal_sequential_fat_labels(rows_list)
        cells: list[CellRecord] = []
        for page_num, fat_val, prices in healed:
            for c_idx, price_val, conf in prices:
                cells.append(
                    CellRecord(
                        page=page_num,
                        fat=fat_val,
                        x=active_x_values[c_idx],
                        value=round(price_val, 2),
                        confidence=conf,
                    )
                )
        return cells

    # Resolve any sections whose milk_type is still None (e.g. Devanagari banner not decoded by OCR)
    resolved_rows: list[tuple[MilkType, str | None, list[tuple[int, float, list[tuple[int, float, float]]]]]] = []
    if requested_milk_type in ("COW", "BUFFALO"):
        all_rows = [r for _, _, r_list in raw_sections for r in r_list]
        if all_rows:
            resolved_rows.append((requested_milk_type, raw_sections[0][1], all_rows))
    else:
        for idx, (m_type, banner, r_list) in enumerate(raw_sections):
            if m_type is None:
                fats_in_sec = [r[1] for r in r_list]
                max_fat = max(fats_in_sec)
                min_fat = min(fats_in_sec)
                if len(raw_sections) >= 2:
                    m_type = "COW" if idx == 0 and max_fat <= 5.5 else "BUFFALO"
                else:
                    m_type = "COW" if max_fat <= 5.5 and min_fat <= 4.5 else "BUFFALO"

            # Merge into existing section if same milk_type appeared consecutively across pages
            if resolved_rows and resolved_rows[-1][0] == m_type:
                resolved_rows[-1][2].extend(r_list)
                if not resolved_rows[-1][1] and banner:
                    resolved_rows[-1] = (m_type, banner, resolved_rows[-1][2])
            else:
                resolved_rows.append((m_type, banner, list(r_list)))

    resolved = [
        ReconstructedSection(
            milk_type=m_type,
            banner_text=banner,
            x_values=active_x_values,
            cells=rows_to_cells(r_list),
        )
        for m_type, banner, r_list in resolved_rows
    ]

    method, axis_x = _infer_axis_x(active_x_values, requested_method)
    return method, axis_x, resolved


def build_fat_range(fats: list[float]) -> FatRange:
    """Compute min, max, and dominant step from sorted Fat values."""
    if not fats:
        return FatRange(min=0.0, max=0.0, step=0.1)
    unique_fats = sorted(set(round(f, 1) for f in fats))
    if len(unique_fats) == 1:
        return FatRange(min=unique_fats[0], max=unique_fats[0], step=0.1)
    diffs = [round(unique_fats[i + 1] - unique_fats[i], 1) for i in range(len(unique_fats) - 1)]
    positive_diffs = [d for d in diffs if d > 0]
    step = min(positive_diffs) if positive_diffs else 0.1
    return FatRange(min=unique_fats[0], max=unique_fats[-1], step=step)
