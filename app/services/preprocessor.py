from __future__ import annotations

import io
import math
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

# The host may expose many cores even when the parser has a fractional CPU quota.
cv2.setNumThreads(1)


@dataclass
class GridGeometry:
    """Detected bordered table crop and exact row/column separator coordinates."""

    cropped_bgr: np.ndarray
    y_lines: list[int]
    x_lines: list[int]
    merged_rows: set[int]


class ChartLimitError(ValueError):
    """A safe, user-facing chart resource limit."""


def check_dimensions(width: int, height: int) -> None:
    if min(width, height) < 1 or max(width, height) > 6000 or width * height > 16_000_000:
        raise ChartLimitError("Images and scanned pages must be at most 6000 pixels per side and 16 megapixels.")


def decode_image_bytes(image_bytes: bytes) -> np.ndarray:
    """Decode raw image bytes into an OpenCV BGR array."""
    # Pillow reads the header without allocating the OpenCV pixel buffer.
    try:
        with Image.open(io.BytesIO(image_bytes), formats=("JPEG", "PNG")) as header:
            check_dimensions(*header.size)
    except Image.DecompressionBombError as exc:
        raise ChartLimitError("Image exceeds the 16 megapixel limit.") from exc
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Unable to decode image bytes.")
    return image


def resize_for_ocr(image: np.ndarray, max_dim: int = 2400) -> np.ndarray:
    """Downscale overly large camera photos while keeping table digits crisp."""
    h, w = image.shape[:2]
    largest = max(h, w)
    if largest <= max_dim:
        return image
    scale = max_dim / float(largest)
    return cv2.resize(image, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)


