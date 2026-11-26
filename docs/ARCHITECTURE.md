# System Architecture & Database Schema

## 1. High-Level Architecture

The **AI-Powered Document Intelligence System** decouples fast HTTP request handling from CPU/IO-intensive OCR and LLM operations using an asynchronous background worker architecture, streaming PDF batching (designed for 1,000+ page documents), and hybrid relational + vector storage.

```mermaid
flowchart LR
    U["User / Operations Team"] -->|Drag & Drop / Review / Search| FE["Next.js 15 Frontend (React + TypeScript)"]
    FE -->|REST JSON + Multipart Upload| API["FastAPI Backend API (/api/v1)"]
    API -->|Sanitized Binary Storage| FS["Object / File Storage (SHA-256 + Magic-Byte Check)"]
    API -->|Enqueue Job ID| Q["Redis Broker / Celery Queue (or In-Process Worker Pool)"]
    Q --> W["Async Processing Worker"]

    subgraph Pipeline["Document Intelligence Pipeline"]
        W --> ING["Multi-Format Ingestion (PyMuPDF Streaming / PIL / Pandas)"]
        ING -->|Scanned PDF / Image| PRE["Image Preprocessing (Deskew, Denoise, Contrast, Otsu)"]
        PRE --> OCR["Pluggable OCR (RapidOCR ONNX / Tesseract)"]
        ING -->|Digital PDF / Excel / CSV| EXT
        OCR --> EXT["AI Extraction (Gemini / OpenAI / Ollama / Heuristic + Anti-Hallucination Guard)"]
        EXT --> VAL["Validation Engine (Required Fields, Math Reconciliation, Duplicate Check)"]
        VAL --> EMB["Embedding Generator (384d Vectors)"]
    end

    EMB --> DB[("PostgreSQL 16 + pgvector (or SQLite Local Dev)")]
    API -->|Keyword + Vector + Hybrid RRF Search| DB
    API -->|PDF↔PDF & PDF↔Excel Reconciliation| CV["Cross-Verification Engine"]
    CV --> DB
```

---

## 2. Scaling to 1,000+ Page PDFs & High Throughput

| Challenge | Architectural Solution |
| --- | --- |
| **Memory spikes on 1,000-page PDFs** | `DocumentIngestor._ingest_pdf()` streams pages in bounded batches (`PDF_STREAM_BATCH_SIZE=25`), releasing pixmaps after each batch and reporting incremental `%` progress to the database. |
| **Mixed digital + scanned pages** | Per-page adaptive routing: pages with `>= 40` selectable text characters use fast native PyMuPDF extraction; only sparse/image pages trigger rasterization and parallel `ThreadPoolExecutor` OCR. |
| **Multiple invoices in a single archive PDF** | `segment_pages_into_invoices()` detects invoice-number boundaries across pages, emitting one structured invoice record per logical invoice with `source_pages` provenance. |
| **Poor-quality scans** | `assess_image_quality()` measures brightness, contrast std, Laplacian sharpness, and projection-profile skew; `preprocess_for_ocr()` upscales, deskews, denoises, sharpens, and triggers an automatic Otsu binarization retry if OCR confidence drops below `0.72`. |
| **LLM Hallucination Risk** | Strict `temperature=0.0` JSON-mode system prompt forbidding value fabrication, paired with deterministic post-LLM `verify_groundedness()` that nulls any extracted invoice number or monetary total not grounded in the source text. |
| **Worker Resilience** | Corrupted, encrypted, truncated, or 0-byte files raise `DocumentCorruptionError`, are quarantined as `failed` with exact error diagnostics, and can be selectively or bulk-reprocessed (`POST /api/v1/documents/reprocess-failed`). |

---

