from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session, joinedload

from app.api.deps import verify_api_key
from app.db.models import Document, ExtractedInvoice, ProcessingEvent
from app.db.session import get_db
from app.schemas.documents import (
    BatchUploadResponse,
    DocumentDetailSchema,
    DocumentPageSchema,
    DocumentStatusSchema,
    DocumentSummarySchema,
    ExtractedInvoiceSchema,
    InvoiceCorrectionRequest,
    LineItemSchema,
    ManualCorrectionSchema,
    ProcessingEventSchema,
    UploadResponseItem,
    ValidationIssueSchema,
)
from app.services.pipeline import apply_manual_correction
from app.services.storage import StorageValidationError, save_uploaded_bytes
from app.workers.tasks import enqueue_document_processing

router = APIRouter(tags=["Documents & Invoices"])


def _serialize_invoice(inv: ExtractedInvoice) -> ExtractedInvoiceSchema:
    return ExtractedInvoiceSchema(
        id=inv.id,
        document_id=inv.document_id,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        currency=inv.currency,
        source_pages=list(inv.source_pages_json or []),
        field_confidences=dict(inv.field_confidences_json or {}),
        uncertain_fields=list(inv.uncertain_fields_json or []),
        extraction_provider=inv.extraction_provider,
        validation_status=inv.validation_status,
        needs_review=inv.needs_review,
        is_manually_corrected=inv.is_manually_corrected,
        line_items=[LineItemSchema.model_validate(li) for li in inv.line_items],
        validation_issues=[ValidationIssueSchema.model_validate(vi) for vi in inv.validation_issues],
        corrections=[ManualCorrectionSchema.model_validate(mc) for mc in inv.corrections],
    )


def _serialize_summary(doc: Document) -> DocumentSummarySchema:
    invs = doc.invoices or []
    error_cnt = sum(
        1 for inv in invs for iss in inv.validation_issues if iss.severity == "error"
    )
    return DocumentSummarySchema(
        id=doc.id,
        original_filename=doc.original_filename,
        file_type=doc.file_type,
        mime_type=doc.mime_type,
        file_size_bytes=doc.file_size_bytes,
        status=doc.status,
        progress_pct=doc.progress_pct,
        current_stage=doc.current_stage,
        page_count=doc.page_count,
        avg_ocr_confidence=doc.avg_ocr_confidence,
        invoice_count=len(invs),
        needs_review_count=sum(1 for i in invs if i.needs_review),
        error_count=error_cnt,
        error_message=doc.error_message,
        retry_count=doc.retry_count,
        processing_time_ms=doc.processing_time_ms,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def _serialize_detail(doc: Document) -> DocumentDetailSchema:
    summary = _serialize_summary(doc)
    return DocumentDetailSchema(
        **summary.model_dump(),
        sha256=doc.sha256,
        extracted_text=doc.extracted_text,
        metadata_json=dict(doc.metadata_json or {}),
        warnings_json=list(doc.warnings_json or []),
        pages=[DocumentPageSchema.model_validate(p) for p in doc.pages],
        invoices=[_serialize_invoice(i) for i in doc.invoices],
        events=[ProcessingEventSchema.model_validate(e) for e in doc.events],
    )


@router.post(
    "/documents/upload",
    response_model=BatchUploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(verify_api_key)],
)
async def upload_documents(
    files: List[UploadFile] = File(...),
    sync: bool = Query(default=False, description="Process synchronously (useful for tests/CLI)."),
    db: Session = Depends(get_db),
) -> BatchUploadResponse:
    if not files:
        raise HTTPException(status_code=400, detail="At least one file is required.")

    items: List[UploadResponseItem] = []
    uploaded_count = 0
    rejected_count = 0

    for up in files:
        fname = up.filename or "unnamed"
        try:
            content = await up.read()
            stored = save_uploaded_bytes(fname, content)
        except StorageValidationError as exc:
            rejected_count += 1
            items.append(
                UploadResponseItem(
                    document_id=None,
                    filename=fname,
                    status="rejected",
                    message=str(exc),
                )
            )
            continue

        doc = Document(
            original_filename=stored.original_filename,
            safe_filename=stored.safe_filename,
            storage_path=str(stored.storage_path),
            file_type=stored.file_type,
            mime_type=stored.mime_type,
            file_size_bytes=stored.file_size_bytes,
            sha256=stored.sha256,
            status="queued",
            progress_pct=0,
            current_stage="queued",
            warnings_json=[]
            if stored.magic_valid
            else ["File binary signature did not match declared extension; attempting guarded parse."],
        )
        db.add(doc)
        db.flush()
        db.add(
            ProcessingEvent(
                document_id=doc.id,
                stage="upload",
                status="completed",
                message=f"Uploaded '{stored.original_filename}' ({stored.file_size_bytes} bytes).",
            )
        )
        db.commit()

        worker_ref = enqueue_document_processing(doc.id, sync=sync)
        db.refresh(doc)

        uploaded_count += 1
        items.append(
            UploadResponseItem(
                document_id=doc.id,
                filename=stored.original_filename,
                status=doc.status,
                message=f"Queued for processing ({worker_ref}).",
            )
        )

    return BatchUploadResponse(
        uploaded_count=uploaded_count,
        rejected_count=rejected_count,
        items=items,
    )


