"use client";

import { Activity, AlertTriangle, CheckCircle2, Clock, FileStack, XCircle } from "lucide-react";
import type { HealthInfo, SystemStats } from "@/lib/api";

interface Props {
  stats: SystemStats | null;
  health: HealthInfo | null;
}

export function HeaderStats({ stats, health }: Props) {
  const cards = [
    {
      label: "Documents",
      value: stats?.total_documents ?? 0,
      sub: `${stats?.total_pages_processed ?? 0} pages/sheets`,
      icon: FileStack,
      tone: "text-slate-700 bg-slate-100",
    },
    {
      label: "Validated",
      value: stats?.valid_invoices ?? 0,
      sub: `of ${stats?.total_invoices ?? 0} invoices`,
      icon: CheckCircle2,
      tone: "text-emerald-700 bg-emerald-50",
    },
    {
      label: "Needs Review",
      value: stats?.needs_review_documents ?? 0,
      sub: `${stats?.flagged_invoices ?? 0} flagged invoices`,
      icon: AlertTriangle,
      tone: "text-amber-700 bg-amber-50",
    },
    {
      label: "Failed Jobs",
      value: stats?.failed_documents ?? 0,
      sub: `${stats?.processing_documents ?? 0} in progress`,
      icon: XCircle,
      tone: "text-rose-700 bg-rose-50",
    },
    {
      label: "Avg Latency",
      value: stats?.avg_processing_time_ms ? `${Math.round(stats.avg_processing_time_ms)} ms` : "—",
      sub: health ? `${health.llm_provider} • ${health.ocr_engines[0] || "ocr"}` : "connecting…",
      icon: Clock,
      tone: "text-teal-700 bg-teal-50",
    },
  ];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            AI Document Intelligence
          </h1>
          <p className="text-sm text-slate-500">
            Automated multi-format OCR, structured extraction, validation &amp; PDF/Excel cross-verification
          </p>
        </div>
        <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-white px-3.5 py-1.5 text-xs font-medium text-slate-600 shadow-sm">
          <Activity
            className={`h-3.5 w-3.5 ${health?.status === "ok" ? "text-emerald-500" : "text-amber-500"}`}
          />
          {health ? (
            <span>
              API Online • DB: <strong>{health.database_dialect}</strong> • Worker:{" "}
              <strong>{health.worker_mode}</strong>
            </span>
          ) : (
            <span>Connecting to backend…</span>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {cards.map((c) => {
          const Icon = c.icon;
          return (
            <div
              key={c.label}
              className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium uppercase tracking-wide text-slate-500">
                  {c.label}
                </span>
                <span className={`rounded-lg p-1.5 ${c.tone}`}>
                  <Icon className="h-4 w-4" />
                </span>
              </div>
              <div className="mt-2 text-2xl font-bold text-slate-900">{c.value}</div>
              <div className="mt-0.5 text-xs text-slate-500">{c.sub}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
