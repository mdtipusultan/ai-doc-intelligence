export const API_BASE =
  process.env.NEXT_PUBLIC_API_URL?.replace(/\/$/, "") || "http://localhost:8000";

const API_V1 = `${API_BASE}/api/v1`;

export interface LineItem {
  id?: string;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
}

export interface ValidationIssue {
  id?: string;
  code: string;
  severity: "error" | "warning" | "info" | string;
  field: string | null;
  message: string;
  expected_value: string | null;
  actual_value: string | null;
  resolved: boolean;
}

export interface ManualCorrection {
  id: string;
  field_name: string;
  old_value: string | null;
  new_value: string | null;
  corrected_by: string;
  reason: string | null;
  created_at: string;
}

export interface ExtractedInvoice {
  id: string;
  document_id: string;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  source_pages: number[];
  field_confidences: Record<string, number>;
  uncertain_fields: string[];
  extraction_provider: string;
  validation_status: "valid" | "needs_review" | "invalid" | string;
  needs_review: boolean;
  is_manually_corrected: boolean;
  line_items: LineItem[];
  validation_issues: ValidationIssue[];
  corrections: ManualCorrection[];
}

export interface ProcessingEvent {
  id: string;
  stage: string;
  status: string;
  message: string;
  details_json: Record<string, unknown>;
  created_at: string;
}

export interface DocumentPage {
  page_number: number;
  extraction_method: string;
  sheet_name: string | null;
  ocr_confidence: number | null;
  text_content: string;
  warnings_json: string[];
}

export interface DocumentSummary {
  id: string;
  original_filename: string;
  file_type: string;
  mime_type: string;
  file_size_bytes: number;
  status: "queued" | "processing" | "completed" | "needs_review" | "failed" | string;
  progress_pct: number;
  current_stage: string;
  page_count: number;
  avg_ocr_confidence: number | null;
  invoice_count: number;
  needs_review_count: number;
  error_count: number;
  error_message: string | null;
  retry_count: number;
  processing_time_ms: number | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  sha256: string;
  extracted_text: string | null;
  metadata_json: Record<string, unknown>;
  warnings_json: string[];
  pages: DocumentPage[];
  invoices: ExtractedInvoice[];
  events: ProcessingEvent[];
}

export interface SystemStats {
  total_documents: number;
  completed_documents: number;
  needs_review_documents: number;
  failed_documents: number;
  processing_documents: number;
  total_invoices: number;
  valid_invoices: number;
  flagged_invoices: number;
  avg_processing_time_ms: number | null;
  total_pages_processed: number;
  documents_by_type: Record<string, number>;
}

export interface HealthInfo {
  status: string;
  service: string;
  environment: string;
  database_dialect: string;
  worker_mode: string;
  ocr_engines: string[];
  llm_provider: string;
}

export interface SearchResultItem {
  document_id: string;
  invoice_id: string | null;
  filename: string;
  file_type: string;
  status: string;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  total: number | null;
  currency: string | null;
  validation_status: string | null;
  needs_review: boolean;
  score: number;
  match_type: string;
  snippet: string;
}

export interface SearchResponse {
  query: string | null;
  mode: string;
  total_results: number;
  results: SearchResultItem[];
}

export interface CrossVerifyDiscrepancy {
  field: string;
  source_value: unknown;
  target_value: unknown;
  difference: number | null;
  severity: string;
}

export interface CrossVerifyItem {
  invoice_number: string | null;
  status: "matched" | "mismatch" | "missing_in_target" | "missing_in_source" | string;
  match_method: string;
  source_invoice_id: string | null;
  source_document_id: string | null;
  source_filename: string | null;
  target_invoice_id: string | null;
  target_document_id: string | null;
  target_filename: string | null;
  discrepancies: CrossVerifyDiscrepancy[];
}

export interface CrossVerifyReport {
  id: string;
  mode: string;
  source_document_ids: string[];
  target_document_ids: string[];
  total_source_invoices: number;
  total_target_invoices: number;
  matched_count: number;
  mismatch_count: number;
  missing_in_target_count: number;
  missing_in_source_count: number;
  match_rate: number;
  items: CrossVerifyItem[];
  created_at: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_V1}${path}`, init);
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      // ignore json parse failure
    }
    throw new Error(detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const api = {
  getHealth: () => request<HealthInfo>("/health"),
  getStats: () => request<SystemStats>("/stats"),
  listDocuments: (params?: { status?: string; file_type?: string }) => {
    const sp = new URLSearchParams();
    if (params?.status) sp.set("status", params.status);
    if (params?.file_type) sp.set("file_type", params.file_type);
    const qs = sp.toString();
    return request<DocumentSummary[]>(`/documents${qs ? `?${qs}` : ""}`);
  },
  getDocument: (id: string) => request<DocumentDetail>(`/documents/${id}`),
  uploadDocuments: async (files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f));
    return request<{
      uploaded_count: number;
      rejected_count: number;
      items: Array<{ document_id: string | null; filename: string; status: string; message: string }>;
    }>("/documents/upload", {
      method: "POST",
      body: form,
    });
  },
  reprocessDocument: (id: string) =>
    request(`/documents/${id}/reprocess`, { method: "POST" }),
  reprocessAllFailed: () =>
    request<{ requeued_count: number; document_ids: string[] }>("/documents/reprocess-failed", {
      method: "POST",
    }),
  deleteDocument: (id: string) =>
    request<void>(`/documents/${id}`, { method: "DELETE" }),
  correctInvoice: (
    invoiceId: string,
    payload: {
      invoice_number?: string | null;
      invoice_date?: string | null;
      supplier_name?: string | null;
      customer_name?: string | null;
      subtotal?: number | null;
      tax?: number | null;
      total?: number | null;
      currency?: string | null;
      line_items?: LineItem[];
      corrected_by?: string;
      reason?: string;
    }
  ) =>
    request<ExtractedInvoice>(`/invoices/${invoiceId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  search: (params: Record<string, string | number | boolean | undefined>) => {
    const sp = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== "" && v !== null) sp.set(k, String(v));
    });
    return request<SearchResponse>(`/search?${sp.toString()}`);
  },
  runCrossVerify: (payload: {
    mode: string;
    source_document_ids?: string[];
    target_document_ids?: string[];
    tolerance?: number;
  }) =>
    request<CrossVerifyReport>("/cross-verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  listCrossVerifyReports: () => request<CrossVerifyReport[]>("/cross-verify"),
};
