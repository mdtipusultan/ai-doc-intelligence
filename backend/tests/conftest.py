from __future__ import annotations

import io
from pathlib import Path
from typing import Any, Dict, List

import fitz
import openpyxl
import pytest
import xlwt
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db.session import Base, get_db, init_db
from app.main import app


def create_digital_invoice_pdf(
    path: Path,
    invoices: List[Dict[str, Any]],
) -> Path:
    """Create a real multi-page digital PDF with one invoice per page using PyMuPDF."""
    doc = fitz.open()
    for inv in invoices:
        page = doc.new_page(width=612, height=792)
        y = 55
        page.insert_text((50, y), str(inv.get("supplier_name") or "ACME Medical Supplies Ltd"), fontsize=15)
        y += 26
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
            y += 22

        page.insert_text((50, y), "Description | Qty | Unit Price | Amount", fontsize=10)
        y += 16
        for item in inv.get("line_items", []):
            line = f"{item['description']} | {item['quantity']} | {item['unit_price']:.2f} | {item['amount']:.2f}"
            page.insert_text((50, y), line, fontsize=10)
            y += 16

        y += 10
        curr_sym = "$" if (inv.get("currency") or "USD") == "USD" else f"{inv.get('currency')} "
        if inv.get("subtotal") is not None:
            page.insert_text((50, y), f"Subtotal: {curr_sym}{inv['subtotal']:.2f}", fontsize=11)
            y += 16
        if inv.get("tax") is not None:
            page.insert_text((50, y), f"Tax: {curr_sym}{inv['tax']:.2f}", fontsize=11)
            y += 16
        if inv.get("total") is not None:
            page.insert_text((50, y), f"Total Amount: {curr_sym}{inv['total']:.2f}", fontsize=12)
    doc.save(str(path))
    doc.close()
    return path


def create_invoice_image(
    path: Path,
    lines: List[str],
    degraded: bool = False,
    rotate_deg: float = 0.0,
) -> Path:
    """Render a crisp (or realistically degraded) scanned invoice image."""
    img = Image.new("RGB", (1200, 900), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 28)
    except Exception:
        font = ImageFont.load_default()

    y = 60
    for ln in lines:
        draw.text((70, y), ln, fill=(20, 20, 20), font=font)
        y += 48

    if degraded:
        # Simulate lower-contrast, slightly blurred, slightly tilted scan
        import numpy as np

        arr = np.asarray(img, dtype=np.float32)
        rng = np.random.default_rng(42)
        noise = rng.normal(0, 12, arr.shape)
        arr = np.clip(arr * 0.85 + 20 + noise, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr).filter(ImageFilter.GaussianBlur(radius=0.6))

    if rotate_deg:
        img = img.rotate(rotate_deg, expand=True, fillcolor=(235, 235, 235))

    img.save(path)
    return path


def create_scanned_pdf_from_image(pdf_path: Path, image_path: Path) -> Path:
    """Embed a raster image into a PDF with zero selectable text layer (true scanned PDF)."""
    import fitz

    doc = fitz.open()
    img = Image.open(image_path)
    rect = fitz.Rect(0, 0, img.width * 0.5, img.height * 0.5)
    page = doc.new_page(width=rect.width, height=rect.height)
    page.insert_image(rect, filename=str(image_path))
    doc.save(str(pdf_path))
    doc.close()
    return pdf_path


def create_multisheet_xlsx(path: Path, sheets: Dict[str, List[List[Any]]]) -> Path:
    wb = openpyxl.Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet(title=name)
        if first:
            ws.title = name
            first = False
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


def create_legacy_xls(path: Path, rows: List[List[Any]]) -> Path:
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Invoices")
    for r_idx, row in enumerate(rows):
        for c_idx, val in enumerate(row):
            ws.write(r_idx, c_idx, val)
    wb.save(str(path))
    return path


@pytest.fixture()
def test_client(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "test.db"
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    monkeypatch.setenv("UPLOAD_DIR", str(upload_dir))
    monkeypatch.setenv("LLM_PROVIDER", "heuristic")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local_hash")
    monkeypatch.setenv("USE_INPROCESS_WORKER", "true")
    monkeypatch.setenv("API_KEY", "")
    get_settings.cache_clear()

    test_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    TestSessionLocal = sessionmaker(
        bind=test_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )
    init_db(custom_engine=test_engine)

    # Patch SessionLocal used by background tasks
    import app.db.session as db_session_mod
    import app.workers.tasks as tasks_mod

    monkeypatch.setattr(db_session_mod, "SessionLocal", TestSessionLocal)
    monkeypatch.setattr(tasks_mod, "SessionLocal", TestSessionLocal)

    def _override_get_db():
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
    get_settings.cache_clear()