@router.get("/documents", response_model=List[DocumentSummarySchema])
def list_documents(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    file_type: Optional[str] = Query(default=None),
    needs_review: Optional[bool] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> List[DocumentSummarySchema]:
    q = db.query(Document).options(
        joinedload(Document.invoices).joinedload(ExtractedInvoice.validation_issues)
    )
    if status_filter:
        q = q.filter(Document.status == status_filter.lower())
    if file_type:
        q = q.filter(Document.file_type == file_type.lower())
    if needs_review is True:
        q = q.filter(Document.status == "needs_review")

    docs = q.order_by(Document.created_at.desc()).offset(offset).limit(limit).all()
    return [_serialize_summary(d) for d in docs]


@router.get("/documents/{document_id}", response_model=DocumentDetailSchema)
def get_document(document_id: str, db: Session = Depends(get_db)) -> DocumentDetailSchema:
    doc = (
        db.query(Document)
        .options(
            joinedload(Document.pages),
            joinedload(Document.events),
            joinedload(Document.invoices).joinedload(ExtractedInvoice.line_items),
            joinedload(Document.invoices).joinedload(ExtractedInvoice.validation_issues),
            joinedload(Document.invoices).joinedload(ExtractedInvoice.corrections),
        )
        .filter(Document.id == document_id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return _serialize_detail(doc)


@router.get("/documents/{document_id}/status", response_model=DocumentStatusSchema)
def get_document_status(document_id: str, db: Session = Depends(get_db)) -> DocumentStatusSchema:
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return DocumentStatusSchema(
        id=doc.id,
        original_filename=doc.original_filename,
        status=doc.status,
        progress_pct=doc.progress_pct,
        current_stage=doc.current_stage,
        page_count=doc.page_count,
        error_message=doc.error_message,
        retry_count=doc.retry_count,
        processing_time_ms=doc.processing_time_ms,
        updated_at=doc.updated_at,
    )


@router.get("/documents/{document_id}/results")
def get_document_results(document_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    doc = (
        db.query(Document)
        .options(
            joinedload(Document.invoices).joinedload(ExtractedInvoice.line_items),
            joinedload(Document.invoices).joinedload(ExtractedInvoice.validation_issues),
            joinedload(Document.invoices).joinedload(ExtractedInvoice.corrections),
        )
        .filter(Document.id == document_id)
        .first()
    )
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return {
        "document_id": doc.id,
        "filename": doc.original_filename,
        "status": doc.status,
        "page_count": doc.page_count,
        "avg_ocr_confidence": doc.avg_ocr_confidence,
        "invoices": [_serialize_invoice(i).model_dump() for i in doc.invoices],
    }


@router.post(
    "/documents/{document_id}/reprocess",
    response_model=DocumentStatusSchema,
    dependencies=[Depends(verify_api_key)],
)
def reprocess_document(
    document_id: str,
    sync: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> DocumentStatusSchema:
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    doc.retry_count += 1
    doc.status = "queued"
    doc.progress_pct = 0
    doc.current_stage = "queued_for_reprocess"
    doc.error_message = None
    db.add(
        ProcessingEvent(
            document_id=doc.id,
            stage="reprocess",
            status="started",
            message=f"Reprocessing requested (attempt #{doc.retry_count}).",
        )
    )
    db.commit()

    enqueue_document_processing(doc.id, sync=sync)
    db.refresh(doc)
    return DocumentStatusSchema(
        id=doc.id,
        original_filename=doc.original_filename,
        status=doc.status,
        progress_pct=doc.progress_pct,
        current_stage=doc.current_stage,
        page_count=doc.page_count,
        error_message=doc.error_message,
        retry_count=doc.retry_count,
        processing_time_ms=doc.processing_time_ms,
        updated_at=doc.updated_at,
    )


@router.post(
    "/documents/reprocess-failed",
    dependencies=[Depends(verify_api_key)],
)
def reprocess_all_failed(
    sync: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    failed_docs = db.query(Document).filter(Document.status == "failed").all()
    requeued: List[str] = []
    for doc in failed_docs:
        doc.retry_count += 1
        doc.status = "queued"
        doc.progress_pct = 0
        doc.current_stage = "queued_for_reprocess"
        doc.error_message = None
        db.add(
            ProcessingEvent(
                document_id=doc.id,
                stage="reprocess",
                status="started",
                message=f"Bulk reprocessing requested (attempt #{doc.retry_count}).",
            )
        )
        db.commit()
        enqueue_document_processing(doc.id, sync=sync)
        requeued.append(doc.id)
    return {"requeued_count": len(requeued), "document_ids": requeued}


@router.patch(
    "/invoices/{invoice_id}",
    response_model=ExtractedInvoiceSchema,
    dependencies=[Depends(verify_api_key)],
)
def correct_invoice(
    invoice_id: str,
    payload: InvoiceCorrectionRequest,
    db: Session = Depends(get_db),
) -> ExtractedInvoiceSchema:
    inv = (
        db.query(ExtractedInvoice)
        .options(
            joinedload(ExtractedInvoice.line_items),
            joinedload(ExtractedInvoice.validation_issues),
            joinedload(ExtractedInvoice.corrections),
        )
        .filter(ExtractedInvoice.id == invoice_id)
        .first()
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Extracted invoice not found.")

    updated = apply_manual_correction(db, inv, payload)
    # Reload relationships cleanly
    refreshed = (
        db.query(ExtractedInvoice)
        .options(
            joinedload(ExtractedInvoice.line_items),
            joinedload(ExtractedInvoice.validation_issues),
            joinedload(ExtractedInvoice.corrections),
        )
        .filter(ExtractedInvoice.id == updated.id)
        .first()
    )
    return _serialize_invoice(refreshed)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_api_key)],
)
def delete_document(document_id: str, db: Session = Depends(get_db)) -> None:
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    try:
        p = Path(doc.storage_path)
        if p.exists():
            p.unlink()
    except OSError:
        pass
    db.delete(doc)
    db.commit()
