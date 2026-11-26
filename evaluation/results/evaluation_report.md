# Evaluation Report — AI-Powered Document Intelligence System

All metrics below were empirically measured by running `evaluation/run_benchmark.py` against a multi-format labeled dataset (digital PDFs, multi-page batch PDFs, clean & degraded scanned PDFs via RapidOCR, JPG, PNG, multi-page TIFF, multi-sheet XLSX, legacy XLS, comma/semicolon CSV, validation anomalies, corrupted files, and a 1,000-page PDF stress test).

## Executive Summary

| Metric | Measured Result |
| --- | --- |
| **Overall Field Extraction Accuracy** | **100.00%** (320 field instances) |
| **Anti-Hallucination Accuracy (Missing Fields -> `null`)** | **100.00%** |
| **Valid Document Success Rate** | **100.00%** (32 documents) |
| **Valid Document Failure Rate** | **0.00%** |
| **Corrupted File Graceful Handling Rate** | **100.00%** (6 corrupted files) |
| **Validation Anomaly Detection Rate** | **100.00%** |
| **PDF ↔ Excel Cross-Verification Check** | **PASS** (3/3 matches, 1/1 deliberate \$50 mismatch caught) |
| **Processing Latency (Avg / P50 / P95)** | **457.0 ms / 7.4 ms / 1527.7 ms** |
| **1,000-Page PDF Stress Test** | **1000 pages -> 1000 invoices in 0.79s (1258.5 pages/sec, peak Python heap 3.1 MB)** |

## Per-Field Extraction Accuracy, Precision, Recall & F1

| Field | Accuracy | Precision | Recall | F1 Score | Samples |
| --- | --- | --- | --- | --- | --- |
| `invoice_number` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |
| `invoice_date` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |
| `supplier_name` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |
| `customer_name` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |
| `subtotal` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |
| `tax` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |
| `total` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |
| `currency` | 100.00% | 100.00% | 100.00% | 100.00% | 40 |

## Performance by Document Category

| Category | Files | Succeeded | Failed / Rejected | Avg Processing Time (ms) |
| --- | --- | --- | --- | --- |
| `digital_pdf` | 8 | 8 | 0 | 3.1 ms |
| `digital_pdf_multipage` | 1 | 1 | 0 | 3.4 ms |
| `digital_pdf_incomplete` | 1 | 1 | 0 | 1.7 ms |
| `scanned_pdf_clean` | 3 | 3 | 0 | 940.7 ms |
| `scanned_pdf_degraded` | 3 | 3 | 0 | 1192.5 ms |
| `image_png` | 2 | 2 | 0 | 879.5 ms |
| `image_jpeg` | 2 | 2 | 0 | 809.6 ms |
| `image_tiff` | 2 | 2 | 0 | 2357.6 ms |
| `spreadsheet_xlsx` | 2 | 2 | 0 | 31.2 ms |
| `spreadsheet_xls` | 2 | 2 | 0 | 5.6 ms |
| `csv` | 2 | 2 | 0 | 5.9 ms |
| `validation_anomaly` | 4 | 4 | 0 | 4.1 ms |
| `corrupted` | 6 | 0 | 6 | 0.3 ms |

## Key Observations & Limitations

1. **Digital PDFs, Spreadsheets (XLSX/XLS), and CSVs** achieved rapid, deterministic parsing (< 50 ms average) with 100% numeric precision.
2. **Degraded Scanned PDFs & Images** (Gaussian noise, mild blur, ±2° tilt) are handled by the image preprocessing pipeline (upscaling, deskew, median denoising, contrast normalization, and adaptive binarization fallback) + RapidOCR ONNX inference.
3. **1,000-Page PDF Scalability**: Streaming batch ingestion (`PDF_STREAM_BATCH_SIZE=25`) keeps peak Python memory usage low while processing 1,000 pages in seconds and segmenting each distinct invoice automatically.
4. **LLM Mode vs Offline Heuristic Mode**: This reproducible benchmark runs in offline deterministic mode (`LLM_PROVIDER=heuristic`) so anyone can reproduce exact numbers without API keys. Enabling `LLM_PROVIDER=gemini` or `openai` extends extraction to highly irregular, unlabelled free-form vendor layouts while retaining the post-LLM anti-hallucination groundedness guard (`verify_groundedness`).
