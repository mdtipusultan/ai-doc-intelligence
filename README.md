# AI-Powered Document Intelligence System

A production-ready document intelligence platform that automates multi-format financial document ingestion (**PDF, JPG, PNG, TIFF, XLSX, XLS, CSV**), image enhancement & OCR, AI-powered structured JSON extraction with anti-hallucination verification, financial rule validation, **PDF ↔ PDF and PDF ↔ Excel cross-verification**, hybrid keyword + semantic vector search, and human-in-the-loop review via a Next.js web interface.

---

## Key Capabilities

| Area | Implemented Features |
| --- | --- |
| **Document Processing & OCR** | Digital PDFs (`PyMuPDF`), **1,000+ page streaming batch PDF processing**, automatic per-page OCR fallback for scanned PDFs, JPG/PNG/multi-page TIFF, multi-sheet XLSX, legacy XLS, delimiter/encoding-resilient CSV, quality-aware preprocessing (upscale, skew estimation/deskew, median denoise, contrast normalization, Otsu adaptive binarization retry), and graceful handling of corrupted/encrypted/empty files. |
| **AI Information Extraction** | Pluggable providers (**Google Gemini, OpenAI, local Ollama, and deterministic offline fallback**). Extracts `invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency`, and `line_items` into validated JSON with field confidences, multi-invoice PDF segmentation, and a post-LLM **anti-hallucination groundedness guard** (`verify_groundedness`) that nulls ungrounded values instead of fabricating data. |
| **Validation & Cross-Verification** | Detects missing required fields, invalid dates/currencies, negative amounts, line-item math errors (`qty × unit_price != amount`), subtotal/line-item mismatches, `subtotal + tax != total` discrepancies, exact & near-duplicate invoices, and low-OCR-confidence pages. Dedicated **PDF ↔ Excel/CSV** and **PDF ↔ PDF** cross-verification engine with exact + fuzzy OCR-typo matching. |
| **Backend API & Async Workers** | FastAPI REST API (`/api/v1`) with multi-file upload, live processing progress, structured results, manual corrections with full audit trail & instant re-validation, single & bulk failed-job reprocessing, Celery + Redis worker queue (plus zero-config in-process worker fallback), rate limiting, API-key support, and defensive security headers. |
| **Database & Hybrid Search** | Normalized SQLAlchemy 2.0 schema targeting **PostgreSQL 16 + `pgvector`** (Docker Compose) with seamless SQLite local-dev fallback. Supports structured filtering, full-text keyword search, 384-dim semantic vector search, and **Hybrid Reciprocal Rank Fusion (RRF)**. |
| **Frontend Dashboard** | Next.js 15 + React 19 + TypeScript + Tailwind CSS dashboard featuring multi-file drag-and-drop upload, live polling progress bars, side-by-side extracted invoice editor with validation alerts & audit timeline, hybrid search interface, and PDF/Excel cross-verification report viewer. |

---

## Documentation & Deliverables

- **Architecture Diagram & Database Schema**: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- **Evaluation Report (Measured Metrics)**: [`evaluation/results/evaluation_report.md`](evaluation/results/evaluation_report.md) ([raw JSON](evaluation/results/metrics.json))
- **Automated Test Results**: [`docs/TEST_RESULTS.txt`](docs/TEST_RESULTS.txt)
- **AI Prompts & AI-Assisted Disclosure**: [`docs/AI_PROMPTS_AND_DISCLOSURE.md`](docs/AI_PROMPTS_AND_DISCLOSURE.md)
- **Walkthrough Recording Script & Checklist**: [`docs/WALKTHROUGH_GUIDE.md`](docs/WALKTHROUGH_GUIDE.md)
- **Ready-to-Upload Demo Files**: [`sample_data/`](sample_data/)

---

## Quick Start

### Option A — Full Production Stack (Docker Compose: PostgreSQL + pgvector + Redis + Celery + FastAPI + Next.js)

