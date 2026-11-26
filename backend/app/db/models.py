from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _uuid() -> str:
    return str(uuid.uuid4())


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    safe_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(512), nullable=False)
    file_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # pdf | image | spreadsheet | csv
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued", index=True
    )  # queued | processing | completed | needs_review | failed
    progress_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_stage: Mapped[str] = mapped_column(String(128), nullable=False, default="queued")

    page_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_ocr_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    extracted_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    warnings_json: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    embedding_json: Mapped[Optional[List[float]]] = mapped_column(JSON, nullable=True)

    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    processing_time_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    pages: Mapped[List["DocumentPage"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="DocumentPage.page_number"
    )
    invoices: Mapped[List["ExtractedInvoice"]] = relationship(
        back_populates="document", cascade="all, delete-orphan"
    )
    events: Mapped[List["ProcessingEvent"]] = relationship(
        back_populates="document", cascade="all, delete-orphan", order_by="ProcessingEvent.created_at"
    )


class DocumentPage(Base):
    __tablename__ = "document_pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(64), nullable=False)
    sheet_name: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    ocr_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    text_content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    warnings_json: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)

    document: Mapped["Document"] = relationship(back_populates="pages")


class ExtractedInvoice(Base):
    __tablename__ = "extracted_invoices"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )

    invoice_number: Mapped[Optional[str]] = mapped_column(String(128), nullable=True, index=True)
    invoice_date: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    supplier_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)
    customer_name: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, index=True)

    subtotal: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tax: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    total: Mapped[Optional[float]] = mapped_column(Float, nullable=True, index=True)
    currency: Mapped[Optional[str]] = mapped_column(String(16), nullable=True, index=True)

    source_pages_json: Mapped[List[int]] = mapped_column(JSON, nullable=False, default=list)
    field_confidences_json: Mapped[Dict[str, float]] = mapped_column(JSON, nullable=False, default=dict)
    uncertain_fields_json: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    extraction_provider: Mapped[str] = mapped_column(String(64), nullable=False, default="heuristic")

    validation_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="needs_review", index=True
    )  # valid | needs_review | invalid
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    is_manually_corrected: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    embedding_json: Mapped[Optional[List[float]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

    document: Mapped["Document"] = relationship(back_populates="invoices")
    line_items: Mapped[List["InvoiceLineItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    validation_issues: Mapped[List["ValidationIssue"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    corrections: Mapped[List["ManualCorrection"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="ManualCorrection.created_at"
    )

    __table_args__ = (
        Index("ix_invoice_supplier_date", "supplier_name", "invoice_date"),
    )


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    quantity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    amount: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    invoice: Mapped["ExtractedInvoice"] = relationship(back_populates="line_items")


class ValidationIssue(Base):
    __tablename__ = "validation_issues"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # error | warning | info
    field: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    expected_value: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    actual_value: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    invoice: Mapped["ExtractedInvoice"] = relationship(back_populates="validation_issues")


class ProcessingEvent(Base):
    __tablename__ = "processing_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    document_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True
    )
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)  # started | progress | completed | failed
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)

    document: Mapped["Document"] = relationship(back_populates="events")


class ManualCorrection(Base):
    __tablename__ = "manual_corrections"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    invoice_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("extracted_invoices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    field_name: Mapped[str] = mapped_column(String(128), nullable=False)
    old_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    new_value: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    corrected_by: Mapped[str] = mapped_column(String(128), nullable=False, default="reviewer")
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    invoice: Mapped["ExtractedInvoice"] = relationship(back_populates="corrections")


class CrossVerificationReport(Base):
    __tablename__ = "cross_verification_reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)  # pdf_vs_pdf | pdf_vs_excel | custom
    source_document_ids_json: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    target_document_ids_json: Mapped[List[str]] = mapped_column(JSON, nullable=False, default=list)
    total_source_invoices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_target_invoices: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    matched_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    mismatch_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_in_target_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    missing_in_source_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    match_rate: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    items_json: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
