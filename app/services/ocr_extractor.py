from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Any

import numpy as np


@dataclass
class OcrBox:
    """Normalized OCR detection box with center coordinates, text, and confidence."""

    text: str
    confidence: float
    cx: float
    cy: float
    x0: float
    y0: float
    x1: float
    y1: float


class OcrExtractor:
    """Load RapidOCR once when the first image needs recognition."""

    def __init__(self) -> None:
        self._rapid_engine: Any = None
        self._init_lock = Lock()

    def extract_boxes(self, image_bgr: np.ndarray) -> list[OcrBox]:
        """Run detection and recognition and return normalized boxes."""
        if self._rapid_engine is None:
            with self._init_lock:
                if self._rapid_engine is None:
                    from rapidocr import RapidOCR

                    # Avoid competing ONNX thread pools for detection, rotation and recognition.
                    self._rapid_engine = RapidOCR(params={
                        "EngineConfig.onnxruntime.intra_op_num_threads": 1,
                        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                    })
        return self._run_rapidocr(image_bgr)

    def recognize_single_crop(self, cell_bgr: np.ndarray) -> tuple[str, float]:
        """Run OCR on a single padded cell crop, returning (text, confidence)."""
        boxes = self.extract_boxes(cell_bgr)
        if not boxes:
            return "", 0.0
        # Sort left-to-right and join in case number split into fragments
        boxes.sort(key=lambda b: b.x0)
        text = "".join(b.text.strip() for b in boxes)
        avg_conf = sum(b.confidence for b in boxes) / len(boxes)
        return text, float(avg_conf)

    def _run_rapidocr(self, image_bgr: np.ndarray) -> list[OcrBox]:
        result = self._rapid_engine(image_bgr)
        boxes: list[OcrBox] = []

        # RapidOCR v3 returns an object with .boxes, .txts, .scores
        raw_boxes = getattr(result, "boxes", None)
        raw_txts = getattr(result, "txts", None)
        raw_scores = getattr(result, "scores", None)

        if raw_boxes is not None and raw_txts is not None and raw_scores is not None:
            for poly, txt, score in zip(raw_boxes, raw_txts, raw_scores):
                if not txt:
                    continue
                boxes.append(self._poly_to_ocr_box(poly, str(txt), float(score)))
            return boxes

        # Fallback for tuple/list format (RapidOCR v1 / v2 compatibility)
        items = result[0] if isinstance(result, tuple) else result
        if not items:
            return boxes
        for item in items:
            if len(item) >= 3:
                poly, txt, score = item[0], item[1], item[2]
                boxes.append(self._poly_to_ocr_box(poly, str(txt), float(score)))
        return boxes

    @staticmethod
    def _poly_to_ocr_box(poly: Any, text: str, confidence: float) -> OcrBox:
        pts = np.array(poly, dtype=float)
        x0 = float(np.min(pts[:, 0]))
        y0 = float(np.min(pts[:, 1]))
        x1 = float(np.max(pts[:, 0]))
        y1 = float(np.max(pts[:, 1]))
        return OcrBox(
            text=text.strip(),
            confidence=confidence,
            cx=(x0 + x1) / 2.0,
            cy=(y0 + y1) / 2.0,
            x0=x0,
            y0=y0,
            x1=x1,
            y1=y1,
        )


_shared_extractor = OcrExtractor()


def get_ocr_extractor() -> OcrExtractor:
    """Return the shared extractor without loading OCR models for digital PDFs."""
    return _shared_extractor
