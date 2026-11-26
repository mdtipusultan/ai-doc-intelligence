from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.db.models import (
    Document,
    DocumentPage,
    ExtractedInvoice,
    InvoiceLineItem,
    ManualCorrection,
    ProcessingEvent,
    ValidationIssue,
)
from app.schemas.documents import InvoiceCorrectionRequest
from app.services.extraction import ExtractedInvoiceData, ExtractedLineItem, InvoiceExtractor
from app.services.ingestion import DocumentCorruptionError, DocumentIngestor
from app.services.llm_providers import EmbeddingProvider
from app.services.validation import ExistingInvoiceFingerprint, validate_invoice

logger = logging.getLogger(__name__)


def _log_event(
    db: Session,
    document_id: str,
    stage: str,
    status: str,
    message: str,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    db.add(
        ProcessingEvent(
            document_id=document_id,
            stage=stage,
            status=status,
            message=message,
            details_json=details or {},
        )
    )
    db.commit()


def _invoice_embedding_text(inv: ExtractedInvoiceData, filename: str) -> str:
    items_txt = " ".join(i.description or "" for i in inv.line_items)
    return " ".join(
        filter(
            None,
            [
                filename,
                f"invoice {inv.invoice_number}" if inv.invoice_number else None,
                f"date {inv.invoice_date}" if inv.invoice_date else None,
                f"supplier {inv.supplier_name}" if inv.supplier_name else None,
                f"customer {inv.customer_name}" if inv.customer_name else None,
                f"currency {inv.currency}" if inv.currency else None,
                f"total {inv.total}" if inv.total is not None else None,
                items_txt,
            ],
        )
    )


def _fetch_existing_fingerprints(
    db: Session,
    file_type: Optional[str] = None,
    exclude_document_id: Optional[str] = None,
    exclude_invoice_id: Optional[str] = None,
) -> List[ExistingInvoiceFingerprint]:
    q = db.query(ExtractedInvoice).join(Document, ExtractedInvoice.document_id == Document.id)
    # Scope duplicate detection within the same document class so an accounting ledger
    # spreadsheet row doesn't falsely flag its corresponding PDF invoice as a duplicate.
    if file_type in ("pdf", "image"):
        q = q.filter(Document.file_type.in_(["pdf", "image"]))
    elif file_type in ("spreadsheet", "csv"):
        q = q.filter(Document.file_type.in_(["spreadsheet", "csv"]))
    if exclude_document_id:
        q = q.filter(ExtractedInvoice.document_id != exclude_document_id)
    if exclude_invoice_id:
        q = q.filter(ExtractedInvoice.id != exclude_invoice_id)
    rows = q.all()
    return [
        ExistingInvoiceFingerprint(
            invoice_id=r.id,
            document_id=r.document_id,
            invoice_number=r.invoice_number,
            supplier_name=r.supplier_name,
            invoice_date=r.invoice_date,
            total=r.total,
        )
        for r in rows
    ]


def process_document_pipeline(
    db: Session,
    document_id: str,
    llm_provider_override: Optional[str] = None,
) -> Document:
    """
    Full document intelligence pipeline:
      1. Ingestion (PDF / OCR / Image preprocessing / Excel / CSV) with live progress
      2. AI Structured Extraction (multi-invoice aware, zero-hallucination guard)
      3. Validation (missing fields, numeric & math checks, duplicate detection)
      4. Embedding generation for semantic search
      5. Persistent audit history & status transition
    """
    start_ts = time.perf_counter()
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise ValueError(f"Document {document_id} not found.")

    # Clear previous derived data on reprocessing
    db.query(DocumentPage).filter(DocumentPage.document_id == doc.id).delete()
    db.query(ExtractedInvoice).filter(ExtractedInvoice.document_id == doc.id).delete()
    doc.status = "processing"
    doc.progress_pct = 5
    doc.current_stage = "ingestion"
    doc.error_message = None
    db.commit()

    _log_event(db, doc.id, "ingestion", "started", f"Started processing '{doc.original_filename}'.")

    ingestor = DocumentIngestor()
    embedder = EmbeddingProvider()
    extractor = InvoiceExtractor()
    if llm_provider_override:
        from app.services.llm_providers import get_llm_provider

        extractor = InvoiceExtractor(llm_provider=get_llm_provider(llm_provider_override))

    try:
        # Stage 1: Ingestion & OCR
        def _on_progress(done: int, total: int, msg: str) -> None:
            pct = 10 + int(45 * (done / max(total, 1)))
            doc.progress_pct = min(55, pct)
            doc.current_stage = msg[:120]
            db.commit()

        ingested = ingestor.ingest(Path(doc.storage_path), progress_cb=_on_progress)

        doc.page_count = ingested.page_count
        doc.avg_ocr_confidence = ingested.avg_ocr_confidence
        doc.extracted_text = ingested.full_text
        doc.metadata_json = ingested.metadata
        doc.warnings_json = list(ingested.warnings)

        for p in ingested.pages:
            db.add(
                DocumentPage(
                    document_id=doc.id,
                    page_number=p.page_number,
                    extraction_method=p.extraction_method,
                    sheet_name=p.sheet_name,
                    ocr_confidence=p.ocr_confidence,
                    text_content=p.text,
                    warnings_json=p.warnings,
                )
            )
            doc.warnings_json.extend(p.warnings)

        doc.progress_pct = 60
        doc.current_stage = "ai_extraction"
        db.commit()
        _log_event(
            db,
            doc.id,
            "ingestion",
            "completed",
            f"Ingested {ingested.page_count} page(s)/sheet(s) via {ingested.file_type} pipeline.",
            details={"page_count": ingested.page_count, "avg_ocr_confidence": ingested.avg_ocr_confidence},
        )

        # Stage 2: AI Information Extraction
        extracted_invoices = extractor.extract_document(ingested)
        doc.progress_pct = 80
        doc.current_stage = "validation"
        db.commit()
        _log_event(
            db,
            doc.id,
            "ai_extraction",
            "completed",
            f"Extracted {len(extracted_invoices)} structured invoice record(s).",
            details={
                "invoice_count": len(extracted_invoices),
                "provider": extracted_invoices[0].extraction_provider if extracted_invoices else "none",
            },
        )

        # Stage 3: Validation + Embeddings
        existing_fps = _fetch_existing_fingerprints(
            db, file_type=doc.file_type, exclude_document_id=doc.id
        )
        any_needs_review = False

        for inv_data in extracted_invoices:
            val_res = validate_invoice(
                inv_data,
                existing_invoices=existing_fps,
                ocr_confidence=ingested.avg_ocr_confidence,
            )
            if val_res.needs_review:
                any_needs_review = True

            inv_vec = embedder.embed(_invoice_embedding_text(inv_data, doc.original_filename))

            inv_row = ExtractedInvoice(
                document_id=doc.id,
                invoice_number=inv_data.invoice_number,
                invoice_date=inv_data.invoice_date,
                supplier_name=inv_data.supplier_name,
                customer_name=inv_data.customer_name,
                subtotal=inv_data.subtotal,
                tax=inv_data.tax,
                total=inv_data.total,
                currency=inv_data.currency,
                source_pages_json=inv_data.source_pages,
                field_confidences_json=inv_data.field_confidences,
                uncertain_fields_json=inv_data.uncertain_fields,
                extraction_provider=inv_data.extraction_provider,
                validation_status=val_res.status,
                needs_review=val_res.needs_review,
                embedding_json=inv_vec,
            )
            db.add(inv_row)
            db.flush()

            for item in inv_data.line_items:
                db.add(
                    InvoiceLineItem(
                        invoice_id=inv_row.id,
                        description=item.description,
                        quantity=item.quantity,
                        unit_price=item.unit_price,
                        amount=item.amount,
                    )
                )

            for iss in val_res.issues:
                db.add(
                    ValidationIssue(
                        invoice_id=inv_row.id,
                        code=iss.code,
                        severity=iss.severity,
                        field=iss.field,
                        message=iss.message,
                        expected_value=iss.expected_value,
                        actual_value=iss.actual_value,
                    )
                )

            # Register in-batch fingerprint so duplicates inside the same multi-invoice file are caught too
            existing_fps.append(
                ExistingInvoiceFingerprint(
                    invoice_id=inv_row.id,
                    document_id=doc.id,
                    invoice_number=inv_row.invoice_number,
                    supplier_name=inv_row.supplier_name,
                    invoice_date=inv_row.invoice_date,
                    total=inv_row.total,
                )
            )

        # Document-level embedding
        doc.embedding_json = embedder.embed(f"{doc.original_filename} {(doc.extracted_text or '')[:4000]}")
        doc.progress_pct = 100
        doc.current_stage = "completed"
        doc.status = "needs_review" if any_needs_review else "completed"
        doc.processing_time_ms = int((time.perf_counter() - start_ts) * 1000)
        db.commit()

        _log_event(
            db,
            doc.id,
            "validation",
            "completed",
            f"Pipeline finished with status '{doc.status}' in {doc.processing_time_ms} ms.",
            details={"needs_review": any_needs_review, "processing_time_ms": doc.processing_time_ms},
        )
        return doc

    except DocumentCorruptionError as exc:
        doc.status = "failed"
        doc.current_stage = "failed"
        doc.error_message = str(exc)
        doc.processing_time_ms = int((time.perf_counter() - start_ts) * 1000)
        db.commit()
        _log_event(db, doc.id, "ingestion", "failed", f"Corrupted/unreadable document: {exc}")
        return doc
    except Exception as exc:
        logger.exception("Pipeline error processing document %s", document_id)
        doc.status = "failed"
        doc.current_stage = "failed"
        doc.error_message = f"Processing error: {exc}"
        doc.processing_time_ms = int((time.perf_counter() - start_ts) * 1000)
        db.commit()
        _log_event(db, doc.id, "pipeline", "failed", f"Unexpected processing error: {exc}")
        return doc


def apply_manual_correction(
    db: Session,
    invoice: ExtractedInvoice,
    payload: InvoiceCorrectionRequest,
) -> ExtractedInvoice:
    """
    Apply human-in-the-loop manual corrections, record full audit history,
    re-run validation rules, and refresh document status & semantic embeddings.
    """
    scalar_fields = (
        "invoice_number",
        "invoice_date",
        "supplier_name",
        "customer_name",
        "subtotal",
        "tax",
        "total",
        "currency",
    )
    changed = False
    provided = payload.model_dump(exclude_unset=True)

    for fname in scalar_fields:
        if fname in provided:
            old_val = getattr(invoice, fname)
            new_val = provided[fname]
            if old_val != new_val:
                db.add(
                    ManualCorrection(
                        invoice_id=invoice.id,
                        field_name=fname,
                        old_value=None if old_val is None else str(old_val),
                        new_value=None if new_val is None else str(new_val),
                        corrected_by=payload.corrected_by,
                        reason=payload.reason,
                    )
                )
                setattr(invoice, fname, new_val)
                changed = True

    if "line_items" in provided and payload.line_items is not None:
        db.query(InvoiceLineItem).filter(InvoiceLineItem.invoice_id == invoice.id).delete()
        for item in payload.line_items:
            db.add(
                InvoiceLineItem(
                    invoice_id=invoice.id,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price=item.unit_price,
                    amount=item.amount,
                )
            )
        db.add(
            ManualCorrection(
                invoice_id=invoice.id,
                field_name="line_items",
                old_value="(previous line items)",
                new_value=f"{len(payload.line_items)} line item(s)",
                corrected_by=payload.corrected_by,
                reason=payload.reason,
            )
        )
        changed = True

    if changed:
        invoice.is_manually_corrected = True
        db.flush()

    # Re-validate after manual edit
    refreshed_items = (
        db.query(InvoiceLineItem).filter(InvoiceLineItem.invoice_id == invoice.id).all()
    )
    inv_data = ExtractedInvoiceData(
        invoice_number=invoice.invoice_number,
        invoice_date=invoice.invoice_date,
        supplier_name=invoice.supplier_name,
        customer_name=invoice.customer_name,
        subtotal=invoice.subtotal,
        tax=invoice.tax,
        total=invoice.total,
        currency=invoice.currency,
        line_items=[
            ExtractedLineItem(
                description=i.description,
                quantity=i.quantity,
                unit_price=i.unit_price,
                amount=i.amount,
            )
            for i in refreshed_items
        ],
    )
    doc = db.query(Document).filter(Document.id == invoice.document_id).first()
    existing_fps = _fetch_existing_fingerprints(
        db, file_type=doc.file_type if doc else None, exclude_invoice_id=invoice.id
    )
    val_res = validate_invoice(inv_data, existing_invoices=existing_fps)

    db.query(ValidationIssue).filter(ValidationIssue.invoice_id == invoice.id).delete()
    for iss in val_res.issues:
        db.add(
            ValidationIssue(
                invoice_id=invoice.id,
                code=iss.code,
                severity=iss.severity,
                field=iss.field,
                message=iss.message,
                expected_value=iss.expected_value,
                actual_value=iss.actual_value,
            )
        )

    invoice.validation_status = val_res.status
    invoice.needs_review = val_res.needs_review
    invoice.uncertain_fields_json = [
        f for f in (invoice.uncertain_fields_json or []) if f not in provided
    ]

    # Update embedding & parent document status
    if doc:
        invoice.embedding_json = EmbeddingProvider().embed(
            _invoice_embedding_text(inv_data, doc.original_filename)
        )
        db.flush()
        all_invs = db.query(ExtractedInvoice).filter(ExtractedInvoice.document_id == doc.id).all()
        doc.status = "needs_review" if any(i.needs_review for i in all_invs) else "completed"
        _log_event(
            db,
            doc.id,
            "manual_correction",
            "completed",
            f"Manual correction applied to invoice {invoice.id} by {payload.corrected_by}; validation status is now '{val_res.status}'.",
        )

    db.commit()
    db.refresh(invoice)
    return invoice
