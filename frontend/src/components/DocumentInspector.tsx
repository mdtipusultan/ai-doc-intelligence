"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileCode2,
  History,
  Save,
  XCircle,
} from "lucide-react";
import { api, type DocumentDetail, type ExtractedInvoice } from "@/lib/api";

interface Props {
  document: DocumentDetail | null;
  onUpdated: () => void;
}

export function DocumentInspector({ document, onUpdated }: Props) {
  const [selectedInvIdx, setSelectedInvIdx] = useState(0);
  const [viewMode, setViewMode] = useState<"structured" | "text" | "history">("structured");
  const [form, setForm] = useState<Record<string, string>>({});
  const [correctedBy, setCorrectedBy] = useState("finance-reviewer");
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  const invoice: ExtractedInvoice | undefined = document?.invoices?.[selectedInvIdx];

  useEffect(() => {
    setSelectedInvIdx(0);
    setSaveMessage(null);
  }, [document?.id]);

  useEffect(() => {
    if (!invoice) return;
    setForm({
      invoice_number: invoice.invoice_number ?? "",
      invoice_date: invoice.invoice_date ?? "",
      supplier_name: invoice.supplier_name ?? "",
      customer_name: invoice.customer_name ?? "",
      subtotal: invoice.subtotal !== null ? String(invoice.subtotal) : "",
      tax: invoice.tax !== null ? String(invoice.tax) : "",
      total: invoice.total !== null ? String(invoice.total) : "",
      currency: invoice.currency ?? "",
    });
    setReason("");
    setSaveMessage(null);
  }, [invoice?.id, invoice?.validation_status, invoice?.is_manually_corrected, invoice?.total]);

  if (!document) {
    return (
      <div className="flex h-full min-h-[420px] items-center justify-center rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500 shadow-sm">
        Select a document from the processing queue to inspect extracted invoice fields, validation errors, OCR output, and audit history.
      </div>
    );
  }

  async function handleSaveCorrection(e: React.FormEvent) {
    e.preventDefault();
    if (!invoice) return;
    setSaving(true);
    setSaveMessage(null);
    try {
      const toNum = (v: string) => (v.trim() === "" ? null : Number(v));
      await api.correctInvoice(invoice.id, {
        invoice_number: form.invoice_number.trim() || null,
        invoice_date: form.invoice_date.trim() || null,
        supplier_name: form.supplier_name.trim() || null,
        customer_name: form.customer_name.trim() || null,
        subtotal: toNum(form.subtotal),
        tax: toNum(form.tax),
        total: toNum(form.total),
        currency: form.currency.trim().toUpperCase() || null,
        corrected_by: correctedBy.trim() || "reviewer",
        reason: reason.trim() || "Manual reviewer verification",
      });
      setSaveMessage("Saved manual corrections and re-validated invoice.");
      onUpdated();
    } catch (err) {
      setSaveMessage(err instanceof Error ? `Error: ${err.message}` : "Failed to save.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
        <div className="min-w-0">
          <h2 className="truncate text-base font-semibold text-slate-900">
            {document.original_filename}
          </h2>
          <p className="text-xs text-slate-500">
            {document.file_type.toUpperCase()} • {document.page_count} page(s) •{" "}
            {(document.file_size_bytes / 1024).toFixed(1)} KB
            {document.avg_ocr_confidence !== null &&
              ` • OCR Conf: ${(document.avg_ocr_confidence * 100).toFixed(1)}%`}
          </p>
        </div>

        <div className="flex items-center gap-1 rounded-lg bg-slate-100 p-1 text-xs font-medium">
          <button
            onClick={() => setViewMode("structured")}
            className={`rounded-md px-2.5 py-1 ${
              viewMode === "structured" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
            }`}
          >
            Extracted ({document.invoices.length})
          </button>
          <button
            onClick={() => setViewMode("text")}
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 ${
              viewMode === "text" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
            }`}
          >
            <FileCode2 className="h-3.5 w-3.5" /> Raw Text
          </button>
          <button
            onClick={() => setViewMode("history")}
            className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 ${
              viewMode === "history" ? "bg-white text-slate-900 shadow-sm" : "text-slate-600"
            }`}
          >
            <History className="h-3.5 w-3.5" /> Audit ({document.events.length})
          </button>
        </div>
      </div>

      {/* Document-level error / warnings */}
      {document.error_message && (
        <div className="mx-5 mt-4 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-800">
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Processing Failed</p>
            <p className="mt-0.5">{document.error_message}</p>
          </div>
        </div>
      )}

      {viewMode === "structured" && (
        <div className="p-5">
          {document.invoices.length === 0 ? (
            <p className="py-8 text-center text-sm text-slate-500">
              {document.status === "processing" || document.status === "queued"
                ? "Extraction in progress…"
                : "No structured invoice records extracted for this document."}
            </p>
          ) : (
            <div className="space-y-5">
              {/* Multi-invoice selector */}
              {document.invoices.length > 1 && (
                <div className="flex flex-wrap gap-1.5">
                  {document.invoices.map((inv, idx) => (
                    <button
                      key={inv.id}
                      onClick={() => setSelectedInvIdx(idx)}
                      className={`rounded-md border px-2.5 py-1 text-xs font-medium ${
                        idx === selectedInvIdx
                          ? "border-brand-600 bg-brand-50 text-brand-700"
                          : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      {inv.invoice_number || `Invoice #${idx + 1}`}{" "}
                      {inv.needs_review ? "⚠" : "✓"}
                    </button>
                  ))}
                </div>
              )}

              {invoice && (
                <>
                  {/* Validation Banner */}
                  <div
                    className={`rounded-lg border p-3.5 ${
                      invoice.validation_status === "valid"
                        ? "border-emerald-200 bg-emerald-50"
                        : invoice.validation_status === "needs_review"
                        ? "border-amber-200 bg-amber-50"
                        : "border-rose-200 bg-rose-50"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2 text-xs font-semibold">
                        {invoice.validation_status === "valid" ? (
                          <CheckCircle2 className="h-4 w-4 text-emerald-700" />
                        ) : (
                          <AlertTriangle className="h-4 w-4 text-amber-700" />
                        )}
                        <span className="uppercase tracking-wide">
                          Validation: {invoice.validation_status.replace("_", " ")}
                        </span>
                        {invoice.is_manually_corrected && (
                          <span className="rounded bg-white/80 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                            Manually Corrected
                          </span>
                        )}
                      </div>
                      <span className="text-[11px] text-slate-600">
                        Provider: {invoice.extraction_provider} • Pages:{" "}
                        {invoice.source_pages.join(", ") || "1"}
                      </span>
                    </div>

                    {invoice.validation_issues.length > 0 && (
                      <ul className="mt-2.5 space-y-1.5">
                        {invoice.validation_issues.map((iss, i) => (
                          <li
                            key={iss.id || i}
                            className="rounded bg-white/80 px-2.5 py-1.5 text-xs text-slate-800"
                          >
                            <span
                              className={`mr-2 inline-block rounded px-1.5 py-0.5 text-[10px] font-bold uppercase ${
                                iss.severity === "error"
                                  ? "bg-rose-100 text-rose-800"
                                  : "bg-amber-100 text-amber-800"
                              }`}
                            >
                              {iss.severity}
                            </span>
                            <span className="font-mono text-[11px] text-slate-500">
                              [{iss.code}]
                            </span>{" "}
                            {iss.message}
                            {iss.expected_value && (
                              <span className="ml-1 text-slate-500">
                                (Expected: {iss.expected_value}, Actual: {iss.actual_value})
                              </span>
                            )}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  {/* Editable Structured Fields Form */}
                  <form onSubmit={handleSaveCorrection} className="space-y-4">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                      {[
                        { key: "invoice_number", label: "Invoice Number", type: "text" },
                        { key: "invoice_date", label: "Invoice Date (YYYY-MM-DD)", type: "text" },
                        { key: "supplier_name", label: "Supplier Name", type: "text" },
                        { key: "customer_name", label: "Customer Name", type: "text" },
                        { key: "subtotal", label: "Subtotal", type: "number" },
                        { key: "tax", label: "Tax / VAT", type: "number" },
                        { key: "total", label: "Total Amount", type: "number" },
                        { key: "currency", label: "Currency (ISO 4217)", type: "text" },
                      ].map((f) => {
                        const isUncertain = invoice.uncertain_fields.includes(f.key);
                        const conf = invoice.field_confidences[f.key];
                        return (
                          <div key={f.key}>
                            <div className="mb-1 flex items-center justify-between">
                              <label className="text-xs font-medium text-slate-700">
                                {f.label}
                              </label>
                              {conf !== undefined && (
                                <span
                                  className={`text-[10px] font-medium ${
                                    isUncertain ? "text-amber-600" : "text-slate-400"
                                  }`}
                                >
                                  {isUncertain ? "Uncertain • " : ""}
                                  {Math.round(conf * 100)}%
                                </span>
                              )}
                            </div>
                            <input
                              type={f.type}
                              step="any"
                              value={form[f.key] ?? ""}
                              onChange={(e) =>
                                setForm((prev) => ({ ...prev, [f.key]: e.target.value }))
                              }
                              placeholder="null (not found)"
                              className={`w-full rounded-lg border px-3 py-1.5 text-sm text-slate-900 focus:border-brand-500 focus:outline-none ${
                                isUncertain
                                  ? "border-amber-300 bg-amber-50/40"
                                  : "border-slate-200 bg-white"
                              }`}
                            />
                          </div>
                        );
                      })}
                    </div>

                    {/* Line Items Table */}
                    <div>
                      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Line Items ({invoice.line_items.length})
                      </h3>
                      {invoice.line_items.length === 0 ? (
                        <p className="rounded-lg border border-dashed border-slate-200 p-3 text-xs text-slate-400">
                          No line items detected.
                        </p>
                      ) : (
                        <div className="overflow-x-auto rounded-lg border border-slate-200">
                          <table className="w-full text-left text-xs">
                            <thead className="bg-slate-50 text-slate-500">
                              <tr>
                                <th className="px-3 py-2 font-medium">Description</th>
                                <th className="px-3 py-2 font-medium text-right">Qty</th>
                                <th className="px-3 py-2 font-medium text-right">Unit Price</th>
                                <th className="px-3 py-2 font-medium text-right">Amount</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                              {invoice.line_items.map((li, idx) => (
                                <tr key={li.id || idx}>
                                  <td className="px-3 py-2 text-slate-800">
                                    {li.description ?? "—"}
                                  </td>
                                  <td className="px-3 py-2 text-right font-mono">
                                    {li.quantity ?? "—"}
                                  </td>
                                  <td className="px-3 py-2 text-right font-mono">
                                    {li.unit_price !== null ? li.unit_price.toFixed(2) : "—"}
                                  </td>
                                  <td className="px-3 py-2 text-right font-mono font-medium">
                                    {li.amount !== null ? li.amount.toFixed(2) : "—"}
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>

                    {/* Save Manual Correction Bar */}
                    <div className="flex flex-wrap items-end gap-2 rounded-lg bg-slate-50 p-3">
                      <div className="flex-1 min-w-[140px]">
                        <label className="block text-[11px] font-medium text-slate-600">
                          Reviewer
                        </label>
                        <input
                          value={correctedBy}
                          onChange={(e) => setCorrectedBy(e.target.value)}
                          className="mt-0.5 w-full rounded border border-slate-200 bg-white px-2 py-1 text-xs"
                        />
                      </div>
                      <div className="flex-[2] min-w-[180px]">
                        <label className="block text-[11px] font-medium text-slate-600">
                          Correction Note
                        </label>
                        <input
                          value={reason}
                          onChange={(e) => setReason(e.target.value)}
                          placeholder="e.g. Fixed OCR typo on invoice total"
                          className="mt-0.5 w-full rounded border border-slate-200 bg-white px-2 py-1 text-xs"
                        />
                      </div>
                      <button
                        type="submit"
                        disabled={saving}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
                      >
                        <Save className="h-3.5 w-3.5" />
                        {saving ? "Saving…" : "Save & Re-validate"}
                      </button>
                    </div>

                    {saveMessage && (
                      <p className="text-xs font-medium text-teal-700">{saveMessage}</p>
                    )}
                  </form>

                  {/* Correction History */}
                  {invoice.corrections.length > 0 && (
                    <div className="border-t border-slate-200 pt-3">
                      <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Manual Correction Trail
                      </h4>
                      <div className="space-y-1 text-xs text-slate-600">
                        {invoice.corrections.map((c) => (
                          <div key={c.id} className="rounded bg-slate-50 px-2.5 py-1.5">
                            <strong>{c.field_name}</strong>: <code>{c.old_value ?? "null"}</code> →{" "}
                            <code>{c.new_value ?? "null"}</code> by {c.corrected_by}
                            {c.reason ? ` (${c.reason})` : ""}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      )}

      {viewMode === "text" && (
        <div className="max-h-[580px] space-y-3 overflow-y-auto p-5">
          {document.pages.length === 0 ? (
            <pre className="whitespace-pre-wrap rounded-lg bg-slate-900 p-4 text-xs text-slate-100">
              {document.extracted_text || "No text extracted."}
            </pre>
          ) : (
            document.pages.map((p) => (
              <div key={p.page_number} className="rounded-lg border border-slate-200">
                <div className="flex items-center justify-between bg-slate-50 px-3 py-1.5 text-xs text-slate-600">
                  <span className="font-semibold">
                    Page {p.page_number}
                    {p.sheet_name ? ` — Sheet: ${p.sheet_name}` : ""}
                  </span>
                  <span>
                    {p.extraction_method}
                    {p.ocr_confidence !== null
                      ? ` • conf ${(p.ocr_confidence * 100).toFixed(1)}%`
                      : ""}
                  </span>
                </div>
                <pre className="max-h-64 overflow-y-auto whitespace-pre-wrap p-3 font-mono text-xs text-slate-800">
                  {p.text_content || "(empty)"}
                </pre>
              </div>
            ))
          )}
        </div>
      )}

      {viewMode === "history" && (
        <div className="max-h-[580px] space-y-2 overflow-y-auto p-5">
          {document.events.map((ev) => (
            <div
              key={ev.id}
              className="flex items-start gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs"
            >
              <Clock className="mt-0.5 h-3.5 w-3.5 shrink-0 text-slate-400" />
              <div className="flex-1">
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-slate-800">
                    {ev.stage} ({ev.status})
                  </span>
                  <span className="text-[11px] text-slate-400">
                    {new Date(ev.created_at).toLocaleString()}
                  </span>
                </div>
                <p className="mt-0.5 text-slate-600">{ev.message}</p>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
