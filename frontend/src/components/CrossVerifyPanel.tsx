"use client";

import { useState } from "react";
import { GitCompareArrows, CheckCircle2, AlertTriangle } from "lucide-react";
import { api, type CrossVerifyReport } from "@/lib/api";

export function CrossVerifyPanel() {
  const [mode, setMode] = useState<"pdf_vs_excel" | "pdf_vs_pdf">("pdf_vs_excel");
  const [tolerance, setTolerance] = useState("0.02");
  const [report, setReport] = useState<CrossVerifyReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleRun() {
    setLoading(true);
    setError(null);
    try {
      const rep = await api.runCrossVerify({
        mode,
        tolerance: Number(tolerance) || 0.02,
      });
      setReport(rep);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Cross-verification failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            PDF ↔ Excel &amp; PDF ↔ PDF Cross-Verification
          </h2>
          <p className="text-xs text-slate-500">
            Reconcile extracted invoice numbers, totals, taxes, dates, and suppliers across uploaded PDFs and Excel/CSV ledgers.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as "pdf_vs_excel" | "pdf_vs_pdf")}
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700"
          >
            <option value="pdf_vs_excel">PDF / Images vs Excel / CSV Ledger</option>
            <option value="pdf_vs_pdf">PDF vs PDF Cross-Check</option>
          </select>
          <input
            type="number"
            step="0.01"
            value={tolerance}
            onChange={(e) => setTolerance(e.target.value)}
            className="w-24 rounded-lg border border-slate-200 px-2.5 py-2 text-xs"
            title="Numeric rounding tolerance"
          />
          <button
            onClick={handleRun}
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-700"
          >
            <GitCompareArrows className="h-4 w-4" />
            {loading ? "Verifying…" : "Run Cross-Verification"}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800">
          {error}
        </div>
      )}

      {report && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-xs text-slate-500">Match Rate</div>
              <div className="mt-1 text-xl font-bold text-brand-700">
                {(report.match_rate * 100).toFixed(1)}%
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-xs text-slate-500">Matched</div>
              <div className="mt-1 text-xl font-bold text-emerald-700">{report.matched_count}</div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-xs text-slate-500">Mismatches</div>
              <div className="mt-1 text-xl font-bold text-rose-700">{report.mismatch_count}</div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-xs text-slate-500">Missing in Target</div>
              <div className="mt-1 text-xl font-bold text-amber-700">
                {report.missing_in_target_count}
              </div>
            </div>
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-xs text-slate-500">Missing in Source</div>
              <div className="mt-1 text-xl font-bold text-amber-700">
                {report.missing_in_source_count}
              </div>
            </div>
          </div>

          <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 font-semibold">Invoice #</th>
                  <th className="px-4 py-2.5 font-semibold">Status</th>
                  <th className="px-4 py-2.5 font-semibold">Source File</th>
                  <th className="px-4 py-2.5 font-semibold">Target File</th>
                  <th className="px-4 py-2.5 font-semibold">Discrepancies</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {report.items.map((item, idx) => (
                  <tr key={idx}>
                    <td className="px-4 py-2.5 font-mono font-semibold text-slate-900">
                      {item.invoice_number || "—"}
                    </td>
                    <td className="px-4 py-2.5">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          item.status === "matched"
                            ? "bg-emerald-100 text-emerald-800"
                            : item.status === "mismatch"
                            ? "bg-rose-100 text-rose-800"
                            : "bg-amber-100 text-amber-800"
                        }`}
                      >
                        {item.status === "matched" ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <AlertTriangle className="h-3 w-3" />
                        )}
                        {item.status.replaceAll("_", " ")}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{item.source_filename || "—"}</td>
                    <td className="px-4 py-2.5 text-slate-600">{item.target_filename || "—"}</td>
                    <td className="px-4 py-2.5">
                      {item.discrepancies.length === 0 ? (
                        <span className="text-slate-400">None</span>
                      ) : (
                        <ul className="space-y-1">
                          {item.discrepancies.map((d, di) => (
                            <li key={di} className="text-rose-700">
                              <strong>{d.field}</strong>: {String(d.source_value)} vs{" "}
                              {String(d.target_value)}
                              {d.difference !== null && ` (Δ ${d.difference > 0 ? "+" : ""}${d.difference})`}
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
