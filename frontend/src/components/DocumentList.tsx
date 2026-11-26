"use client";

import {
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  RefreshCw,
  Trash2,
} from "lucide-react";
import type { DocumentSummary } from "@/lib/api";

interface Props {
  documents: DocumentSummary[];
  selectedId: string | null;
  statusFilter: string;
  onStatusFilterChange: (s: string) => void;
  onSelect: (id: string) => void;
  onReprocess: (id: string) => void;
  onReprocessAllFailed: () => void;
  onDelete: (id: string) => void;
}

const STATUS_BADGE: Record<string, string> = {
  completed: "bg-emerald-100 text-emerald-800",
  needs_review: "bg-amber-100 text-amber-800",
  processing: "bg-sky-100 text-sky-800",
  queued: "bg-slate-100 text-slate-700",
  failed: "bg-rose-100 text-rose-800",
};

function FileIcon({ type }: { type: string }) {
  if (type === "spreadsheet" || type === "csv") {
    return <FileSpreadsheet className="h-4 w-4 text-emerald-600" />;
  }
  if (type === "image") {
    return <ImageIcon className="h-4 w-4 text-indigo-600" />;
  }
  return <FileText className="h-4 w-4 text-rose-600" />;
}

export function DocumentList({
  documents,
  selectedId,
  statusFilter,
  onStatusFilterChange,
  onSelect,
  onReprocess,
  onReprocessAllFailed,
  onDelete,
}: Props) {
  const hasFailed = documents.some((d) => d.status === "failed");

  return (
    <div className="flex flex-col rounded-xl border border-slate-200 bg-white shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold text-slate-900">Processing Queue</h2>
          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600">
            {documents.length}
          </span>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={statusFilter}
            onChange={(e) => onStatusFilterChange(e.target.value)}
            className="rounded-md border border-slate-200 bg-white px-2 py-1 text-xs text-slate-700"
          >
            <option value="">All statuses</option>
            <option value="completed">Completed</option>
            <option value="needs_review">Needs Review</option>
            <option value="processing">Processing</option>
            <option value="failed">Failed</option>
          </select>
          {hasFailed && (
            <button
              onClick={onReprocessAllFailed}
              className="inline-flex items-center gap-1 rounded-md bg-rose-50 px-2 py-1 text-xs font-medium text-rose-700 hover:bg-rose-100"
              title="Reprocess all failed documents"
            >
              <RefreshCw className="h-3 w-3" /> Retry Failed
            </button>
          )}
        </div>
      </div>

      <div className="max-h-[640px] divide-y divide-slate-100 overflow-y-auto">
        {documents.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500">
            No documents uploaded yet. Drop PDF, image, Excel, or CSV files above to start.
          </div>
        ) : (
          documents.map((doc) => {
            const active = doc.id === selectedId;
            return (
              <div
                key={doc.id}
                onClick={() => onSelect(doc.id)}
                className={`cursor-pointer px-4 py-3 transition ${
                  active ? "bg-brand-50/70" : "hover:bg-slate-50"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-2">
                    <FileIcon type={doc.file_type} />
                    <span className="truncate text-sm font-medium text-slate-900">
                      {doc.original_filename}
                    </span>
                  </div>
                  <span
                    className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      STATUS_BADGE[doc.status] || "bg-slate-100 text-slate-700"
                    }`}
                  >
                    {doc.status.replace("_", " ")}
                  </span>
                </div>

                {(doc.status === "queued" || doc.status === "processing") && (
                  <div className="mt-2">
                    <div className="flex justify-between text-[11px] text-slate-500">
                      <span className="truncate">{doc.current_stage}</span>
                      <span>{doc.progress_pct}%</span>
                    </div>
                    <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-200">
                      <div
                        className="h-full rounded-full bg-brand-500 transition-all"
                        style={{ width: `${Math.max(5, doc.progress_pct)}%` }}
                      />
                    </div>
                  </div>
                )}

                <div className="mt-2 flex items-center justify-between text-xs text-slate-500">
                  <div className="flex flex-wrap items-center gap-2">
                    <span>{doc.page_count} pg</span>
                    <span>•</span>
                    <span>{doc.invoice_count} inv</span>
                    {doc.error_count > 0 && (
                      <>
                        <span>•</span>
                        <span className="font-medium text-rose-600">{doc.error_count} err</span>
                      </>
                    )}
                    {doc.processing_time_ms !== null && (
                      <>
                        <span>•</span>
                        <span>{doc.processing_time_ms}ms</span>
                      </>
                    )}
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        onReprocess(doc.id);
                      }}
                      className="rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                      title="Reprocess document"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                    </button>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        onDelete(doc.id);
                      }}
                      className="rounded p-1 text-slate-400 hover:bg-rose-100 hover:text-rose-700"
                      title="Delete document"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                </div>

                {doc.error_message && (
                  <p className="mt-1.5 truncate rounded bg-rose-50 px-2 py-1 text-[11px] text-rose-700">
                    {doc.error_message}
                  </p>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
