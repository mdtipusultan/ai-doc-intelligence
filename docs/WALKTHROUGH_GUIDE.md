# Recorded Walkthrough Script & Submission Checklist

## 1. 4-Minute Demo Video Walkthrough Script

Record your screen (e.g., macOS QuickTime Screen Recording or Loom/OBS) at 1080p with clear narration:

### Setup Before Recording
1. Terminal 1 — Start backend:
   ```bash
   cd backend && ../.venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
2. Terminal 2 — Start frontend:
   ```bash
   cd frontend && npm run dev
   ```
3. Have sample files ready from `evaluation/dataset/files/` (pick: `digital_01.pdf`, `scanned_degraded_04.pdf`, `anomaly_math_mismatch.pdf`, `ledger_crossverify_02.xlsx`, and `corrupt_01.pdf`).

### Scene-by-Scene Script
1. **0:00–0:30 — Architecture & Live Health**:
   - Open `http://localhost:3000` showing the KPI header and online backend status badge.
   - Briefly show `http://localhost:8000/docs` (Swagger OpenAPI UI) to highlight the clean REST API surface.
2. **0:30–1:30 — Multi-File Upload, OCR & Failure Handling**:
   - Drag and drop all 5 files together (`digital_01.pdf`, `scanned_degraded_04.pdf`, `anomaly_math_mismatch.pdf`, `ledger_crossverify_02.xlsx`, `corrupt_01.pdf`).
   - Show live progress bars updating via background processing.
   - Point out that `corrupt_01.pdf` failed gracefully with a clear diagnostic message without disrupting the batch, and click **Retry Failed** to demonstrate failed-job reprocessing (`retry_count` increments and logs in Audit history).
3. **1:30–2:30 — Inspection, Validation Errors & Manual Correction**:
   - Click `scanned_degraded_04.pdf` → show **Raw Text** tab with RapidOCR confidence score and extracted fields.
   - Click `anomaly_math_mismatch.pdf` → highlight the red `TOTAL_RECONCILIATION_MISMATCH` alert (`Subtotal 500 + Tax 50 = 550 != Total 620`).
   - Edit **Total Amount** to `550`, add a correction note, click **Save & Re-validate** → show the validation banner flip immediately to green **VALID**, and show the recorded **Manual Correction Trail** and **Audit** log.
4. **2:30–3:15 — PDF ↔ Excel Cross-Verification**:
   - Switch to the **PDF / Excel Cross-Verification** tab.
   - Select **PDF / Images vs Excel / CSV Ledger** and click **Run Cross-Verification**.
   - Show matched invoices alongside flagged discrepancies (e.g., exact dollar delta between PDF and Excel ledger).
5. **3:15–3:45 — Hybrid Keyword & Semantic Search**:
   - Switch to **Keyword & Semantic Search**.
   - Run an exact keyword query (`INV-DIG-2026-001`), then switch to **Semantic Vector Only** and search a natural-language query like `healthcare medical vendor` to show semantic ranking + score badges.
6. **3:45–4:15 — Automated Tests & 1,000-Page Benchmark Proof**:
   - Show terminal output of `pytest -v` (all tests passing) and `evaluation/results/evaluation_report.md` (highlighting real measured accuracy, latency, and 1,000-page PDF throughput).

---

## 2. Care Guide Email Submission Checklist (Due Nov 29, 2026 at 03:15 AM)

- [ ] **Click "REPLY ALL"** to Ishmum Bhuiya's exact email thread (do **not** start a new thread).
- [ ] Confirm **`apply@careguidebd.com`** and all original recipients remain in the To/CC fields.
- [ ] Attach or link **Portfolio** (relevant AI/engineering work samples).
- [ ] Attach **Updated CV/Resume** containing:
  - Educational Qualifications (Institution, Subject, Year, Result)
  - Work Experience (Company, Position, Responsibilities, Employment Duration)
  - **Two Professional References** (1 University Department Head / Academic Supervisor + 1 Former HR Manager / HR Representative) — **both must use official institutional/organizational email addresses** (no Gmail/personal emails).
- [ ] Link **Git repository** (public GitHub repo with this project pushed cleanly, including `README.md`, `docs/`, `evaluation/results/evaluation_report.md`, and tests).
- [ ] Attach or link **Recorded Walkthrough video** (e.g., unlisted YouTube / Google Drive link with "Anyone with the link can view").
