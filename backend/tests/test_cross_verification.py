from __future__ import annotations

from app.services.cross_verification import InvoiceRecordView, run_cross_verification


def test_pdf_vs_excel_cross_verification_detects_matches_mismatches_and_missing():
    pdf_invoices = [
        InvoiceRecordView(
            invoice_id="p1", document_id="d1", filename="inv1.pdf", file_type="pdf",
            invoice_number="INV-101", invoice_date="2026-11-01",
            supplier_name="MedCare Supplies Ltd", customer_name="Cottage Home Care",
            subtotal=1000.0, tax=100.0, total=1100.0, currency="USD",
        ),
        InvoiceRecordView(
            invoice_id="p2", document_id="d2", filename="inv2.pdf", file_type="pdf",
            invoice_number="INV-102", invoice_date="2026-11-02",
            supplier_name="CloudHost Inc", customer_name="Cottage Home Care",
            subtotal=500.0, tax=50.0, total=550.0, currency="USD",
        ),
        InvoiceRecordView(
            invoice_id="p3", document_id="d3", filename="inv3.pdf", file_type="pdf",
            invoice_number="INV-ONLY-PDF", invoice_date="2026-11-03",
            supplier_name="Local Vendor", customer_name="Cottage Home Care",
            subtotal=200.0, tax=0.0, total=200.0, currency="USD",
        ),
    ]
    excel_invoices = [
        InvoiceRecordView(
            invoice_id="e1", document_id="d4", filename="ledger.xlsx", file_type="spreadsheet",
            invoice_number="INV-101", invoice_date="2026-11-01",
            supplier_name="MedCare Supplies Ltd", customer_name="Cottage Home Care",
            subtotal=1000.0, tax=100.0, total=1100.0, currency="USD",
        ),
        InvoiceRecordView(
            invoice_id="e2", document_id="d4", filename="ledger.xlsx", file_type="spreadsheet",
            invoice_number="INV-102", invoice_date="2026-11-02",
            supplier_name="CloudHost Inc", customer_name="Cottage Home Care",
            subtotal=500.0, tax=50.0, total=520.0, currency="USD",  # $30 mismatch!
        ),
        InvoiceRecordView(
            invoice_id="e3", document_id="d4", filename="ledger.xlsx", file_type="spreadsheet",
            invoice_number="INV-ONLY-XLS", invoice_date="2026-11-04",
            supplier_name="Other Vendor", customer_name="Cottage Home Care",
            subtotal=300.0, tax=30.0, total=330.0, currency="USD",
        ),
    ]

    summary = run_cross_verification(pdf_invoices, excel_invoices, mode="pdf_vs_excel")
    assert summary.matched_count == 1
    assert summary.mismatch_count == 1
    assert summary.missing_in_target_count == 1
    assert summary.missing_in_source_count == 1

    mismatch_item = [i for i in summary.items if i.status == "mismatch"][0]
    assert mismatch_item.invoice_number == "INV-102"
    assert mismatch_item.discrepancies[0].field == "total"
    assert mismatch_item.discrepancies[0].difference == 30.0


def test_pdf_vs_pdf_fuzzy_ocr_typo_matching():
    pdf_a = [
        InvoiceRecordView(
            invoice_id="a1", document_id="da", filename="digital.pdf", file_type="pdf",
            invoice_number="INV-2026-088", invoice_date="2026-10-20",
            supplier_name="Care Logistics Ltd", customer_name="Care Guide BD",
            subtotal=400.0, tax=40.0, total=440.0, currency="USD",
        )
    ]
    pdf_b = [
        InvoiceRecordView(
            invoice_id="b1", document_id="db", filename="scanned.pdf", file_type="pdf",
            invoice_number="INV-2026-O88", invoice_date="2026-10-20",  # OCR read 0 as O
            supplier_name="Care Logistics Ltd", customer_name="Care Guide BD",
            subtotal=400.0, tax=40.0, total=440.0, currency="USD",
        )
    ]
    summary = run_cross_verification(pdf_a, pdf_b, mode="pdf_vs_pdf")
    assert summary.mismatch_count == 1
    assert summary.items[0].match_method == "fuzzy_supplier_date_total"
    assert summary.items[0].discrepancies[0].field == "invoice_number"