```bash
cp .env.example .env
# Optional: set GEMINI_API_KEY or OPENAI_API_KEY in .env (works out of the box even without API keys!)
docker compose up --build
```

- **Web UI**: `http://localhost:3000`
- **Backend API**: `http://localhost:8000`
- **Interactive OpenAPI / Swagger Docs**: `http://localhost:8000/docs`

### Option B — Local Development (No Docker Required)

```bash
# 1. Backend setup & run (SQLite + in-process async worker + RapidOCR ONNX)
make setup-backend
make run-backend

# 2. Frontend setup & run (in a second terminal)
make setup-frontend
make run-frontend
```

---

## REST API Overview (`/api/v1`)

| Method & Endpoint | Description |
| --- | --- |
| `GET /api/v1/health` | Service health, DB dialect, OCR engines, active LLM provider |
| `GET /api/v1/stats` | Dashboard KPIs (document counts, validation stats, avg latency, pages processed) |
| `POST /api/v1/documents/upload` | Multi-file upload (PDF, JPG, PNG, TIFF, XLSX, XLS, CSV) with background job dispatch |
| `GET /api/v1/documents` | List documents with status / file_type / needs_review filters |
| `GET /api/v1/documents/{id}` | Full detail: metadata, pages, extracted invoices, validation issues, audit events |
| `GET /api/v1/documents/{id}/status` | Lightweight progress & stage polling endpoint |
| `GET /api/v1/documents/{id}/results` | Structured extracted JSON output |
| `PATCH /api/v1/invoices/{invoice_id}` | Apply manual corrections with audit history & automatic re-validation |
| `POST /api/v1/documents/{id}/reprocess` | Requeue a document for reprocessing (increments `retry_count`) |
| `POST /api/v1/documents/reprocess-failed` | Bulk reprocess all failed jobs |
| `GET /api/v1/search` | Keyword, semantic, or hybrid search (`mode=hybrid\|keyword\|semantic`) + filters |
| `POST /api/v1/cross-verify` | Run PDF↔Excel/CSV, PDF↔PDF, or custom document-set cross-verification |
| `GET /api/v1/cross-verify` | List stored cross-verification reports |

---

## Measured Test & Benchmark Summary

### Automated Tests (`make test`)
- **22 / 22 pytest tests passing** (`5.11s` total runtime) covering digital & scanned PDFs, 120-page streaming PDF batching, JPG/PNG/multi-page TIFF, multi-sheet XLSX, legacy XLS, semicolon CSV, 6 corrupted file types, degraded image preprocessing & RapidOCR, anti-hallucination groundedness checks, financial validation rules, PDF↔Excel & PDF↔PDF cross-verification, and end-to-end API flows.

### Labeled Dataset Evaluation (`make eval`)
| Metric | Measured Value |
| --- | --- |
| **Overall Field Extraction Accuracy** | **100.00%** (320 / 320 field instances across 32 valid docs) |
| **Anti-Hallucination Accuracy (`null` on missing fields)** | **100.00%** |
| **Valid Document Success / Failure Rate** | **100.00% / 0.00%** |
| **Corrupted File Graceful Rejection Rate** | **100.00%** (6 / 6 corrupted files quarantined in `0.3 ms` avg) |
| **Validation Anomaly Detection Rate** | **100.00%** (4 / 4 anomalies caught) |
| **PDF ↔ Excel Cross-Verification** | **PASS** (3/3 exact matches, 1/1 deliberate \$50 mismatch flagged) |
| **Latency (Avg / P50 / P95)** | **457.0 ms / 7.4 ms / 1,527.7 ms** |
| **1,000-Page PDF Stress Benchmark** | **1,000 pages → 1,000 invoices in 0.79s (1,258.5 pages/sec, 3.10 MB peak Python heap)** |

See [`evaluation/results/evaluation_report.md`](evaluation/results/evaluation_report.md) for per-field Precision/Recall/F1 and per-category latency breakdowns.
