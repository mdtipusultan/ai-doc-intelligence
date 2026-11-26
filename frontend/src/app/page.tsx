"use client";

import { useCallback, useEffect, useState } from "react";
import { FileCheck2, GitCompareArrows, Search } from "lucide-react";
import {
  api,
  type DocumentDetail,
  type DocumentSummary,
  type HealthInfo,
  type SystemStats,
} from "@/lib/api";
import { HeaderStats } from "@/components/HeaderStats";
import { UploadPanel } from "@/components/UploadPanel";
import { DocumentList } from "@/components/DocumentList";
import { DocumentInspector } from "@/components/DocumentInspector";
import { SearchPanel } from "@/components/SearchPanel";
import { CrossVerifyPanel } from "@/components/CrossVerifyPanel";

export default function DashboardPage() {
  const [tab, setTab] = useState<"documents" | "search" | "crossverify">("documents");
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [stats, setStats] = useState<SystemStats | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [statusFilter, setStatusFilter] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedDoc, setSelectedDoc] = useState<DocumentDetail | null>(null);

  const refreshAll = useCallback(async () => {
    try {
      const [h, s, docs] = await Promise.all([
        api.getHealth(),
        api.getStats(),
        api.listDocuments(statusFilter ? { status: statusFilter } : undefined),
      ]);
      setHealth(h);
      setStats(s);
      setDocuments(docs);
    } catch {
      // keep existing UI state if backend momentarily restarting
    }
  }, [statusFilter]);

  const refreshSelected = useCallback(async (id: string | null) => {
    if (!id) {
      setSelectedDoc(null);
      return;
    }
    try {
      const detail = await api.getDocument(id);
      setSelectedDoc(detail);
    } catch {
      setSelectedDoc(null);
    }
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    refreshSelected(selectedId);
  }, [selectedId, refreshSelected]);

  // Poll automatically while any document is queued or processing
  useEffect(() => {
    const hasActive = documents.some(
      (d) => d.status === "queued" || d.status === "processing"
    );
    if (!hasActive) return;
    const timer = setInterval(() => {
      refreshAll();
      if (selectedId) refreshSelected(selectedId);
    }, 1500);
    return () => clearInterval(timer);
  }, [documents, selectedId, refreshAll, refreshSelected]);

  async function handleReprocess(id: string) {
    await api.reprocessDocument(id);
    await refreshAll();
    if (selectedId === id) await refreshSelected(id);
  }

  async function handleReprocessAllFailed() {
    await api.reprocessAllFailed();
    await refreshAll();
  }

  async function handleDelete(id: string) {
    await api.deleteDocument(id);
    if (selectedId === id) {
      setSelectedId(null);
      setSelectedDoc(null);
    }
    await refreshAll();
  }

  return (
    <main className="mx-auto max-w-7xl px-4 py-6 sm:px-6 lg:px-8 space-y-6">
      <HeaderStats stats={stats} health={health} />

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {[
          { id: "documents", label: "Documents & Review", icon: FileCheck2 },
          { id: "search", label: "Keyword & Semantic Search", icon: Search },
          { id: "crossverify", label: "PDF / Excel Cross-Verification", icon: GitCompareArrows },
        ].map((t) => {
          const Icon = t.icon;
          const active = tab === t.id;
          return (
            <button
              key={t.id}
              onClick={() => setTab(t.id as typeof tab)}
              className={`inline-flex items-center gap-2 rounded-lg px-4 py-2 text-sm font-semibold transition ${
                active
                  ? "bg-brand-600 text-white shadow-sm"
                  : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-50"
              }`}
            >
              <Icon className="h-4 w-4" />
              {t.label}
            </button>
          );
        })}
      </div>

      {tab === "documents" && (
        <div className="space-y-5">
          <UploadPanel
            onUploaded={(ids) => {
              refreshAll();
              if (ids[0]) setSelectedId(ids[0]);
            }}
          />

          <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
            <div className="lg:col-span-5">
              <DocumentList
                documents={documents}
                selectedId={selectedId}
                statusFilter={statusFilter}
                onStatusFilterChange={setStatusFilter}
                onSelect={(id) => setSelectedId(id)}
                onReprocess={handleReprocess}
                onReprocessAllFailed={handleReprocessAllFailed}
                onDelete={handleDelete}
              />
            </div>
            <div className="lg:col-span-7">
              <DocumentInspector
                document={selectedDoc}
                onUpdated={() => {
                  refreshAll();
                  refreshSelected(selectedId);
                }}
              />
            </div>
          </div>
        </div>
      )}

      {tab === "search" && (
        <SearchPanel
          onOpenDocument={(docId) => {
            setSelectedId(docId);
            setTab("documents");
          }}
        />
      )}

      {tab === "crossverify" && <CrossVerifyPanel />}
    </main>
  );
}
