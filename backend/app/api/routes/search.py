from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.documents import SearchResponse
from app.services.search import search_documents

router = APIRouter(tags=["Search"])


@router.get("/search", response_model=SearchResponse)
def search_endpoint(
    q: Optional[str] = Query(default=None, description="Keyword or natural-language semantic query."),
    mode: str = Query(default="hybrid", pattern="^(keyword|semantic|hybrid)$"),
    file_type: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    validation_status: Optional[str] = Query(default=None),
    supplier: Optional[str] = Query(default=None),
    currency: Optional[str] = Query(default=None),
    needs_review: Optional[bool] = Query(default=None),
    min_total: Optional[float] = Query(default=None),
    max_total: Optional[float] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> SearchResponse:
    return search_documents(
        db=db,
        query=q,
        mode=mode,
        file_type=file_type,
        status=status,
        validation_status=validation_status,
        supplier=supplier,
        currency=currency,
        needs_review=needs_review,
        min_total=min_total,
        max_total=max_total,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
    )
