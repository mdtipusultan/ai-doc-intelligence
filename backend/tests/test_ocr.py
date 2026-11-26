from __future__ import annotations

from pathlib import Path

from PIL import Image

from app.services.ocr import OCREngine
from app.services.preprocessing import assess_image_quality, preprocess_for_ocr
from tests.conftest import create_invoice_image


def test_quality_assessment_and_degraded_ocr(tmp_path: Path):
    clean_path = create_invoice_image(
        tmp_path / "clean.png",
        [
            "Invoice Number: INV-OCR-2026",
            "Invoice Date: 2026-11-10",
            "Supplier: MedEquip Solutions Ltd",
            "Customer: Cottage Home Care",
            "Subtotal: $800.00",
            "Tax: $80.00",
            "Total Amount: $880.00",
        ],
        degraded=False,
    )
    degraded_path = create_invoice_image(
        tmp_path / "degraded.png",
        [
            "Invoice Number: INV-OCR-2026",
            "Invoice Date: 2026-11-10",
            "Supplier: MedEquip Solutions Ltd",
            "Customer: Cottage Home Care",
            "Subtotal: $800.00",
            "Tax: $80.00",
            "Total Amount: $880.00",
        ],
        degraded=True,
        rotate_deg=2.5,
    )

    clean_img = Image.open(clean_path)
    degraded_img = Image.open(degraded_path)

    clean_q = assess_image_quality(clean_img)
    deg_q = assess_image_quality(degraded_img)
    assert deg_q.is_low_quality is True
    assert deg_q.contrast_std <= clean_q.contrast_std

    processed, _ = preprocess_for_ocr(degraded_img)
    assert processed.mode == "RGB"

    ocr = OCREngine()
    res = ocr.extract_text(degraded_img, preprocess=True)
    assert "INV-OCR-2026" in res.text
    assert "880" in res.text
    assert res.confidence > 0.65
