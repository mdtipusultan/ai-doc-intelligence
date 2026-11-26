from __future__ import annotations

from pathlib import Path

from tests.conftest import create_digital_invoice_pdf, create_multisheet_xlsx


def test_end_to_end_api_upload_review_correction_search_crossverify_reprocess(
    test_client, tmp_path: Path
):
    # 1. Health check & security headers
    h = test_client.get("/api/v1/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"
    assert h.headers.get("X-Content-Type-Options") == "nosniff"

    # 2. Prepare files: 1 valid PDF, 1 PDF with math error, 1 Excel ledger, 1 corrupted PDF, 1 disallowed .exe
    valid_pdf = create_digital_invoice_pdf(
        tmp_path / "valid_medical.pdf",
        [
            {
                "invoice_number": "INV-API-100",
                "invoice_date": "2026-11-10",
                "supplier_name": "MedLife Healthcare Supplies",
                "customer_name": "Cottage Home Care",
                "currency": "USD",
                "subtotal": 500.0,
                "tax": 50.0,
                "total": 550.0,
                "line_items": [{"description": "Surgical Masks", "quantity": 10, "unit_price": 50.0, "amount": 500.0}],
            }
        ],
    )
    bad_math_pdf = create_digital_invoice_pdf(
        tmp_path / "bad_math.pdf",
        [
            {
                "invoice_number": "INV-API-200",
                "invoice_date": "2026-11-11",
                "supplier_name": "CloudInfra Hosting LLC",
                "customer_name": "Care Guide BD",
                "currency": "USD",
                "subtotal": 200.0,
                "tax": 20.0,
                "total": 250.0,  # Wrong! Should be 220.0
                "line_items": [{"description": "Server Hosting", "quantity": 2, "unit_price": 100.0, "amount": 200.0}],
            }
        ],
    )
    excel_ledger = create_multisheet_xlsx(
        tmp_path / "accounting_ledger.xlsx",
        {
            "Ledger": [
                ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"],
                ["INV-API-100", "2026-11-10", "MedLife Healthcare Supplies", "Cottage Home Care", 500.0, 50.0, 550.0, "USD"],
                ["INV-API-200", "2026-11-11", "CloudInfra Hosting LLC", "Care Guide BD", 200.0, 20.0, 220.0, "USD"],
            ]
        },
    )

    files = [
        ("files", ("valid_medical.pdf", valid_pdf.read_bytes(), "application/pdf")),
        ("files", ("bad_math.pdf", bad_math_pdf.read_bytes(), "application/pdf")),
        ("files", ("accounting_ledger.xlsx", excel_ledger.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ("files", ("corrupted.pdf", b"%PDF-1.4\nbroken_stream", "application/pdf")),
        ("files", ("../../evil.exe", b"MZ\x90\x00", "application/octet-stream")),
    ]
    up = test_client.post("/api/v1/documents/upload?sync=true", files=files)
    assert up.status_code == 202
    body = up.json()
    assert body["uploaded_count"] == 4
    assert body["rejected_count"] == 1  # .exe rejected

    by_name = {item["filename"]: item["document_id"] for item in body["items"] if item["document_id"]}

    # 3. Verify statuses & results
    st_valid = test_client.get(f"/api/v1/documents/{by_name['valid_medical.pdf']}/status").json()
    assert st_valid["status"] == "completed"
    assert st_valid["progress_pct"] == 100

    st_bad = test_client.get(f"/api/v1/documents/{by_name['bad_math.pdf']}/status").json()
    assert st_bad["status"] == "needs_review"

    st_corrupt = test_client.get(f"/api/v1/documents/{by_name['corrupted.pdf']}/status").json()
    assert st_corrupt["status"] == "failed"
    assert st_corrupt["error_message"] is not None

    # 4. Run PDF vs Excel cross-verification BEFORE manual fix -> detects INV-API-200 mismatch!
    cv = test_client.post("/api/v1/cross-verify", json={"mode": "pdf_vs_excel"})
    assert cv.status_code == 200
    cv_body = cv.json()
    assert cv_body["matched_count"] == 1
    assert cv_body["mismatch_count"] == 1

    # 5. Apply manual correction to bad_math.pdf -> fixes total to 220.0 -> status becomes completed!
    bad_detail = test_client.get(f"/api/v1/documents/{by_name['bad_math.pdf']}").json()
    bad_inv_id = bad_detail["invoices"][0]["id"]
    patch_res = test_client.patch(
        f"/api/v1/invoices/{bad_inv_id}",
        json={"total": 220.0, "corrected_by": "qa-reviewer", "reason": "Corrected typo from 250 to 220"},
    )
    assert patch_res.status_code == 200
    patched = patch_res.json()
    assert patched["total"] == 220.0
    assert patched["is_manually_corrected"] is True
    assert patched["validation_status"] == "valid"
    assert len(patched["corrections"]) == 1

    # Parent document status should flip to completed
    st_bad_after = test_client.get(f"/api/v1/documents/{by_name['bad_math.pdf']}/status").json()
    assert st_bad_after["status"] == "completed"

    # 6. Keyword & Semantic Search
    kw_search = test_client.get("/api/v1/search", params={"q": "INV-API-100", "mode": "keyword"}).json()
    assert kw_search["total_results"] >= 1
    assert kw_search["results"][0]["invoice_number"] == "INV-API-100"

    # Semantic search: "medical vendor" should rank MedLife Healthcare Supplies at top
    sem_search = test_client.get("/api/v1/search", params={"q": "medical vendor", "mode": "semantic"}).json()
    assert sem_search["total_results"] >= 1
    assert "MedLife" in (sem_search["results"][0]["supplier_name"] or "")

    # 7. Reprocess failed jobs
    rep = test_client.post("/api/v1/documents/reprocess-failed?sync=true").json()
    assert rep["requeued_count"] == 1
    st_corrupt_after = test_client.get(f"/api/v1/documents/{by_name['corrupted.pdf']}/status").json()
    assert st_corrupt_after["retry_count"] == 1

    # 8. Stats endpoint reflects everything accurately
    stats = test_client.get("/api/v1/stats").json()
    assert stats["total_documents"] == 4
    assert stats["failed_documents"] == 1
    assert stats["total_invoices"] == 4
