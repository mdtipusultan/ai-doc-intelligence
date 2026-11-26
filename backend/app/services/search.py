from __future__ import annotations

import math
import re
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session, joinedload

from app.db.models import Document, ExtractedInvoice
from app.schemas.documents import SearchResponse, SearchResultItem
from app.services.llm_providers import EmbeddingProvider


def _cosine_similarity(a: Optional[List[float]], b: Optional[List[float]]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-12 or nb <= 1e-12:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _keyword_score(query: str, haystack: str) -> float:
    q = query.strip().lower()
    if not q:
        return 1.0
    h = haystack.lower()
    if q in h:
        return 1.0
    tokens = [t for t in re.findall(r"[a-z0-9]+", q) if len(t) >= 2]
    if not tokens:
        return 0.0
    matched = sum(1 for t in tokens if t in h)
    return matched / len(tokens)


def _extract_snippet(query: Optional[str], text: str, max_len: int = 220) -> str:
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return ""
    if not query:
        return clean[:max_len] + ("..." if len(clean) > max_len else "")
    q_low = query.strip().lower()
    idx = clean.lower().find(q_low)
    if idx == -1:
        for tok in re.findall(r"[a-z0-9]+", q_low):
            if len(tok) >= 3:
                idx = clean.lower().find(tok)
                if idx != -1:
                    break
    if idx == -1:
        return clean[:max_len] + ("..." if len(clean) > max_len else "")
    start = max(0, idx - 60)
    end = min(len(clean), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


def search_documents(
    db: Session,
    query: Optional[str] = None,
    mode: str = "hybrid",  # keyword | semantic | hybrid
    file_type: Optional[str] = None,
    status: Optional[str] = None,
    validation_status: Optional[str] = None,
    supplier: Optional[str] = None,
    currency: Optional[str] = None,
    needs_review: Optional[bool] = None,
    min_total: Optional[float] = None,
    max_total: Optional[float] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 50,
) -> SearchResponse:
    """
    Search extracted invoices and documents using:
      - Structured keyword/attribute filters (supplier, currency, amount range, date range, status)
      - Full-text keyword scoring
      - Semantic cosine similarity over embeddings
      - Hybrid Reciprocal Rank Fusion (RRF) combining lexical + semantic relevance
    """
    q = db.query(Document).options(joinedload(Document.invoices))
    if file_type:
        q = q.filter(Document.file_type == file_type.lower())
    if status:
        q = q.filter(Document.status == status.lower())

    docs = q.order_by(Document.created_at.desc()).all()

    embedder = EmbeddingProvider()
    query_vec: Optional[List[float]] = None
    if query and mode in ("semantic", "hybrid"):
        query_vec = embedder.embed(query)

    candidates: List[Tuple[Document, Optional[ExtractedInvoice], str, Optional[List[float]]]] = []
    for doc in docs:
        if doc.invoices:
            for inv in doc.invoices:
                if validation_status and inv.validation_status != validation_status:
                    continue
                if needs_review is not None and inv.needs_review != needs_review:
                    continue
                if supplier and (not inv.supplier_name or supplier.lower() not in inv.supplier_name.lower()):
                    continue
                if currency and (not inv.currency or inv.currency.upper() != currency.upper()):
                    continue
                if min_total is not None and (inv.total is None or inv.total < min_total):
                    continue
                if max_total is not None and (inv.total is None or inv.total > max_total):
                    continue
                if date_from and (not inv.invoice_date or inv.invoice_date < date_from):
                    continue
                if date_to and (not inv.invoice_date or inv.invoice_date > date_to):
                    continue

                searchable_text = " ".join(
                    filter(
                        None,
                        [
                            doc.original_filename,
                            inv.invoice_number,
                            inv.invoice_date,
                            inv.supplier_name,
                            inv.customer_name,
                            inv.currency,
                            str(inv.total) if inv.total is not None else None,
                            doc.extracted_text or "",
                        ],
                    )
                )
                candidates.append((doc, inv, searchable_text, inv.embedding_json or doc.embedding_json))
        else:
            # Include non-extracted / failed documents only if no invoice-specific filter was applied
            if any(
                x is not None
                for x in (validation_status, needs_review, supplier, currency, min_total, max_total, date_from, date_to)
            ):
                continue
            searchable_text = f"{doc.original_filename} {doc.extracted_text or ''} {doc.error_message or ''}"
            candidates.append((doc, None, searchable_text, doc.embedding_json))

    # Score candidates
    scored: List[Tuple[float, str, Document, Optional[ExtractedInvoice], str]] = []
    if not query or not query.strip():
        for doc, inv, text_blob, _vec in candidates:
            scored.append((1.0, "keyword", doc, inv, text_blob))
    else:
        kw_scores: Dict[int, float] = {}
        sem_scores: Dict[int, float] = {}
        for idx, (_doc, _inv, text_blob, vec) in enumerate(candidates):
            if mode in ("keyword", "hybrid"):
                kw_scores[idx] = _keyword_score(query, text_blob)
            if mode in ("semantic", "hybrid") and query_vec is not None:
                sem_scores[idx] = _cosine_similarity(query_vec, vec)

        if mode == "keyword":
            for idx, score in kw_scores.items():
                if score > 0.0:
                    doc, inv, text_blob, _ = candidates[idx]
                    scored.append((round(score, 4), "keyword", doc, inv, text_blob))
        elif mode == "semantic":
            for idx, score in sem_scores.items():
                if score > 0.05:
                    doc, inv, text_blob, _ = candidates[idx]
                    scored.append((round(score, 4), "semantic", doc, inv, text_blob))
        else:
            # Hybrid RRF + direct score blend
            kw_rank = {
                idx: rank
                for rank, (idx, sc) in enumerate(
                    sorted(kw_scores.items(), key=lambda x: x[1], reverse=True), start=1
                )
                if sc > 0
            }
            sem_rank = {
                idx: rank
                for rank, (idx, sc) in enumerate(
                    sorted(sem_scores.items(), key=lambda x: x[1], reverse=True), start=1
                )
                if sc > 0.05
            }
            for idx in range(len(candidates)):
                ks = kw_scores.get(idx, 0.0)
                ss = sem_scores.get(idx, 0.0)
                if ks <= 0.0 and ss <= 0.08:
                    continue
                rrf = (1.0 / (40 + kw_rank[idx]) if idx in kw_rank else 0.0) + (
                    1.0 / (40 + sem_rank[idx]) if idx in sem_rank else 0.0
                )
                blended = round(0.55 * ks + 0.45 * ss + rrf * 10.0, 4)
                mtype = "hybrid" if (ks > 0 and ss > 0.08) else ("keyword" if ks > 0 else "semantic")
                doc, inv, text_blob, _ = candidates[idx]
                scored.append((blended, mtype, doc, inv, text_blob))

        scored.sort(key=lambda x: x[0], reverse=True)

    results: List[SearchResultItem] = []
    for score, mtype, doc, inv, text_blob in scored[:limit]:
        results.append(
            SearchResultItem(
                document_id=doc.id,
                invoice_id=inv.id if inv else None,
                filename=doc.original_filename,
                file_type=doc.file_type,
                status=doc.status,
                invoice_number=inv.invoice_number if inv else None,
                invoice_date=inv.invoice_date if inv else None,
                supplier_name=inv.supplier_name if inv else None,
                customer_name=inv.customer_name if inv else None,
                total=inv.total if inv else None,
                currency=inv.currency if inv else None,
                validation_status=inv.validation_status if inv else None,
                needs_review=inv.needs_review if inv else False,
                score=score,
                match_type=mtype,
                snippet=_extract_snippet(query, text_blob),
            )
        )

    return SearchResponse(
        query=query,
        mode=mode,
        total_results=len(results),
        results=results,
    )
