from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Dict, List, Optional, Sequence, Tuple

from app.config import get_settings
from app.services.extraction import ExtractedInvoiceData

VALID_CURRENCIES = {
    "USD", "EUR", "GBP", "BDT", "CAD", "AUD", "INR", "JPY", "CHF", "CNY", "SGD", "AED", "SAR",
}


@dataclass
class ValidationIssueItem:
    code: str
    severity: str  # error | warning | info
    field: Optional[str]
    message: str
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None


@dataclass
class ValidationResult:
    status: str  # valid | needs_review | invalid
    needs_review: bool
    issues: List[ValidationIssueItem] = field(default_factory=list)


@dataclass
class ExistingInvoiceFingerprint:
    invoice_id: str
    document_id: str
    invoice_number: Optional[str]
    supplier_name: Optional[str]
    invoice_date: Optional[str]
    total: Optional[float]


def normalize_key(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def validate_invoice(
    invoice: ExtractedInvoiceData,
    existing_invoices: Sequence[ExistingInvoiceFingerprint] = (),
    ocr_confidence: Optional[float] = None,
    tolerance: Optional[float] = None,
) -> ValidationResult:
    settings = get_settings()
    tol = tolerance if tolerance is not None else settings.amount_tolerance
    issues: List[ValidationIssueItem] = []

    # 1. Missing required fields
    required_errors = (
        ("invoice_number", "Invoice number is missing."),
        ("invoice_date", "Invoice date is missing."),
        ("supplier_name", "Supplier name is missing."),
        ("total", "Total amount is missing."),
    )
    for fname, msg in required_errors:
        if getattr(invoice, fname) is None:
            issues.append(
                ValidationIssueItem(
                    code="MISSING_REQUIRED_FIELD",
                    severity="error",
                    field=fname,
                    message=msg,
                )
            )

    recommended_warnings = (
        ("customer_name", "Customer name is missing."),
        ("currency", "Currency code could not be determined."),
        ("subtotal", "Subtotal is missing."),
    )
    for fname, msg in recommended_warnings:
        if getattr(invoice, fname) is None:
            issues.append(
                ValidationIssueItem(
                    code="MISSING_OPTIONAL_FIELD",
                    severity="warning",
                    field=fname,
                    message=msg,
                )
            )

    # 2. Date validity
    if invoice.invoice_date is not None:
        try:
            dt = datetime.strptime(invoice.invoice_date, "%Y-%m-%d").date()
            if dt.year < 1990 or dt > date.today().replace(year=date.today().year + 2):
                issues.append(
                    ValidationIssueItem(
                        code="IMPLAUSIBLE_DATE",
                        severity="warning",
                        field="invoice_date",
                        message=f"Invoice date '{invoice.invoice_date}' is outside expected business range.",
                        actual_value=invoice.invoice_date,
                    )
                )
        except ValueError:
            issues.append(
                ValidationIssueItem(
                    code="INVALID_DATE_FORMAT",
                    severity="error",
                    field="invoice_date",
                    message=f"Invoice date '{invoice.invoice_date}' could not be normalized to YYYY-MM-DD.",
                    expected_value="YYYY-MM-DD",
                    actual_value=invoice.invoice_date,
                )
            )

    # 3. Currency validity
    if invoice.currency is not None and invoice.currency.upper() not in VALID_CURRENCIES:
        issues.append(
            ValidationIssueItem(
                code="UNKNOWN_CURRENCY",
                severity="warning",
                field="currency",
                message=f"Unrecognized currency code '{invoice.currency}'.",
                actual_value=invoice.currency,
            )
        )

    # 4. Negative / invalid numeric values
    for fname in ("subtotal", "tax", "total"):
        val = getattr(invoice, fname)
        if val is not None and val < 0:
            issues.append(
                ValidationIssueItem(
                    code="NEGATIVE_AMOUNT",
                    severity="error",
                    field=fname,
                    message=f"Field '{fname}' has a negative value ({val:.2f}).",
                    expected_value=">= 0.00",
                    actual_value=f"{val:.2f}",
                )
            )

    if invoice.subtotal is not None and invoice.tax is not None and invoice.subtotal > 0:
        tax_rate = invoice.tax / invoice.subtotal
        if tax_rate > 0.50:
            issues.append(
                ValidationIssueItem(
                    code="EXCESSIVE_TAX_RATE",
                    severity="warning",
                    field="tax",
                    message=f"Implied tax rate ({tax_rate * 100:.1f}%) exceeds 50%.",
                    expected_value="<= 50%",
                    actual_value=f"{tax_rate * 100:.1f}%",
                )
            )

    # 5. Line item arithmetic validation
    line_amounts: List[float] = []
    for idx, item in enumerate(invoice.line_items, start=1):
        if item.quantity is not None and item.quantity <= 0:
            issues.append(
                ValidationIssueItem(
                    code="INVALID_LINE_QUANTITY",
                    severity="error",
                    field=f"line_items[{idx - 1}].quantity",
                    message=f"Line item #{idx} has non-positive quantity ({item.quantity}).",
                    expected_value="> 0",
                    actual_value=str(item.quantity),
                )
            )
        if item.unit_price is not None and item.unit_price < 0:
            issues.append(
                ValidationIssueItem(
                    code="NEGATIVE_LINE_PRICE",
                    severity="error",
                    field=f"line_items[{idx - 1}].unit_price",
                    message=f"Line item #{idx} has negative unit price ({item.unit_price}).",
                    expected_value=">= 0",
                    actual_value=str(item.unit_price),
                )
            )
        if item.quantity is not None and item.unit_price is not None and item.amount is not None:
            expected_amt = round(item.quantity * item.unit_price, 2)
            if abs(expected_amt - item.amount) > tol:
                issues.append(
                    ValidationIssueItem(
                        code="LINE_ITEM_MATH_MISMATCH",
                        severity="error",
                        field=f"line_items[{idx - 1}].amount",
                        message=(
                            f"Line item #{idx} ({item.description or 'unnamed'}): "
                            f"quantity ({item.quantity}) × unit_price ({item.unit_price:.2f}) "
                            f"= {expected_amt:.2f}, but printed amount is {item.amount:.2f}."
                        ),
                        expected_value=f"{expected_amt:.2f}",
                        actual_value=f"{item.amount:.2f}",
                    )
                )
        if item.amount is not None:
            line_amounts.append(item.amount)

    # 6. Line items sum vs subtotal
    if line_amounts and invoice.subtotal is not None:
        line_sum = round(sum(line_amounts), 2)
        if abs(line_sum - invoice.subtotal) > tol:
            issues.append(
                ValidationIssueItem(
                    code="LINE_ITEMS_SUBTOTAL_MISMATCH",
                    severity="error",
                    field="subtotal",
                    message=(
                        f"Sum of line items ({line_sum:.2f}) does not match "
                        f"subtotal ({invoice.subtotal:.2f})."
                    ),
                    expected_value=f"{line_sum:.2f}",
                    actual_value=f"{invoice.subtotal:.2f}",
                )
            )

    # 7. Subtotal + Tax vs Total
    if invoice.subtotal is not None and invoice.total is not None:
        tax_val = invoice.tax if invoice.tax is not None else 0.0
        expected_total = round(invoice.subtotal + tax_val, 2)
        if abs(expected_total - invoice.total) > tol:
            issues.append(
                ValidationIssueItem(
                    code="TOTAL_RECONCILIATION_MISMATCH",
                    severity="error",
                    field="total",
                    message=(
                        f"Subtotal ({invoice.subtotal:.2f}) + Tax ({tax_val:.2f}) = "
                        f"{expected_total:.2f}, which differs from Total ({invoice.total:.2f})."
                    ),
                    expected_value=f"{expected_total:.2f}",
                    actual_value=f"{invoice.total:.2f}",
                )
            )

    # 8. Duplicate invoice detection (exact + near-duplicate)
    norm_inv = normalize_key(invoice.invoice_number)
    norm_sup = normalize_key(invoice.supplier_name)
    for existing in existing_invoices:
        ex_inv = normalize_key(existing.invoice_number)
        ex_sup = normalize_key(existing.supplier_name)
        if norm_inv and ex_inv and norm_inv == ex_inv:
            if not norm_sup or not ex_sup or norm_sup == ex_sup:
                issues.append(
                    ValidationIssueItem(
                        code="DUPLICATE_INVOICE",
                        severity="error",
                        field="invoice_number",
                        message=(
                            f"Duplicate invoice '{invoice.invoice_number}' already exists "
                            f"in document {existing.document_id}."
                        ),
                        expected_value="Unique invoice_number",
                        actual_value=invoice.invoice_number,
                    )
                )
                break
        elif (
            norm_sup
            and ex_sup
            and norm_sup == ex_sup
            and invoice.invoice_date
            and existing.invoice_date == invoice.invoice_date
            and invoice.total is not None
            and existing.total is not None
            and abs(invoice.total - existing.total) <= tol
        ):
            issues.append(
                ValidationIssueItem(
                    code="POTENTIAL_DUPLICATE_INVOICE",
                    severity="warning",
                    field="invoice_number",
                    message=(
                        f"Potential duplicate: same supplier, date ({invoice.invoice_date}), "
                        f"and total ({invoice.total:.2f}) as invoice in document {existing.document_id}."
                    ),
                )
            )
            break

    # 9. OCR confidence / extraction uncertainty review flags
    if ocr_confidence is not None and ocr_confidence < 0.72:
        issues.append(
            ValidationIssueItem(
                code="LOW_OCR_CONFIDENCE",
                severity="warning",
                field=None,
                message=f"Average OCR confidence ({ocr_confidence:.2f}) is below threshold (0.72); manual verification recommended.",
                expected_value=">= 0.72",
                actual_value=f"{ocr_confidence:.2f}",
            )
        )

    has_errors = any(i.severity == "error" for i in issues)
    has_warnings = any(i.severity == "warning" for i in issues)

    if has_errors:
        status = "invalid"
        needs_review = True
    elif has_warnings:
        status = "needs_review"
        needs_review = True
    else:
        status = "valid"
        needs_review = False

    return ValidationResult(status=status, needs_review=needs_review, issues=issues)
