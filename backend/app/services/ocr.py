from __future__ import annotations

import logging
import shutil
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

from app.config import get_settings
from app.services.preprocessing import QualityMetrics, preprocess_for_ocr

logger = logging.getLogger(__name__)


@dataclass
class OCRResult:
    text: str
    confidence: float
    engine: str
    quality: Optional[QualityMetrics] = None
    boxes: List[Dict[str, Any]] = field(default_factory=list)
    used_aggressive_preprocessing: bool = False


class OCREngine:
    """
    Thread-safe pluggable OCR service supporting:
      1. RapidOCR (ONNX PaddleOCR — fast, high accuracy, zero system binary deps)
      2. Tesseract (pytesseract — widely deployed fallback in Docker/Linux)
    Automatically runs a second aggressive preprocessing pass if confidence or text yield is low.
    """

    def __init__(self, preferred_engine: Optional[str] = None) -> None:
        settings = get_settings()
        self.preferred_engine = (preferred_engine or settings.ocr_engine).lower()
        self._rapidocr = None
        self._lock = threading.Lock()
        self._tesseract_available = shutil.which("tesseract") is not None

    def _get_rapidocr(self):
        if self._rapidocr is None:
            with self._lock:
                if self._rapidocr is None:
                    from rapidocr_onnxruntime import RapidOCR

                    self._rapidocr = RapidOCR()
        return self._rapidocr

    def available_engines(self) -> List[str]:
        engines: List[str] = []
        try:
            import rapidocr_onnxruntime  # noqa: F401

            engines.append("rapidocr")
        except ImportError:
            pass
        if self._tesseract_available:
            try:
                import pytesseract  # noqa: F401

                engines.append("tesseract")
            except ImportError:
                pass
        return engines

    def _select_engine(self) -> str:
        avail = self.available_engines()
        if not avail:
            raise RuntimeError(
                "No OCR engine available. Install rapidocr-onnxruntime or tesseract-ocr."
            )
        if self.preferred_engine in avail:
            return self.preferred_engine
        return avail[0]

    def extract_text(self, image: Image.Image, preprocess: bool = True) -> OCRResult:
        engine = self._select_engine()

        quality: Optional[QualityMetrics] = None
        work_img = image
        if preprocess:
            work_img, quality = preprocess_for_ocr(image, aggressive=False)

        result = self._run_engine(engine, work_img)
        result.quality = quality

        # If preprocessed confidence is modest, also check raw RGB image so preprocessing
        # can only improve readability and never erode crisp thin fonts.
        if preprocess and result.confidence < 0.85:
            raw_res = self._run_engine(engine, image.convert("RGB"))
            raw_res.quality = quality
            if raw_res.confidence > result.confidence + 0.03 and len(raw_res.text.strip()) >= len(result.text.strip()) * 0.8:
                result = raw_res

        # If image was degraded or OCR yield/confidence is still weak, retry with aggressive binarization
        if preprocess and (
            result.confidence < 0.72
            or len(result.text.strip()) < 25
            or (quality is not None and quality.is_low_quality and result.confidence < 0.85)
        ):
            agg_img, _ = preprocess_for_ocr(image, aggressive=True)
            retry = self._run_engine(engine, agg_img)
            retry.quality = quality
            retry.used_aggressive_preprocessing = True
            # Keep whichever pass yielded richer / higher-confidence text
            if (len(retry.text.strip()) > len(result.text.strip()) * 1.15) or (
                retry.confidence > result.confidence + 0.05
                and len(retry.text.strip()) >= len(result.text.strip()) * 0.8
            ):
                return retry

        return result

    def _run_engine(self, engine: str, image: Image.Image) -> OCRResult:
        if engine == "rapidocr":
            return self._run_rapidocr(image)
        if engine == "tesseract":
            return self._run_tesseract(image)
        raise RuntimeError(f"Unsupported OCR engine: {engine}")

    def _run_rapidocr(self, image: Image.Image) -> OCRResult:
        ocr = self._get_rapidocr()
        arr = np.asarray(image.convert("RGB"))
        raw_res, _ = ocr(arr)
        if not raw_res:
            return OCRResult(text="", confidence=0.0, engine="rapidocr")

        # Sort lines top-to-bottom, left-to-right for natural reading order
        parsed = []
        for item in raw_res:
            box, text, score = item[0], str(item[1]), float(item[2])
            y_center = sum(pt[1] for pt in box) / 4.0
            x_left = min(pt[0] for pt in box)
            parsed.append((y_center, x_left, text, score, box))

        # Group items on similar Y-coordinates (same visual row)
        parsed.sort(key=lambda r: (round(r[0] / 14.0), r[1]))

        lines: List[str] = []
        current_y: Optional[float] = None
        current_row: List[str] = []
        scores: List[float] = []
        boxes: List[Dict[str, Any]] = []

        for y_c, x_l, text, score, box in parsed:
            scores.append(score)
            boxes.append({"text": text, "confidence": round(score, 4), "box": box})
            if current_y is None or abs(y_c - current_y) <= 14.0:
                current_row.append(text)
                if current_y is None:
                    current_y = y_c
            else:
                lines.append("  ".join(current_row))
                current_row = [text]
                current_y = y_c
        if current_row:
            lines.append("  ".join(current_row))

        avg_conf = sum(scores) / len(scores) if scores else 0.0
        return OCRResult(
            text="\n".join(lines),
            confidence=round(avg_conf, 4),
            engine="rapidocr",
            boxes=boxes,
        )

    def _run_tesseract(self, image: Image.Image) -> OCRResult:
        import pytesseract

        data = pytesseract.image_to_data(image, output_type=pytesseract.Output.DICT)
        text = pytesseract.image_to_string(image)
        confs = [
            float(c) / 100.0
            for c in data.get("conf", [])
            if str(c).strip() not in ("", "-1") and float(c) >= 0
        ]
        avg_conf = sum(confs) / len(confs) if confs else 0.0
        return OCRResult(
            text=text.strip(),
            confidence=round(avg_conf, 4),
            engine="tesseract",
        )


_default_ocr: Optional[OCREngine] = None


def get_ocr_engine() -> OCREngine:
    global _default_ocr
    if _default_ocr is None:
        _default_ocr = OCREngine()
    return _default_ocr