def estimate_skew_angle(gray: np.ndarray) -> float:
    """Estimate small tilt angle (in degrees) from dominant table horizontal lines."""
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    edges = cv2.Canny(blur, 50, 150, apertureSize=3)
    h, w = gray.shape
    lines = cv2.HoughLinesP(
        edges,
        rho=1,
        theta=np.pi / 180.0,
        threshold=max(80, w // 4),
        minLineLength=max(80, w // 4),
        maxLineGap=20,
    )
    if lines is None:
        return 0.0

    angles: list[float] = []
    for line in lines.reshape(-1, 4):
        x1, y1, x2, y2 = line
        dx = x2 - x1
        dy = y2 - y1
        if dx == 0:
            continue
        angle = math.degrees(math.atan2(dy, dx))
        # Only consider near-horizontal lines within +/- 10 degrees
        if abs(angle) <= 10.0:
            angles.append(angle)

    if not angles:
        return 0.0
    median_angle = float(np.median(angles))
    return median_angle if abs(median_angle) >= 0.15 else 0.0


def deskew_image(image_bgr: np.ndarray) -> np.ndarray:
    """Rotate image to correct camera/scanner skew."""
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    angle = estimate_skew_angle(gray)
    if angle == 0.0:
        return image_bgr

    h, w = image_bgr.shape[:2]
    center = (w / 2.0, h / 2.0)
    matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        image_bgr,
        matrix,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def _cluster_positions(indices: np.ndarray, min_gap: int = 8) -> list[int]:
    """Collapse thick line pixel indices into sorted center coordinates."""
    if len(indices) == 0:
        return []
    clusters: list[list[int]] = [[int(indices[0])]]
    for idx in indices[1:]:
        val = int(idx)
        if val - clusters[-1][-1] <= min_gap:
            clusters[-1].append(val)
        else:
            clusters.append([val])
    return [int(round(sum(c) / len(c))) for c in clusters]


def find_table_roi(image_bgr: np.ndarray) -> np.ndarray:
    """Crop image to the primary bordered rate table, excluding outer titles & footers."""
    h_img, w_img = image_bgr.shape[:2]
    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    thresh = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 21, 8
    )

    horiz_lines = cv2.morphologyEx(
        thresh, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, w_img // 4), 1))
    )
    vert_lines = cv2.morphologyEx(
        thresh, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, h_img // 4)))
    )
    table_mask = cv2.add(horiz_lines, vert_lines)

    contours, _ = cv2.findContours(table_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return image_bgr

    min_area = 0.15 * w_img * h_img
    best_rect: tuple[int, int, int, int] | None = None
    best_area = 0
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        area = w * h
        if area > min_area and area > best_area and w > w_img * 0.45:
            best_area = area
            best_rect = (x, y, w, h)

    if best_rect is None:
        return image_bgr

    x, y, w, h = best_rect
    pad = 8
    x0 = max(0, x - pad)
    y0 = max(0, y - pad)
    x1 = min(w_img, x + w + pad)
    y1 = min(h_img, y + h + pad)
    return image_bgr[y0:y1, x0:x1]


def detect_grid_geometry(table_bgr: np.ndarray) -> GridGeometry | None:
    """Detect exact row/column grid lines; returns None if lines are incomplete so OCR clustering handles it."""
    h_img, w_img = table_bgr.shape[:2]
    gray = cv2.cvtColor(table_bgr, cv2.COLOR_BGR2GRAY)
    thresh = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 21, 8
    )

    horiz_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, w_img // 3), 1))
    vert_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, h_img // 4)))

    horiz_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, horiz_kernel)
    vert_mask = cv2.morphologyEx(thresh, cv2.MORPH_OPEN, vert_kernel)

    row_coverage = (horiz_mask > 0).sum(axis=1)
    y_indices = np.where(row_coverage > w_img * 0.45)[0]
    y_lines = _cluster_positions(y_indices, min_gap=8)

    col_coverage = (vert_mask > 0).sum(axis=0)
    x_indices = np.where(col_coverage > h_img * 0.35)[0]
    x_lines = _cluster_positions(x_indices, min_gap=10)

    if len(y_lines) < 4 or len(x_lines) < 4:
        return None

    # Reject uneven/spurious splits (e.g. digit stacks or partial margin lines)
    col_widths = [x_lines[i + 1] - x_lines[i] for i in range(len(x_lines) - 1)]
    median_w = float(np.median(col_widths))
    if any(w < max(25, median_w * 0.45) for w in col_widths):
        return None

    # Identify merged banner rows (no interior vertical separator pixels in row band)
    merged_rows: set[int] = set()
    interior_xs = x_lines[1:-1]
    for r in range(len(y_lines) - 1):
        y0, y1 = y_lines[r], y_lines[r + 1]
        band_h = y1 - y0
        if band_h < 10:
            continue
        inner_y0 = y0 + max(3, band_h // 5)
        inner_y1 = y1 - max(3, band_h // 5)
        if inner_y1 <= inner_y0:
            continue

        # Check raw threshold image (not just long vertical kernel) inside row band
        band = thresh[inner_y0:inner_y1, :]
        has_dividers = 0
        for x_col in interior_xs:
            x_slice = band[:, max(0, x_col - 4) : min(w_img, x_col + 5)]
            col_fill = float((x_slice > 0).any(axis=1).sum()) / float(inner_y1 - inner_y0)
            if col_fill >= 0.55:
                has_dividers += 1
        if len(interior_xs) > 0 and has_dividers <= max(0, len(interior_xs) // 4):
            merged_rows.add(r)

    return GridGeometry(
        cropped_bgr=table_bgr,
        y_lines=y_lines,
        x_lines=x_lines,
        merged_rows=merged_rows,
    )


def prepare_cell_crop(image_bgr: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
    """Extract and upscale a single table cell with white padding for fallback OCR."""
    h, w = image_bgr.shape[:2]
    pad_in = 2
    cx0 = max(0, x0 + pad_in)
    cy0 = max(0, y0 + pad_in)
    cx1 = min(w, x1 - pad_in)
    cy1 = min(h, y1 - pad_in)
    if cx1 <= cx0 or cy1 <= cy0:
        cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)

    crop = image_bgr[cy0:cy1, cx0:cx1]
    # Upscale small cells so text detector & recognizer have clear resolution
    scale = 2.5 if crop.shape[0] < 45 else 1.5
    upscaled = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return cv2.copyMakeBorder(
        upscaled, 16, 16, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255)
    )


def preprocess_page_image(image_bytes: bytes) -> tuple[np.ndarray, GridGeometry | None]:
    """Run full preprocessing pipeline on a raw uploaded chart image."""
    raw = decode_image_bytes(image_bytes)
    resized = resize_for_ocr(raw)
    deskewed = deskew_image(resized)
    table_roi = find_table_roi(deskewed)
    geometry = detect_grid_geometry(table_roi)
    return table_roi, geometry