## 3. Relational & Vector Database Schema

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOCUMENT_PAGES : contains
    DOCUMENTS ||--o{ EXTRACTED_INVOICES : yields
    DOCUMENTS ||--o{ PROCESSING_EVENTS : logs
    EXTRACTED_INVOICES ||--o{ INVOICE_LINE_ITEMS : has
    EXTRACTED_INVOICES ||--o{ VALIDATION_ISSUES : flags
    EXTRACTED_INVOICES ||--o{ MANUAL_CORRECTIONS : audits

    DOCUMENTS {
        uuid id PK
        string original_filename
        string safe_filename
        string storage_path
        string file_type
        string mime_type
        int file_size_bytes
        string sha256
        string status
        int progress_pct
        string current_stage
        int page_count
        float avg_ocr_confidence
        text extracted_text
        json metadata_json
        json warnings_json
        json embedding_json
        text error_message
        int retry_count
        int processing_time_ms
        datetime created_at
        datetime updated_at
    }

    DOCUMENT_PAGES {
        uuid id PK
        uuid document_id FK
        int page_number
        string extraction_method
        string sheet_name
        float ocr_confidence
        text text_content
        json warnings_json
    }

    EXTRACTED_INVOICES {
        uuid id PK
        uuid document_id FK
        string invoice_number
        string invoice_date
        string supplier_name
        string customer_name
        float subtotal
        float tax
        float total
        string currency
        json source_pages_json
        json field_confidences_json
        json uncertain_fields_json
        string extraction_provider
        string validation_status
        bool needs_review
        bool is_manually_corrected
        json embedding_json
        datetime created_at
        datetime updated_at
    }

    INVOICE_LINE_ITEMS {
        uuid id PK
        uuid invoice_id FK
        text description
        float quantity
        float unit_price
        float amount
    }

    VALIDATION_ISSUES {
        uuid id PK
        uuid invoice_id FK
        string code
        string severity
        string field
        text message
        string expected_value
        string actual_value
        bool resolved
    }

    PROCESSING_EVENTS {
        uuid id PK
        uuid document_id FK
        string stage
        string status
        text message
        json details_json
        datetime created_at
    }

    MANUAL_CORRECTIONS {
        uuid id PK
        uuid invoice_id FK
        string field_name
        text old_value
        text new_value
        string corrected_by
        text reason
        datetime created_at
    }

    CROSS_VERIFICATION_REPORTS {
        uuid id PK
        string mode
        json source_document_ids_json
        json target_document_ids_json
        int total_source_invoices
        int total_target_invoices
        int matched_count
        int mismatch_count
        int missing_in_target_count
        int missing_in_source_count
        float match_rate
        json items_json
        datetime created_at
    }
```

---

## 4. Key Technology Decisions

1. **FastAPI (Python) Unified Backend + Worker**: Rather than maintaining an IPC bridge between Node.js and a separate Python OCR/Pandas service, FastAPI provides native async HTTP performance with direct access to PyMuPDF, RapidOCR, Pillow, Pandas, OpenPyXL, xlrd, and Pydantic v2 validation in one strongly-typed codebase.
2. **RapidOCR (ONNX PaddleOCR) + Tesseract Fallback**: RapidOCR runs quantized PaddleOCR models on ONNX Runtime with high accuracy on rotated/noisy scans and zero OS-level binary setup, while Tesseract is pre-installed in the Docker image as a secondary engine.
3. **PostgreSQL 16 + `pgvector` (Production) & SQLite (Zero-Config Local/CI)**: Docker Compose runs full PostgreSQL+pgvector and Redis+Celery, while SQLAlchemy 2.0 + JSON/cosine vector fallback lets reviewers run the entire stack and automated tests locally even without Docker.
4. **Security Hardening**:
   - Filename sanitization + resolved-path boundary enforcement against path traversal (`../../evil.exe`).
   - Strict extension allow-list, max file size cap (`100 MB`), and binary magic-byte inspection.
   - Constant-time optional `X-API-Key` guard (`secrets.compare_digest`), per-IP sliding-window rate limiting, and defensive security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`).
