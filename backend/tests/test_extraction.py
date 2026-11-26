from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from app.services.extraction import InvoiceExtractor, verify_groundedness
from app.services.ingestion import DocumentIngestor
from app.services.llm_providers import BaseLLMProvider
from tests.conftest import create_digital_invoice_pdf, create_multisheet_xlsx


class HallucinatingMockLLM(BaseLLMProvider):
    name = "mock_hallucinator"

    def extract_invoice_json(self, text: str) -> Dict[str, Any]:
        return {
            "invoice_number": "INV-FAKE-99999",
            "invoice_date": "2026-11-01",
            "supplier_name": "Real Vendor Ltd",
            "customer_name": "Care Guide BD",
            "subtotal": 100.0,
            "tax": 9999.99,  # hallucinated number not in text!
            "total": 100.0,
            "currency": "USD",
            "line_items": [],
            "field_confidences": {"invoice_number": 0.99, "tax": 0.99, "total": 0.99},
            "uncertain_fields": [],
        }


def test_structured_extraction_and_missing_fields_not_invented():
    sample_text = """
    Vendor: Nova Healthcare Services Ltd
    Invoice No: INV-2026-441
    Invoice Date: November 14, 2026
    Subtotal: $1,250.00
    Total Amount: $1,250.00
    """
    extractor = InvoiceExtractor()
    inv = extractor.extract_from_text(sample_text)

    assert inv.invoice_number == "INV-2026-441"
    assert inv.invoice_date == "2026-11-14"
    assert inv.supplier_name == "Nova Healthcare Services Ltd"
    assert inv.customer_name is None  # missing -> MUST stay None, never invented
    assert inv.tax is None  # missing -> MUST stay None
    assert inv.subtotal == 1250.0
    assert inv.total == 1250.0
    assert inv.currency == "USD"
    assert "customer_name" in inv.uncertain_fields
    assert "tax" in inv.uncertain_fields


def test_anti_hallucination_groundedness_guard():
    source_text = "Supplier: Real Vendor Ltd\nCustomer: Care Guide BD\nSubtotal: $100.00\nTotal: $100.00"
    extractor = InvoiceExtractor(llm_provider=HallucinatingMockLLM())
    inv = extractor.extract_from_text(source_text)

    # Guard must strip hallucinated invoice_number and tax not found in source text
    assert inv.invoice_number is None
    assert inv.tax is None
    assert inv.total == 100.0
    assert "invoice_number" in inv.uncertain_fields
    assert "tax" in inv.uncertain_fields


def test_multipage_pdf_segments_multiple_invoices(tmp_path: Path):
    pdf_path = create_digital_invoice_pdf(
        tmp_path / "three_invoices.pdf",
        [
            {
                "invoice_number": f"INV-SEG-{i}",
                "invoice_date": f"2026-11-0{i}",
                "supplier_name": f"Vendor {i} Ltd",
                "customer_name": "Cottage Home Care",
                "currency": "USD",
                "subtotal": 100.0 * i,
                "tax": 10.0 * i,
                "total": 110.0 * i,
                "line_items": [{"description": f"Service {i}", "quantity": i, "unit_price": 100.0, "amount": 100.0 * i}],
            }
            for i in (1, 2, 3)
        ],
    )
    ingested = DocumentIngestor().ingest(pdf_path)
    extracted = InvoiceExtractor().extract_document(ingested)
    assert len(extracted) == 3
    assert [e.invoice_number for e in extracted] == ["INV-SEG-1", "INV-SEG-2", "INV-SEG-3"]
    assert extracted[1].line_items[0].amount == 200.0


def test_spreadsheet_groups_multiline_items_per_invoice(tmp_path: Path):
    xlsx_path = create_multisheet_xlsx(
        tmp_path / "grouped.xlsx",
        {
            "Invoices": [
                ["invoice_number", "invoice_date", "supplier_name", "customer_name", "description", "quantity", "unit_price", "line_amount", "subtotal", "tax", "total", "currency"],
                ["INV-X-10", "2026-11-01", "MedSupply Co", "Care Guide BD", "Masks", 5, 20, 100, 250, 25, 275, "USD"],
                ["INV-X-10", "2026-11-01", "MedSupply Co", "Care Guide BD", "Sanitizer", 10, 15, 150, 250, 25, 275, "USD"],
            ]
        },
    )
    ingested = DocumentIngestor().ingest(xlsx_path)
    extracted = InvoiceExtractor().extract_document(ingested)
    assert len(extracted) == 1
    assert extracted[0].invoice_number == "INV-X-10"
    assert len(extracted[0].line_items) == 2
    assert extracted[0].total == 275.0
