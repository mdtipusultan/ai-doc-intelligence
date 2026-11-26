"use client";

import { useRef, useState } from "react";
import { UploadCloud, CheckCircle2, AlertCircle, Loader2 } from "lucide-react";
import { api } from "@/lib/api";

interface Props {
  onUploaded: (docIds: string[]) => void;
}

const ACCEPTED = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

export function UploadPanel({ onUploaded }: Props) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  async function handleFiles(fileList: FileList | null) {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    setUploading(true);
    setFeedback(null);
    try {
      const res = await api.uploadDocuments(files);
      const ids = res.items
        .map((i) => i.document_id)
        .filter((id): id is string => Boolean(id));
      const msg =
        res.rejected_count > 0
          ? `Queued ${res.uploaded_count} file(s); ${res.rejected_count} rejected (${res.items
              .filter((i) => i.status === "rejected")
              .map((i) => `${i.filename}: ${i.message}`)
              .join("; ")})`
          : `Successfully queued ${res.uploaded_count} document(s) for background OCR & AI extraction.`;
      setFeedback({ type: res.uploaded_count > 0 ? "success" : "error", text: msg });
      if (ids.length > 0) onUploaded(ids);
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Upload failed.",
      });
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          handleFiles(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-6 text-center transition ${
          dragging
            ? "border-brand-500 bg-brand-50"
            : "border-slate-300 bg-slate-50 hover:border-brand-500 hover:bg-brand-50/40"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPTED}
          className="hidden"
          onChange={(e) => handleFiles(e.target.files)}
        />
        {uploading ? (
          <Loader2 className="h-8 w-8 animate-spin text-brand-600" />
        ) : (
          <UploadCloud className="h-8 w-8 text-brand-600" />
        )}
        <p className="mt-2 text-sm font-semibold text-slate-800">
          {uploading ? "Uploading documents…" : "Drop invoices & spreadsheets here, or click to browse"}
        </p>
        <p className="mt-1 text-xs text-slate-500">
          Supports multi-file upload: PDF (digital &amp; scanned up to 1,000+ pages), JPG, PNG, TIFF, XLSX, XLS, CSV
        </p>
      </div>

      {feedback && (
        <div
          className={`mt-3 flex items-start gap-2 rounded-lg px-3 py-2 text-xs ${
            feedback.type === "success"
              ? "bg-emerald-50 text-emerald-800 border border-emerald-200"
              : "bg-rose-50 text-rose-800 border border-rose-200"
          }`}
        >
          {feedback.type === "success" ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}
    </div>
  );
}
