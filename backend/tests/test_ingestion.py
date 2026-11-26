from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from PIL import Image

from app.services.ingestion import DocumentCorruptionError, DocumentIngestor
from tests.conftest import (
    create_digital_invoice_pdf,
    create_invoice_image,
    create_legacy_xls,
    create_multisheet_xlsx,
    create_scanned_pdf_from_image,
)


def test_digital_multipage_pdf_ingestion(tmp_path: Path):
    pdf_path = create_digital_invoice_pdf(
        tmp_path / "batch.pdf",
        [
            {
                "invoice_number": "INV-2026-1001",
                "invoice_date": "2026-10-01",
                "supplier_name": "Care Medical Supplies Ltd",
                "customer_name": "Cottage Home Care",
                "currency": "USD",
                "subtotal": 200.0,
                "tax": 20.0,
                "total": 220.0,
                "line_items": [{"description": "Gloves Box", "quantity": 10, "unit_price": 20.0, "amount": 200.0}],
            },
            {
                "invoice_number": "INV-2026-1002",
                "invoice_date": "2026-10-02",
                "supplier_name": "Apex Logistics Inc",
                "customer_name": "Cottage Home Care",
                "currency": "USD",
                "subtotal": 500.0,
                "tax": 50.0,
                "total": 550.0,
                "line_items": [{"description": "Express Freight", "quantity": 2, "unit_price": 250.0, "amount": 500.0}],
            },
        ],
    )
    ingested = DocumentIngestor().ingest(pdf_path)
    assert ingested.file_type == "pdf"
    assert ingested.page_count == 2
    assert ingested.pages[0].extraction_method == "digital_pdf"
    assert "INV-2026-1001" in ingested.pages[0].text
    assert "INV-2026-1002" in ingested.pages[1].text


def test_large_streaming_pdf_120_pages(tmp_path: Path):
    """Verify streaming batching and progress callback work smoothly on large PDFs."""
    pdf_path = tmp_path / "large_120p.pdf"
    doc = fitz.open()
    for i in range(1, 121):
        page = doc.new_page()
        page.insert_text(
            (50, 72),
            f"Invoice Number: INV-BULK-{i:04d}\n"
            f"Invoice Date: 2026-11-01\n"
            f"Supplier: Bulk Vendor Corp\n"
            f"Customer: Care Guide BD\n"
            f"Subtotal: $100.00\nTax: $10.00\nTotal Amount: $110.00",
        )
    doc.save(str(pdf_path))
    doc.close()

    progress_updates = []
    ingested = DocumentIngestor().ingest(
        pdf_path, progress_cb=lambda done, total, msg: progress_updates.append((done, total, msg))
    )
    assert ingested.page_count == 120
    assert len(progress_updates) >= 4  # streamed in multiple batches
    assert progress_updates[-1][0] == 120


def test_scanned_pdf_triggers_ocr_fallback(tmp_path: Path):
    img_path = create_invoice_image(
        tmp_path / "scan.png",
        [
            "INVOICE",
            "Invoice Number: INV-SCAN-778",
            "Invoice Date: 2026-10-15",
            "Supplier: Metro Diagnostics LLC",
            "Bill To: Care Guide BD",
            "Subtotal: $400.00",
            "Tax: $40.00",
            "Total Amount: $440.00",
        ],
    )
    scanned_pdf = create_scanned_pdf_from_image(tmp_path / "scanned.pdf", img_path)
    ingested = DocumentIngestor().ingest(scanned_pdf)
    assert ingested.page_count == 1
    assert ingested.pages[0].extraction_method.startswith("ocr_pdf")
    assert "INV-SCAN-778" in ingested.pages[0].text
    assert ingested.avg_ocr_confidence is not None and ingested.avg_ocr_confidence > 0.7


def test_multipage_tiff_and_jpg_ingestion(tmp_path: Path):
    f1 = create_invoice_image(tmp_path / "p1.png", ["Invoice Number: INV-TIF-01", "Total Amount: $125.00"])
    f2 = create_invoice_image(tmp_path / "p2.png", ["Invoice Number: INV-TIF-02", "Total Amount: $250.00"])

    tiff_path = tmp_path / "multi.tiff"
    im1 = Image.open(f1)
    im2 = Image.open(f2)
    im1.save(tiff_path, save_all=True, append_images=[im2])

    jpg_path = tmp_path / "single.jpg"
    im1.convert("RGB").save(jpg_path, format="JPEG", quality=85)

    ingestor = DocumentIngestor()
    tif_doc = ingestor.ingest(tiff_path)
    assert tif_doc.page_count == 2
    assert "INV-TIF-01" in tif_doc.pages[0].text
    assert "INV-TIF-02" in tif_doc.pages[1].text

    jpg_doc = ingestor.ingest(jpg_path)
    assert jpg_doc.page_count == 1
    assert "INV-TIF-01" in jpg_doc.pages[0].text


def test_excel_multisheet_xls_and_csv_ingestion(tmp_path: Path):
    xlsx_path = create_multisheet_xlsx(
        tmp_path / "ledger.xlsx",
        {
            "Q3_Invoices": [
                ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"],
                ["INV-501", "2026-09-10", "Alpha Care Ltd", "Cottage Home Care", 1000, 100, 1100, "USD"],
            ],
            "Q4_Invoices": [
                ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"],
                ["INV-502", "2026-10-12", "Beta Health Inc", "Cottage Home Care", 500, 50, 550, "USD"],
            ],
        },
    )
    xls_path = create_legacy_xls(
        tmp_path / "legacy.xls",
        [
            ["invoice_number", "supplier_name", "total", "currency"],
            ["INV-OLD-1", "Legacy Vendor", 300.0, "USD"],
        ],
    )
    csv_path = tmp_path / "semicolon.csv"
    csv_path.write_text(
        "invoice_number;invoice_date;supplier_name;total;currency\n"
        "INV-CSV-9;2026-11-05;Dhaka Supply Co;750.50;BDT\n",
        encoding="utf-8",
    )

    ingestor = DocumentIngestor()
    x_doc = ingestor.ingest(xlsx_path)
    assert x_doc.page_count == 2
    assert x_doc.metadata["sheet_names"] == ["Q3_Invoices", "Q4_Invoices"]
    assert len(x_doc.pages[0].rows) == 1

    xls_doc = ingestor.ingest(xls_path)
    assert xls_doc.page_count == 1
    assert xls_doc.pages[0].rows[0]["invoice_number"] == "INV-OLD-1"

    csv_doc = ingestor.ingest(csv_path)
    assert csv_doc.file_type == "csv"
    assert csv_doc.metadata["delimiter"] == ";"
    assert csv_doc.pages[0].rows[0]["invoice_number"] == "INV-CSV-9"


@pytest.mark.parametrize(
    "filename,payload",
    [
        ("corrupt.pdf", b"%PDF-1.4\nnot actually a valid pdf stream!!!"),
        ("corrupt.png", b"\x89PNG\r\n\x1a\ncorrupted_image_bytes"),
        ("corrupt.xlsx", b"PK\x03\x04broken_zip_archive"),
        ("corrupt.xls", b"\xd0\xcf\x11\xe0invalid_ole2_bytes"),
        ("binary.csv", b"\x00\x01\x02binary_garbage"),
        ("empty.pdf", b""),
    ],
)
def test_corrupted_files_raise_clean_error(tmp_path: Path, filename: str, payload: bytes):
    bad_file = tmp_path / filename
    bad_file.write_bytes(payload)
    with pytest.raises(DocumentCorruptionError):
        DocumentIngestor().ingest(bad_file)
