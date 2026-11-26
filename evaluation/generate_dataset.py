from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import fitz
import numpy as np
import openpyxl
import xlwt
from PIL import Image, ImageDraw, ImageFilter, ImageFont

BASE_DIR = Path(__file__).resolve().parent
DATASET_DIR = BASE_DIR / "dataset"


def _make_pdf(path: Path, invoices: List[Dict[str, Any]]) -> None:
    doc = fitz.open()
    for inv in invoices:
        page = doc.new_page(width=612, height=792)
        y = 55
        page.insert_text((50, y), str(inv.get("supplier_name") or "General Invoice"), fontsize=14)
        y += 24
        if inv.get("invoice_number") is not None:
            page.insert_text((50, y), f"Invoice Number: {inv['invoice_number']}", fontsize=11)
            y += 18
        if inv.get("invoice_date") is not None:
            page.insert_text((50, y), f"Invoice Date: {inv['invoice_date']}", fontsize=11)
            y += 18
        if inv.get("supplier_name") is not None:
            page.insert_text((50, y), f"Supplier: {inv['supplier_name']}", fontsize=11)
            y += 18
        if inv.get("customer_name") is not None:
            page.insert_text((50, y), f"Bill To: {inv['customer_name']}", fontsize=11)
            y += 18
        if inv.get("currency") is not None:
            page.insert_text((50, y), f"Currency: {inv['currency']}", fontsize=11)
            y += 20

        if inv.get("line_items"):
            page.insert_text((50, y), "Description | Qty | Unit Price | Amount", fontsize=10)
            y += 16
            for li in inv["line_items"]:
                page.insert_text(
                    (50, y),
                    f"{li['description']} | {li['quantity']} | {li['unit_price']:.2f} | {li['amount']:.2f}",
                    fontsize=10,
                )
                y += 16
            y += 10

        curr_prefix = "$" if inv.get("currency") == "USD" else (f"{inv['currency']} " if inv.get("currency") else "")
        if inv.get("subtotal") is not None:
            page.insert_text((50, y), f"Subtotal: {curr_prefix}{inv['subtotal']:.2f}", fontsize=11)
            y += 16
        if inv.get("tax") is not None:
            page.insert_text((50, y), f"Tax: {curr_prefix}{inv['tax']:.2f}", fontsize=11)
            y += 16
        if inv.get("total") is not None:
            page.insert_text((50, y), f"Total Amount: {curr_prefix}{inv['total']:.2f}", fontsize=12)
    doc.save(str(path))
    doc.close()


def _render_invoice_image(inv: Dict[str, Any], degraded: bool = False, rotate_deg: float = 0.0) -> Image.Image:
    img = Image.new("RGB", (1300, 950), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 28)
    except Exception:
        font = ImageFont.load_default()

    lines = ["TAX INVOICE"]
    if inv.get("invoice_number") is not None:
        lines.append(f"Invoice Number: {inv['invoice_number']}")
    if inv.get("invoice_date") is not None:
        lines.append(f"Invoice Date: {inv['invoice_date']}")
    if inv.get("supplier_name") is not None:
        lines.append(f"Supplier: {inv['supplier_name']}")
    if inv.get("customer_name") is not None:
        lines.append(f"Customer: {inv['customer_name']}")
    if inv.get("currency") is not None:
        lines.append(f"Currency: {inv['currency']}")
    for li in inv.get("line_items", []):
        lines.append(f"{li['description']} | {li['quantity']} | {li['unit_price']:.2f} | {li['amount']:.2f}")
    if inv.get("subtotal") is not None:
        lines.append(f"Subtotal: {inv['subtotal']:.2f}")
    if inv.get("tax") is not None:
        lines.append(f"Tax: {inv['tax']:.2f}")
    if inv.get("total") is not None:
        lines.append(f"Total Amount: {inv['total']:.2f}")

    y = 55
    for ln in lines:
        draw.text((70, y), ln, fill=(18, 18, 18), font=font)
        y += 50

    if degraded:
        arr = np.asarray(img, dtype=np.float32)
        rng = np.random.default_rng(123)
        noise = rng.normal(0, 10, arr.shape)
        arr = np.clip(arr * 0.88 + 18 + noise, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr).filter(ImageFilter.GaussianBlur(radius=0.5))

    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True, fillcolor=(240, 240, 240))

    return img


