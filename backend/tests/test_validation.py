from __future__ import annotations

from app.services.extraction import ExtractedInvoiceData, ExtractedLineItem
from app.services.validation import ExistingInvoiceFingerprint, validate_invoice


def test_valid_invoice_passes_cleanly():
    inv = ExtractedInvoiceData(
        invoice_number="INV-2026-900",
        invoice_date="2026-11-01",
        supplier_name="Care Supplies Ltd",
        customer_name="Cottage Home Care",
        subtotal=300.0,
        tax=30.0,
        total=330.0,
        currency="USD",
        line_items=[
            ExtractedLineItem(description="Item A", quantity=2, unit_price=100.0, amount=200.0),
            ExtractedLineItem(description="Item B", quantity=1, unit_price=100.0, amount=100.0),
        ],
    )
    res = validate_invoice(inv, ocr_confidence=0.96)
    assert res.status == "valid"
    assert res.needs_review is False
    assert res.issues == []


def test_math_inconsistencies_and_missing_fields_flagged():
    inv = ExtractedInvoiceData(
        invoice_number=None,
        invoice_date="not-a-date",
        supplier_name="Bad Math Corp",
        customer_name="Client Co",
        subtotal=250.0,
        tax=-5.0,
        total=999.0,
        currency="USD",
        line_items=[
            ExtractedLineItem(description="Widget", quantity=2, unit_price=100.0, amount=180.0),
        ],
    )
    res = validate_invoice(inv)
    codes = {i.code for i in res.issues}
    assert res.status == "invalid"
    assert res.needs_review is True
    assert "MISSING_REQUIRED_FIELD" in codes
    assert "INVALID_DATE_FORMAT" in codes
    assert "NEGATIVE_AMOUNT" in codes
    assert "LINE_ITEM_MATH_MISMATCH" in codes
    assert "LINE_ITEMS_SUBTOTAL_MISMATCH" in codes
    assert "TOTAL_RECONCILIATION_MISMATCH" in codes


def test_duplicate_and_near_duplicate_detection():
    existing = [
        ExistingInvoiceFingerprint(
            invoice_id="inv-1",
            document_id="doc-1",
            invoice_number="INV-DUP-01",
            supplier_name="Acme Health Ltd",
            invoice_date="2026-10-15",
            total=450.0,
        )
    ]

    exact_dup = ExtractedInvoiceData(
        invoice_number="inv-dup-01",
        invoice_date="2026-10-15",
        supplier_name="Acme Health Ltd",
        customer_name="Care Guide",
        subtotal=450.0,
        tax=0.0,
        total=450.0,
        currency="USD",
    )
    res1 = validate_invoice(exact_dup, existing_invoices=existing)
    assert any(i.code == "DUPLICATE_INVOICE" for i in res1.issues)
    assert res1.needs_review is True

    near_dup = ExtractedInvoiceData(
        invoice_number="INV-DIFFERENT",
        invoice_date="2026-10-15",
        supplier_name="Acme Health Ltd",
        customer_name="Care Guide",
        subtotal=450.0,
        tax=0.0,
        total=450.0,
        currency="USD",
    )
    res2 = validate_invoice(near_dup, existing_invoices=existing)
    assert any(i.code == "POTENTIAL_DUPLICATE_INVOICE" for i in res2.issues)
    assert res2.needs_review is True
