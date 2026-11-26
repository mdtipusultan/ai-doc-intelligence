from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from app.config import get_settings


@dataclass
class InvoiceRecordView:
    invoice_id: str
    document_id: str
    filename: str
    file_type: str  # pdf | image | spreadsheet | csv
    invoice_number: Optional[str]
    invoice_date: Optional[str]
    supplier_name: Optional[str]
    customer_name: Optional[str]
    subtotal: Optional[float]
    tax: Optional[float]
    total: Optional[float]
    currency: Optional[str]
    line_item_count: int = 0


@dataclass
class FieldDiscrepancy:
    field: str
    source_value: Any
    target_value: Any
    difference: Optional[float] = None
    severity: str = "error"


@dataclass
class CrossVerificationItem:
    invoice_number: Optional[str]
    status: str  # matched | mismatch | missing_in_target | missing_in_source
    match_method: str  # exact_invoice_number | fuzzy_supplier_date_total | unmatched
    source_invoice_id: Optional[str] = None
    source_document_id: Optional[str] = None
    source_filename: Optional[str] = None
    target_invoice_id: Optional[str] = None
    target_document_id: Optional[str] = None
    target_filename: Optional[str] = None
    discrepancies: List[FieldDiscrepancy] = field(default_factory=list)


@dataclass
class CrossVerificationSummary:
    mode: str  # pdf_vs_pdf | pdf_vs_excel | custom
    total_source_invoices: int
    total_target_invoices: int
    matched_count: int
    mismatch_count: int
    missing_in_target_count: int
    missing_in_source_count: int
    match_rate: float
    items: List[CrossVerificationItem] = field(default_factory=list)


def _norm_inv(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"[^a-z0-9]+", "", val.lower())


