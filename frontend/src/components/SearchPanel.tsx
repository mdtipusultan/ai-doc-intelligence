"use client";

import { useState } from "react";
import { Search, Sparkles } from "lucide-react";
import { api, type SearchResultItem } from "@/lib/api";

interface Props {
  onOpenDocument: (documentId: string) => void;
}

export function SearchPanel({ onOpenDocument }: Props) {
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<"hybrid" | "keyword" | "semantic">("hybrid");
  const [currency, setCurrency] = useState("");
  const [needsReview, setNeedsReview] = useState<string>("");
  const [minTotal, setMinTotal] = useState("");
  const [maxTotal, setMaxTotal] = useState("");
  const [results, setResults] = useState<SearchResultItem[]>([]);
  const [searched, setSearched] = useState(false);
  const [loading, setLoading] = useState(false);

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    try {
      const res = await api.search({
        q: query || undefined,
        mode,
        currency: currency || undefined,
        needs_review: needsReview === "" ? undefined : needsReview === "true",
        min_total: minTotal ? Number(minTotal) : undefined,
        max_total: maxTotal ? Number(maxTotal) : undefined,
      });
      setResults(res.results);
      setSearched(true);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-4">
      <form
        onSubmit={handleSearch}
        className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3"
      >
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search invoices by keyword, vendor, invoice #, or natural language (e.g. 'healthcare vendor medical supplies')"
              className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none"
            />
          </div>
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as "hybrid" | "keyword" | "semantic")}
            className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-700"
          >
            <option value="hybrid">Hybrid (Keyword + Semantic)</option>
            <option value="keyword">Keyword Only</option>
            <option value="semantic">Semantic Vector Only</option>
          </select>
          <button
            type="submit"
            disabled={loading}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-4 py-2 text-sm font-semibold text-white hover:bg-brand-700"
          >
            <Sparkles className="h-4 w-4" />
            {loading ? "Searching…" : "Search"}
          </button>
        </div>

        <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
          <input
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
            placeholder="Currency (e.g. USD)"
            className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
          />
          <select
            value={needsReview}
            onChange={(e) => setNeedsReview(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Any review status</option>
            <option value="true">Needs Review only</option>
            <option value="false">Validated only</option>
          </select>
          <input
            type="number"
            step="any"
            value={minTotal}
            onChange={(e) => setMinTotal(e.target.value)}
            placeholder="Min Total"
            className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
          />
          <input
            type="number"
            step="any"
            value={maxTotal}
            onChange={(e) => setMaxTotal(e.target.value)}
            placeholder="Max Total"
            className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs"
          />
        </div>
      </form>

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-200 px-4 py-3 text-sm font-semibold text-slate-800">
          Search Results ({results.length})
        </div>
        <div className="divide-y divide-slate-100">
          {!searched ? (
            <div className="p-8 text-center text-sm text-slate-500">
              Run a keyword, semantic, or hybrid query above to search across all processed documents.
            </div>
          ) : results.length === 0 ? (
            <div className="p-8 text-center text-sm text-slate-500">
              No matching documents or invoices found.
            </div>
          ) : (
            results.map((r, i) => (
              <div
                key={`${r.document_id}-${r.invoice_id || i}`}
                onClick={() => onOpenDocument(r.document_id)}
                className="cursor-pointer px-4 py-3 hover:bg-slate-50"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-semibold text-slate-900">
                      {r.invoice_number || r.filename}
                    </span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                      {r.filename}
                    </span>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    {r.total !== null && (
                      <span className="font-mono font-semibold text-slate-900">
                        {r.currency || ""} {r.total.toFixed(2)}
                      </span>
                    )}
                    <span className="rounded-full bg-teal-50 px-2 py-0.5 text-[11px] font-medium text-teal-700">
                      {r.match_type} • {r.score.toFixed(2)}
                    </span>
                  </div>
                </div>
                <div className="mt-1 text-xs text-slate-600">
                  Supplier: <strong>{r.supplier_name || "—"}</strong> • Customer:{" "}
                  <strong>{r.customer_name || "—"}</strong> • Date: {r.invoice_date || "—"}
                </div>
                {r.snippet && (
                  <p className="mt-1 line-clamp-2 text-xs text-slate-500">{r.snippet}</p>
                )}
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
