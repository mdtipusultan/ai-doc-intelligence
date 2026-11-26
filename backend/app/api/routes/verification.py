from __future__ import annotations

from dataclasses import asdict
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.api.deps import verify_api_key
from app.db.models import CrossVerificationReport, Document, ExtractedInvoice
from app.db.session import get_db
from app.schemas.documents import CrossVerifyReportSchema, CrossVerifyRequest
from app.services.cross_verification import InvoiceRecordView, run_cross_verification

router = APIRouter(tags=["Cross-Verification"])


def _to_views(docs: List[Document]) -> List[InvoiceRecordView]:
    views: List[InvoiceRecordView] = []
    for doc in docs:
        for inv in doc.invoices:
            views.append(
                InvoiceRecordView(
                    invoice_id=inv.id,
                    document_id=doc.id,
                    filename=doc.original_filename,
                    file_type=doc.file_type,
                    invoice_number=inv.invoice_number,
                    invoice_date=inv.invoice_date,
                    supplier_name=inv.supplier_name,
                    customer_name=inv.customer_name,
                    subtotal=inv.subtotal,
                    tax=inv.tax,
                    total=inv.total,
                    currency=inv.currency,
                    line_item_count=len(inv.line_items),
                )
            )
    return views


def _serialize_report(rep: CrossVerificationReport) -> CrossVerifyReportSchema:
    return CrossVerifyReportSchema(
        id=rep.id,
        mode=rep.mode,
        source_document_ids=list(rep.source_document_ids_json or []),
        target_document_ids=list(rep.target_document_ids_json or []),
        total_source_invoices=rep.total_source_invoices,
        total_target_invoices=rep.total_target_invoices,
        matched_count=rep.matched_count,
        mismatch_count=rep.mismatch_count,
        missing_in_target_count=rep.missing_in_target_count,
        missing_in_source_count=rep.missing_in_source_count,
        match_rate=rep.match_rate,
        items=list(rep.items_json or []),
        created_at=rep.created_at,
    )


@router.post(
    "/cross-verify",
    response_model=CrossVerifyReportSchema,
    dependencies=[Depends(verify_api_key)],
)
def create_cross_verification(
    req: CrossVerifyRequest,
    db: Session = Depends(get_db),
) -> CrossVerifyReportSchema:
    all_docs = (
        db.query(Document)
        .options(joinedload(Document.invoices).joinedload(ExtractedInvoice.line_items))
        .filter(Document.status.in_(["completed", "needs_review"]))
        .all()
    )
    by_id = {d.id: d for d in all_docs}

    if req.source_document_ids and req.target_document_ids:
        src_docs = [by_id[i] for i in req.source_document_ids if i in by_id]
        tgt_docs = [by_id[i] for i in req.target_document_ids if i in by_id]
    elif req.mode == "pdf_vs_excel":
        src_docs = [d for d in all_docs if d.file_type in ("pdf", "image")]
        tgt_docs = [d for d in all_docs if d.file_type in ("spreadsheet", "csv")]
    elif req.mode == "pdf_vs_pdf":
        pdf_docs = [d for d in all_docs if d.file_type in ("pdf", "image")]
        if len(pdf_docs) < 2:
            raise HTTPException(
                status_code=400,
                detail="At least two processed PDF/image documents are required for pdf_vs_pdf verification.",
            )
        mid = len(pdf_docs) // 2
        src_docs = pdf_docs[:mid]
        tgt_docs = pdf_docs[mid:]
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide source_document_ids and target_document_ids for custom mode.",
        )

    summary = run_cross_verification(
        source_invoices=_to_views(src_docs),
        target_invoices=_to_views(tgt_docs),
        mode=req.mode,
        tolerance=req.tolerance,
    )

    report = CrossVerificationReport(
        mode=summary.mode,
        source_document_ids_json=[d.id for d in src_docs],
        target_document_ids_json=[d.id for d in tgt_docs],
        total_source_invoices=summary.total_source_invoices,
        total_target_invoices=summary.total_target_invoices,
        matched_count=summary.matched_count,
        mismatch_count=summary.mismatch_count,
        missing_in_target_count=summary.missing_in_target_count,
        missing_in_source_count=summary.missing_in_source_count,
        match_rate=summary.match_rate,
        items_json=[asdict(i) for i in summary.items],
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return _serialize_report(report)


@router.get("/cross-verify", response_model=List[CrossVerifyReportSchema])
def list_cross_verifications(
    limit: int = 20,
    db: Session = Depends(get_db),
) -> List[CrossVerifyReportSchema]:
    rows = (
        db.query(CrossVerificationReport)
        .order_by(CrossVerificationReport.created_at.desc())
        .limit(limit)
        .all()
    )
    return [_serialize_report(r) for r in rows]


@router.get("/cross-verify/{report_id}", response_model=CrossVerifyReportSchema)
def get_cross_verification(
    report_id: str,
    db: Session = Depends(get_db),
) -> CrossVerifyReportSchema:
    row = db.query(CrossVerificationReport).filter(CrossVerificationReport.id == report_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Cross-verification report not found.")
    return _serialize_report(row)