def _save_scanned_pdf(path: Path, imgs: List[Image.Image], tmp_dir: Path) -> None:
    doc = fitz.open()
    for idx, img in enumerate(imgs):
        tmp_png = tmp_dir / f"_tmp_{path.stem}_{idx}.png"
        img.save(tmp_png)
        rect = fitz.Rect(0, 0, img.width * 0.5, img.height * 0.5)
        page = doc.new_page(width=rect.width, height=rect.height)
        page.insert_image(rect, filename=str(tmp_png))
        tmp_png.unlink(missing_ok=True)
    doc.save(str(path))
    doc.close()


def generate_dataset(output_dir: Path = DATASET_DIR) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    files_dir = output_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    manifest: List[Dict[str, Any]] = []

    # 1. Digital PDFs (10 files: 8 standard, 1 multi-invoice 3-page PDF, 1 intentionally incomplete for anti-hallucination)
    suppliers = [
        ("MedLife Healthcare Supplies", "USD"),
        ("Dhaka Medical Depot Ltd", "BDT"),
        ("EuroCare Diagnostics GmbH", "EUR"),
        ("BritHealth Services Ltd", "GBP"),
        ("Apex Cloud Infrastructure", "USD"),
        ("SwiftCare Logistics Corp", "USD"),
        ("Prime BioLabs Inc", "USD"),
        ("GreenDelta Facility Services", "BDT"),
    ]
    for i, (sup, curr) in enumerate(suppliers, start=1):
        sub = round(150.0 * i, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        gt = {
            "invoice_number": f"INV-DIG-2026-{i:03d}",
            "invoice_date": f"2026-10-{i:02d}",
            "supplier_name": sup,
            "customer_name": "Cottage Home Care",
            "subtotal": sub,
            "tax": tax,
            "total": tot,
            "currency": curr,
            "line_items": [
                {"description": f"Supply Package {i}", "quantity": float(i), "unit_price": 150.0, "amount": sub}
            ],
        }
        fp = files_dir / f"digital_{i:02d}.pdf"
        _make_pdf(fp, [gt])
        manifest.append(
            {
                "filename": fp.name,
                "category": "digital_pdf",
                "expect_success": True,
                "expected_valid": True,
                "ground_truth": [gt],
            }
        )

    # Multi-invoice 3-page digital PDF
    multi_gts = []
    for k in range(1, 4):
        sub = round(200.0 * k, 2)
        tax = round(sub * 0.05, 2)
        tot = round(sub + tax, 2)
        multi_gts.append(
            {
                "invoice_number": f"INV-MULTI-{k:03d}",
                "invoice_date": f"2026-11-0{k}",
                "supplier_name": f"Batch Supplier {k} Ltd",
                "customer_name": "Care Guide BD",
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": "USD",
                "line_items": [
                    {"description": f"Batch Item {k}", "quantity": 2.0, "unit_price": 100.0 * k, "amount": sub}
                ],
            }
        )
    fp_multi = files_dir / "digital_multipage_batch.pdf"
    _make_pdf(fp_multi, multi_gts)
    manifest.append(
        {
            "filename": fp_multi.name,
            "category": "digital_pdf_multipage",
            "expect_success": True,
            "expected_valid": True,
            "ground_truth": multi_gts,
        }
    )

    # Incomplete digital PDF (missing customer_name and tax -> tests anti-hallucination)
    gt_inc = {
        "invoice_number": "INV-INC-001",
        "invoice_date": "2026-11-12",
        "supplier_name": "Sparse Docs Vendor Ltd",
        "customer_name": None,
        "subtotal": 420.0,
        "tax": None,
        "total": 420.0,
        "currency": "USD",
        "line_items": [],
    }
    fp_inc = files_dir / "digital_incomplete.pdf"
    _make_pdf(fp_inc, [gt_inc])
    manifest.append(
        {
            "filename": fp_inc.name,
            "category": "digital_pdf_incomplete",
            "expect_success": True,
            "expected_valid": False,  # missing customer_name triggers warning -> needs_review
            "ground_truth": [gt_inc],
        }
    )

    # 2. Scanned PDFs (6 files: 3 clean, 3 degraded/tilted)
    for i in range(1, 7):
        degraded = i > 3
        sub = round(300.0 * i, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        gt = {
            "invoice_number": f"INV-SCN-2026-{i:03d}",
            "invoice_date": f"2026-10-{10 + i:02d}",
            "supplier_name": f"ScanCare Provider {i} Ltd",
            "customer_name": "Cottage Home Care",
            "subtotal": sub,
            "tax": tax,
            "total": tot,
            "currency": "USD",
            "line_items": [
                {"description": f"Clinical Kit {i}", "quantity": 3.0, "unit_price": 100.0 * i, "amount": sub}
            ],
        }
        img = _render_invoice_image(gt, degraded=degraded, rotate_deg=2.0 if degraded else 0.0)
        fp = files_dir / f"scanned_{'degraded' if degraded else 'clean'}_{i:02d}.pdf"
        _save_scanned_pdf(fp, [img], files_dir)
        manifest.append(
            {
                "filename": fp.name,
                "category": "scanned_pdf_degraded" if degraded else "scanned_pdf_clean",
                "expect_success": True,
                "expected_valid": True,
                "ground_truth": [gt],
            }
        )

    # 3. Images (2 JPG, 2 PNG, 2 Multi-page TIFF)
    img_specs = [
        ("img_clean_01.png", "PNG", False, 0.0, False),
        ("img_degraded_02.png", "PNG", True, 2.0, False),
        ("img_clean_03.jpg", "JPEG", False, 0.0, False),
        ("img_degraded_04.jpg", "JPEG", True, -1.8, False),
        ("img_multipage_05.tiff", "TIFF", False, 0.0, True),
        ("img_multipage_06.tif", "TIFF", True, 1.5, True),
    ]
    for idx, (fname, fmt, deg, rot, is_multi) in enumerate(img_specs, start=1):
        gts = []
        imgs = []
        pages_n = 2 if is_multi else 1
        for p in range(1, pages_n + 1):
            sub = round(250.0 * (idx + p), 2)
            tax = round(sub * 0.10, 2)
            tot = round(sub + tax, 2)
            g = {
                "invoice_number": f"INV-IMG-{idx:02d}{p}",
                "invoice_date": f"2026-11-{idx + p:02d}",
                "supplier_name": f"Image Vendor {idx} Inc",
                "customer_name": "Care Guide BD",
                "subtotal": sub,
                "tax": tax,
                "total": tot,
                "currency": "USD",
                "line_items": [],
            }
            gts.append(g)
            imgs.append(_render_invoice_image(g, degraded=deg, rotate_deg=rot))
        fp = files_dir / fname
        if is_multi:
            imgs[0].save(fp, save_all=True, append_images=imgs[1:])
        else:
            imgs[0].save(fp, format=fmt)
        manifest.append(
            {
                "filename": fp.name,
                "category": f"image_{fmt.lower()}",
                "expect_success": True,
                "expected_valid": True,
                "ground_truth": gts,
            }
        )

    # 4. Spreadsheets: 2 Multi-sheet XLSX, 2 XLS, 2 CSV
    xlsx1_gts = [
        {
            "invoice_number": "INV-XLS-101",
            "invoice_date": "2026-10-05",
            "supplier_name": "CareTech Systems Ltd",
            "customer_name": "Cottage Home Care",
            "subtotal": 1200.0,
            "tax": 120.0,
            "total": 1320.0,
            "currency": "USD",
            "line_items": [{"description": "Annual License", "quantity": 4.0, "unit_price": 300.0, "amount": 1200.0}],
        },
        {
            "invoice_number": "INV-XLS-102",
            "invoice_date": "2026-10-08",
            "supplier_name": "Dhaka Pharma Ltd",
            "customer_name": "Care Guide BD",
            "subtotal": 800.0,
            "tax": 80.0,
            "total": 880.0,
            "currency": "BDT",
            "line_items": [{"description": "First Aid Kits", "quantity": 8.0, "unit_price": 100.0, "amount": 800.0}],
        },
    ]
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "October_Part1"
    headers = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "description", "quantity", "unit_price", "line_amount", "subtotal", "tax", "total", "currency"]
    ws1.append(headers)
    g0 = xlsx1_gts[0]
    ws1.append([g0["invoice_number"], g0["invoice_date"], g0["supplier_name"], g0["customer_name"], "Annual License", 4, 300, 1200, 1200, 120, 1320, "USD"])
    ws2 = wb.create_sheet("October_Part2")
    ws2.append(headers)
    g1 = xlsx1_gts[1]
    ws2.append([g1["invoice_number"], g1["invoice_date"], g1["supplier_name"], g1["customer_name"], "First Aid Kits", 8, 100, 800, 800, 80, 880, "BDT"])
    fp_xlsx1 = files_dir / "ledger_multisheet_01.xlsx"
    wb.save(fp_xlsx1)
    manifest.append(
        {
            "filename": fp_xlsx1.name,
            "category": "spreadsheet_xlsx",
            "expect_success": True,
            "expected_valid": True,
            "ground_truth": xlsx1_gts,
        }
    )

    # Cross-verification ledger matching digital_01..04 (with deliberate mismatch on #3 for cross-verify eval)
    wb2 = openpyxl.Workbook()
    ws_cv = wb2.active
    ws_cv.title = "Reconciliation"
    ws_cv.append(["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"])
    cv_gts = []
    for i in range(1, 5):
        sup, curr = suppliers[i - 1]
        sub = round(150.0 * i, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        if i == 3:
            tot = round(tot + 50.0, 2)  # deliberate $50 ledger discrepancy
        rec = {
            "invoice_number": f"INV-DIG-2026-{i:03d}",
            "invoice_date": f"2026-10-{i:02d}",
            "supplier_name": sup,
            "customer_name": "Cottage Home Care",
            "subtotal": sub,
            "tax": tax,
            "total": tot,
            "currency": curr,
            "line_items": [],
        }
        cv_gts.append(rec)
        ws_cv.append([rec["invoice_number"], rec["invoice_date"], rec["supplier_name"], rec["customer_name"], sub, tax, tot, curr])
    fp_xlsx2 = files_dir / "ledger_crossverify_02.xlsx"
    wb2.save(fp_xlsx2)
    manifest.append(
        {
            "filename": fp_xlsx2.name,
            "category": "spreadsheet_xlsx",
            "expect_success": True,
            "expected_valid": False,  # item 3 has total != subtotal + tax
            "ground_truth": cv_gts,
        }
    )

    # Legacy XLS
    for k in (1, 2):
        gt_xls = {
            "invoice_number": f"INV-OLD-{k:03d}",
            "invoice_date": f"2026-09-1{k}",
            "supplier_name": f"Legacy Medical Co {k}",
            "customer_name": "Cottage Home Care",
            "subtotal": 400.0 * k,
            "tax": 40.0 * k,
            "total": 440.0 * k,
            "currency": "USD",
            "line_items": [],
        }
        wb_old = xlwt.Workbook()
        s_old = wb_old.add_sheet("Sheet1")
        cols = ["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"]
        for c_idx, col in enumerate(cols):
            s_old.write(0, c_idx, col)
            s_old.write(1, c_idx, gt_xls[col])
        fp_xls = files_dir / f"legacy_{k:02d}.xls"
        wb_old.save(str(fp_xls))
        manifest.append(
            {
                "filename": fp_xls.name,
                "category": "spreadsheet_xls",
                "expect_success": True,
                "expected_valid": True,
                "ground_truth": [gt_xls],
            }
        )

    # CSVs (comma + semicolon)
    csv_specs = [
        ("invoices_comma.csv", ",", "INV-CSV-001", "USD", 600.0, 60.0, 660.0),
        ("invoices_semicolon.csv", ";", "INV-CSV-002", "EUR", 900.0, 90.0, 990.0),
    ]
    for fname, sep, inv_no, curr, sub, tax, tot in csv_specs:
        gt_csv = {
            "invoice_number": inv_no,
            "invoice_date": "2026-11-15",
            "supplier_name": "CSV Supply Partners",
            "customer_name": "Care Guide BD",
            "subtotal": sub,
            "tax": tax,
            "total": tot,
            "currency": curr,
            "line_items": [],
        }
        fp_csv = files_dir / fname
        fp_csv.write_text(
            sep.join(["invoice_number", "invoice_date", "supplier_name", "customer_name", "subtotal", "tax", "total", "currency"])
            + "\n"
            + sep.join([inv_no, "2026-11-15", "CSV Supply Partners", "Care Guide BD", str(sub), str(tax), str(tot), curr])
            + "\n",
            encoding="utf-8",
        )
        manifest.append(
            {
                "filename": fp_csv.name,
                "category": "csv",
                "expect_success": True,
                "expected_valid": True,
                "ground_truth": [gt_csv],
            }
        )

    # 5. Validation-Anomaly PDFs (4 files)
    anomaly_cases = [
        (
            "anomaly_math_mismatch.pdf",
            {
                "invoice_number": "INV-ANOM-001",
                "invoice_date": "2026-11-01",
                "supplier_name": "MathErr Supplies",
                "customer_name": "Cottage Home Care",
                "subtotal": 500.0,
                "tax": 50.0,
                "total": 620.0,  # Wrong total
                "currency": "USD",
                "line_items": [{"description": "Monitors", "quantity": 5.0, "unit_price": 100.0, "amount": 500.0}],
            },
            "TOTAL_RECONCILIATION_MISMATCH",
        ),
        (
            "anomaly_line_mismatch.pdf",
            {
                "invoice_number": "INV-ANOM-002",
                "invoice_date": "2026-11-02",
                "supplier_name": "LineErr Corp",
                "customer_name": "Cottage Home Care",
                "subtotal": 300.0,
                "tax": 30.0,
                "total": 330.0,
                "currency": "USD",
                "line_items": [{"description": "Gloves", "quantity": 3.0, "unit_price": 100.0, "amount": 250.0}],
            },
            "LINE_ITEM_MATH_MISMATCH",
        ),
        (
            "anomaly_missing_invnum.pdf",
            {
                "invoice_number": None,
                "invoice_date": "2026-11-03",
                "supplier_name": "NoNum Services",
                "customer_name": "Care Guide BD",
                "subtotal": 100.0,
                "tax": 10.0,
                "total": 110.0,
                "currency": "USD",
                "line_items": [],
            },
            "MISSING_REQUIRED_FIELD",
        ),
        (
            "anomaly_negative_tax.pdf",
            {
                "invoice_number": "INV-ANOM-004",
                "invoice_date": "2026-11-04",
                "supplier_name": "NegTax Inc",
                "customer_name": "Care Guide BD",
                "subtotal": 200.0,
                "tax": -20.0,
                "total": 180.0,
                "currency": "USD",
                "line_items": [],
            },
            "NEGATIVE_AMOUNT",
        ),
    ]
    for fname, gt_a, expected_code in anomaly_cases:
        fp = files_dir / fname
        _make_pdf(fp, [gt_a])
        manifest.append(
            {
                "filename": fp.name,
                "category": "validation_anomaly",
                "expect_success": True,
                "expected_valid": False,
                "expected_issue_code": expected_code,
                "ground_truth": [gt_a],
            }
        )

    # 6. Corrupted / Failure-Scenario Files (6 files)
    corrupt_specs = [
        ("corrupt_01.pdf", b"%PDF-1.4\ntruncated_corrupted_stream"),
        ("corrupt_02.png", b"\x89PNG\r\n\x1a\ncorrupted_png"),
        ("corrupt_03.xlsx", b"PK\x03\x04corrupted_xlsx"),
        ("corrupt_04.xls", b"\xd0\xcf\x11\xe0corrupted_xls"),
        ("corrupt_05.csv", b"\x00\x00\x00binary_not_csv"),
        ("corrupt_06_empty.pdf", b""),
    ]
    for fname, payload in corrupt_specs:
        fp = files_dir / fname
        fp.write_bytes(payload)
        manifest.append(
            {
                "filename": fp.name,
                "category": "corrupted",
                "expect_success": False,
                "expected_valid": False,
                "ground_truth": [],
            }
        )

    # 7. Stress Benchmark: 1,000-Page Multi-Invoice PDF (matches Scenario requirement!)
    stress_pdf = files_dir / "stress_1000_pages.pdf"
    doc = fitz.open()
    for p in range(1, 1001):
        page = doc.new_page()
        sub = round(100.0 + (p % 50) * 10.0, 2)
        tax = round(sub * 0.10, 2)
        tot = round(sub + tax, 2)
        page.insert_text(
            (50, 72),
            f"Invoice Number: INV-1000P-{p:04d}\n"
            f"Invoice Date: 2026-11-01\n"
            f"Supplier: HighVolume Care Vendor {(p % 10) + 1} Ltd\n"
            f"Bill To: Cottage Home Care\n"
            f"Currency: USD\n"
            f"Subtotal: ${sub:.2f}\n"
            f"Tax: ${tax:.2f}\n"
            f"Total Amount: ${tot:.2f}\n",
        )
    doc.save(str(stress_pdf))
    doc.close()

    manifest_payload = {
        "dataset_version": "1.0.0",
        "total_labeled_files": len(manifest),
        "stress_test_file": stress_pdf.name,
        "stress_test_pages": 1000,
        "items": manifest,
    }
    (output_dir / "ground_truth.json").write_text(
        json.dumps(manifest_payload, indent=2), encoding="utf-8"
    )
    return manifest_payload


if __name__ == "__main__":
    data = generate_dataset()
    print(f"Generated {data['total_labeled_files']} labeled files + 1,000-page stress PDF in {DATASET_DIR}")
