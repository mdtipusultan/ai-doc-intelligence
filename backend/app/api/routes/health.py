from __future__ import annotations

from collections import Counter
from typing import Any, Dict

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, ExtractedInvoice
from app.db.session import get_db
from app.schemas.documents import SystemStatsSchema
from app.services.llm_providers import get_llm_provider
from app.services.ocr import get_ocr_engine

router = APIRouter(tags=["Health & Stats"])


@router.get("/health")
def health_check() -> Dict[str, Any]:
    settings = get_settings()
    ocr = get_ocr_engine()
    llm = get_llm_provider()
    return {
        "status": "ok",
        "service": settings.app_name,
        "environment": settings.app_env,
        "database_dialect": "postgresql" if settings.is_postgres else "sqlite",
        "worker_mode": "inprocess" if settings.use_inprocess_worker else "celery_redis",
        "ocr_engines": ocr.available_engines(),
        "llm_provider": llm.name,
    }


@router.get("/stats", response_model=SystemStatsSchema)
def get_system_stats(db: Session = Depends(get_db)) -> SystemStatsSchema:
    docs = db.query(Document).all()
    invs = db.query(ExtractedInvoice).all()

    times = [d.processing_time_ms for d in docs if d.processing_time_ms is not None]
    avg_ms = round(sum(times) / len(times), 1) if times else None
    by_type = dict(Counter(d.file_type for d in docs))

    return SystemStatsSchema(
        total_documents=len(docs),
        completed_documents=sum(1 for d in docs if d.status == "completed"),
        needs_review_documents=sum(1 for d in docs if d.status == "needs_review"),
        failed_documents=sum(1 for d in docs if d.status == "failed"),
        processing_documents=sum(1 for d in docs if d.status in ("queued", "processing")),
        total_invoices=len(invs),
        valid_invoices=sum(1 for i in invs if i.validation_status == "valid"),
        flagged_invoices=sum(1 for i in invs if i.needs_review),
        avg_processing_time_ms=avg_ms,
        total_pages_processed=sum(d.page_count for d in docs),
        documents_by_type=by_type,
    )
