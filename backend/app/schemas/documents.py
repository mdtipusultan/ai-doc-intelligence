from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class LineItemSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[str] = None
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None


class ValidationIssueSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Optional[str] = None
    code: str
    severity: str
    field: Optional[str] = None
    message: str
    expected_value: Optional[str] = None
    actual_value: Optional[str] = None
    resolved: bool = False


class ManualCorrectionSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    field_name: str
    old_value: Optional[str] = None
    new_value: Optional[str] = None
    corrected_by: str
    reason: Optional[str] = None
    created_at: datetime


class ExtractedInvoiceSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    document_id: str
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    source_pages: List[int] = Field(default_factory=list)
    field_confidences: Dict[str, float] = Field(default_factory=dict)
    uncertain_fields: List[str] = Field(default_factory=list)
    extraction_provider: str = "heuristic"
    validation_status: str
    needs_review: bool
    is_manually_corrected: bool
    line_items: List[LineItemSchema] = Field(default_factory=list)
    validation_issues: List[ValidationIssueSchema] = Field(default_factory=list)
    corrections: List[ManualCorrectionSchema] = Field(default_factory=list)


class ProcessingEventSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    stage: str
    status: str
    message: str
    details_json: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class DocumentPageSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_number: int
    extraction_method: str
    sheet_name: Optional[str] = None
    ocr_confidence: Optional[float] = None
    text_content: str
    warnings_json: List[str] = Field(default_factory=list)


class DocumentSummarySchema(BaseModel):
    id: str
    original_filename: str
    file_type: str
    mime_type: str
    file_size_bytes: int
    status: str
    progress_pct: int
    current_stage: str
    page_count: int
    avg_ocr_confidence: Optional[float] = None
    invoice_count: int = 0
    needs_review_count: int = 0
    error_count: int = 0
    error_message: Optional[str] = None
    retry_count: int = 0
    processing_time_ms: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class DocumentDetailSchema(DocumentSummarySchema):
    sha256: str
    extracted_text: Optional[str] = None
    metadata_json: Dict[str, Any] = Field(default_factory=dict)
    warnings_json: List[str] = Field(default_factory=list)
    pages: List[DocumentPageSchema] = Field(default_factory=list)
    invoices: List[ExtractedInvoiceSchema] = Field(default_factory=list)
    events: List[ProcessingEventSchema] = Field(default_factory=list)


class DocumentStatusSchema(BaseModel):
    id: str
    original_filename: str
    status: str
    progress_pct: int
    current_stage: str
    page_count: int
    error_message: Optional[str] = None
    retry_count: int
    processing_time_ms: Optional[int] = None
    updated_at: datetime


class UploadResponseItem(BaseModel):
    document_id: Optional[str] = None
    filename: str
    status: str
    message: str


class BatchUploadResponse(BaseModel):
    uploaded_count: int
    rejected_count: int
    items: List[UploadResponseItem]


class InvoiceCorrectionRequest(BaseModel):
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: Optional[List[LineItemSchema]] = None
    corrected_by: str = "reviewer"
    reason: Optional[str] = None


class SearchResultItem(BaseModel):
    document_id: str
    invoice_id: Optional[str] = None
    filename: str
    file_type: str
    status: str
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    validation_status: Optional[str] = None
    needs_review: bool = False
    score: float
    match_type: str  # keyword | semantic | hybrid
    snippet: str = ""


class SearchResponse(BaseModel):
    query: Optional[str] = None
    mode: str
    total_results: int
    results: List[SearchResultItem]


class CrossVerifyRequest(BaseModel):
    mode: str = "pdf_vs_excel"  # pdf_vs_pdf | pdf_vs_excel | custom
    source_document_ids: Optional[List[str]] = None
    target_document_ids: Optional[List[str]] = None
    tolerance: float = 0.02


class CrossVerifyReportSchema(BaseModel):
    id: str
    mode: str
    source_document_ids: List[str]
    target_document_ids: List[str]
    total_source_invoices: int
    total_target_invoices: int
    matched_count: int
    mismatch_count: int
    missing_in_target_count: int
    missing_in_source_count: int
    match_rate: float
    items: List[Dict[str, Any]]
    created_at: datetime


class SystemStatsSchema(BaseModel):
    total_documents: int
    completed_documents: int
    needs_review_documents: int
    failed_documents: int
    processing_documents: int
    total_invoices: int
    valid_invoices: int
    flagged_invoices: int
    avg_processing_time_ms: Optional[float] = None
    total_pages_processed: int
    documents_by_type: Dict[str, int]