def _token_jaccard(a: Optional[str], b: Optional[str]) -> float:
    if not a or not b:
        return 0.0
    ta = set(re.findall(r"[a-z0-9]+", a.lower()))
    tb = set(re.findall(r"[a-z0-9]+", b.lower()))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def run_cross_verification(
    source_invoices: Sequence[InvoiceRecordView],
    target_invoices: Sequence[InvoiceRecordView],
    mode: str = "pdf_vs_excel",
    tolerance: Optional[float] = None,
) -> CrossVerificationSummary:
    """
    Cross-verify extracted invoices between two document sets:
      - PDF ↔ PDF (e.g., original invoice PDF vs scanned receipt / archive PDF)
      - PDF ↔ Excel/CSV (e.g., invoice PDFs vs accounting ledger spreadsheet)
    Detects missing records, numeric discrepancies (subtotal/tax/total), currency mismatches,
    date mismatches, and supplier/customer name divergences.
    """
    settings = get_settings()
    tol = tolerance if tolerance is not None else settings.amount_tolerance

    # Index target invoices by normalized invoice_number
    target_by_inv: Dict[str, List[int]] = {}
    for idx, t in enumerate(target_invoices):
        k = _norm_inv(t.invoice_number)
        if k:
            target_by_inv.setdefault(k, []).append(idx)

    matched_target_indices = set()
    items: List[CrossVerificationItem] = []

    for src in source_invoices:
        src_key = _norm_inv(src.invoice_number)
        chosen_idx: Optional[int] = None
        match_method = "unmatched"

        # Pass 1: exact normalized invoice number match
        if src_key and src_key in target_by_inv:
            for cand_idx in target_by_inv[src_key]:
                if cand_idx not in matched_target_indices:
                    chosen_idx = cand_idx
                    match_method = "exact_invoice_number"
                    break

        # Pass 2: fuzzy fallback (supplier + date + total) to catch OCR invoice# typos
        if chosen_idx is None:
            for idx, tgt in enumerate(target_invoices):
                if idx in matched_target_indices:
                    continue
                if (
                    _token_jaccard(src.supplier_name, tgt.supplier_name) >= 0.6
                    and src.invoice_date
                    and tgt.invoice_date == src.invoice_date
                    and src.total is not None
                    and tgt.total is not None
                    and abs(src.total - tgt.total) <= tol
                ):
                    chosen_idx = idx
                    match_method = "fuzzy_supplier_date_total"
                    break

        if chosen_idx is None:
            items.append(
                CrossVerificationItem(
                    invoice_number=src.invoice_number,
                    status="missing_in_target",
                    match_method="unmatched",
                    source_invoice_id=src.invoice_id,
                    source_document_id=src.document_id,
                    source_filename=src.filename,
                )
            )
            continue

        matched_target_indices.add(chosen_idx)
        tgt = target_invoices[chosen_idx]
        discrepancies: List[FieldDiscrepancy] = []

        if match_method == "fuzzy_supplier_date_total" and _norm_inv(src.invoice_number) != _norm_inv(tgt.invoice_number):
            discrepancies.append(
                FieldDiscrepancy(
                    field="invoice_number",
                    source_value=src.invoice_number,
                    target_value=tgt.invoice_number,
                    severity="warning",
                )
            )

        # Numeric checks
        for num_field in ("subtotal", "tax", "total"):
            sv = getattr(src, num_field)
            tv = getattr(tgt, num_field)
            if sv is not None and tv is not None:
                diff = round(sv - tv, 2)
                if abs(diff) > tol:
                    discrepancies.append(
                        FieldDiscrepancy(
                            field=num_field,
                            source_value=sv,
                            target_value=tv,
                            difference=diff,
                            severity="error",
                        )
                    )
            elif (sv is None) != (tv is None) and num_field == "total":
                discrepancies.append(
                    FieldDiscrepancy(
                        field=num_field,
                        source_value=sv,
                        target_value=tv,
                        severity="error",
                    )
                )

        # Currency check
        if src.currency and tgt.currency and src.currency.upper() != tgt.currency.upper():
            discrepancies.append(
                FieldDiscrepancy(
                    field="currency",
                    source_value=src.currency,
                    target_value=tgt.currency,
                    severity="error",
                )
            )

        # Date check
        if src.invoice_date and tgt.invoice_date and src.invoice_date != tgt.invoice_date:
            discrepancies.append(
                FieldDiscrepancy(
                    field="invoice_date",
                    source_value=src.invoice_date,
                    target_value=tgt.invoice_date,
                    severity="warning",
                )
            )

        # Supplier / customer fuzzy name check
        if src.supplier_name and tgt.supplier_name and _token_jaccard(src.supplier_name, tgt.supplier_name) < 0.5:
            discrepancies.append(
                FieldDiscrepancy(
                    field="supplier_name",
                    source_value=src.supplier_name,
                    target_value=tgt.supplier_name,
                    severity="error",
                )
            )
        if src.customer_name and tgt.customer_name and _token_jaccard(src.customer_name, tgt.customer_name) < 0.5:
            discrepancies.append(
                FieldDiscrepancy(
                    field="customer_name",
                    source_value=src.customer_name,
                    target_value=tgt.customer_name,
                    severity="warning",
                )
            )

        status = "mismatch" if discrepancies else "matched"
        items.append(
            CrossVerificationItem(
                invoice_number=src.invoice_number or tgt.invoice_number,
                status=status,
                match_method=match_method,
                source_invoice_id=src.invoice_id,
                source_document_id=src.document_id,
                source_filename=src.filename,
                target_invoice_id=tgt.invoice_id,
                target_document_id=tgt.document_id,
                target_filename=tgt.filename,
                discrepancies=discrepancies,
            )
        )

    # Any unmatched target invoices
    for idx, tgt in enumerate(target_invoices):
        if idx not in matched_target_indices:
            items.append(
                CrossVerificationItem(
                    invoice_number=tgt.invoice_number,
                    status="missing_in_source",
                    match_method="unmatched",
                    target_invoice_id=tgt.invoice_id,
                    target_document_id=tgt.document_id,
                    target_filename=tgt.filename,
                )
            )

    matched_cnt = sum(1 for i in items if i.status == "matched")
    mismatch_cnt = sum(1 for i in items if i.status == "mismatch")
    miss_tgt_cnt = sum(1 for i in items if i.status == "missing_in_target")
    miss_src_cnt = sum(1 for i in items if i.status == "missing_in_source")
    denom = max(len(source_invoices), len(target_invoices), 1)
    match_rate = round(matched_cnt / denom, 4)

    return CrossVerificationSummary(
        mode=mode,
        total_source_invoices=len(source_invoices),
        total_target_invoices=len(target_invoices),
        matched_count=matched_cnt,
        mismatch_count=mismatch_cnt,
        missing_in_target_count=miss_tgt_cnt,
        missing_in_source_count=miss_src_cnt,
        match_rate=match_rate,
        items=items,
    )
