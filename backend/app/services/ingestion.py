from __future__ import annotations

import csv
import io
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import fitz  # PyMuPDF
import pandas as pd
from PIL import Image, ImageSequence, UnidentifiedImageError

from app.config import get_settings
from app.services.ocr import OCREngine, get_ocr_engine

logger = logging.getLogger(__name__)


class DocumentCorruptionError(ValueError):
    """Raised when a file is corrupted, encrypted, or unreadable."""


@dataclass
class PageContent:
    page_number: int
    text: str
    extraction_method: str  # digital_pdf | ocr_pdf | ocr_image | spreadsheet_sheet | csv
    ocr_confidence: Optional[float] = None
    sheet_name: Optional[str] = None
    rows: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)


@dataclass
class IngestedDocument:
    file_path: Path
    file_type: str  # pdf | image | spreadsheet | csv
    page_count: int
    pages: List[PageContent] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def full_text(self) -> str:
        parts = []
        for p in self.pages:
            header = f"--- Page {p.page_number}"
            if p.sheet_name:
                header += f" (Sheet: {p.sheet_name})"
            header += " ---"
            parts.append(f"{header}\n{p.text}")
        return "\n\n".join(parts)

    @property
    def avg_ocr_confidence(self) -> Optional[float]:
        confs = [p.ocr_confidence for p in self.pages if p.ocr_confidence is not None]
        if not confs:
            return None
        return round(sum(confs) / len(confs), 4)


ProgressCallback = Callable[[int, int, str], None]


class DocumentIngestor:
    """
    Unified multi-format document processor:
      - Digital & scanned PDFs (supports 1,000+ page streaming batch processing)
      - Images: JPG, PNG, single & multi-page TIFF with quality-aware OCR
      - Spreadsheets: XLSX, XLS (multi-sheet) and CSV (encoding/delimiter resilient)
      - Graceful handling of corrupted, truncated, or password-protected files
    """

    def __init__(self, ocr_engine: Optional[OCREngine] = None) -> None:
        self.settings = get_settings()
        self.ocr_engine = ocr_engine or get_ocr_engine()

    def ingest(
        self,
        file_path: Path,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> IngestedDocument:
        ext = file_path.suffix.lower()
        if not file_path.exists():
            raise DocumentCorruptionError(f"File not found: {file_path}")
        if file_path.stat().st_size == 0:
            raise DocumentCorruptionError("File is empty (0 bytes).")

        if ext == ".pdf":
            return self._ingest_pdf(file_path, progress_cb)
        if ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff"):
            return self._ingest_image(file_path, progress_cb)
        if ext in (".xlsx", ".xls"):
            return self._ingest_excel(file_path, progress_cb)
        if ext == ".csv":
            return self._ingest_csv(file_path, progress_cb)
        raise DocumentCorruptionError(f"Unsupported file extension: {ext}")

    # ------------------------------------------------------------------
    # PDF Processing (streaming batches for 1,000+ page PDFs)
    # ------------------------------------------------------------------
    def _ingest_pdf(
        self,
        file_path: Path,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> IngestedDocument:
        try:
            doc = fitz.open(str(file_path))
        except Exception as exc:
            raise DocumentCorruptionError(f"Corrupted or invalid PDF file: {exc}") from exc

        try:
            if doc.is_encrypted:
                raise DocumentCorruptionError("PDF is password-protected / encrypted.")

            total_pages = len(doc)
            if total_pages == 0:
                raise DocumentCorruptionError("PDF contains 0 pages.")

            warnings: List[str] = []
            max_pages = self.settings.pdf_max_pages
            pages_to_process = min(total_pages, max_pages)
            if total_pages > max_pages:
                warnings.append(
                    f"PDF has {total_pages} pages; truncated to configured limit of {max_pages} pages."
                )

            batch_size = max(1, self.settings.pdf_stream_batch_size)
            min_digital_chars = self.settings.ocr_min_text_chars_per_page
            dpi = self.settings.ocr_render_dpi

            pages: List[PageContent] = []
            ocr_pages_count = 0
            digital_pages_count = 0

            # Stream in bounded batches to keep RAM low on 1,000+ page PDFs
            for batch_start in range(0, pages_to_process, batch_size):
                batch_end = min(batch_start + batch_size, pages_to_process)
                ocr_jobs: List[tuple[int, Image.Image]] = []
                batch_results: Dict[int, PageContent] = {}

                for page_idx in range(batch_start, batch_end):
                    page_num = page_idx + 1
                    try:
                        page = doc.load_page(page_idx)
                        text = page.get_text("text").strip()
                    except Exception as exc:
                        batch_results[page_num] = PageContent(
                            page_number=page_num,
                            text="",
                            extraction_method="digital_pdf",
                            warnings=[f"Failed to read page {page_num}: {exc}"],
                        )
                        continue

                    if len(text) >= min_digital_chars:
                        digital_pages_count += 1
                        batch_results[page_num] = PageContent(
                            page_number=page_num,
                            text=text,
                            extraction_method="digital_pdf",
                            ocr_confidence=1.0,
                        )
                    else:
                        # Render scanned page to PIL image for OCR
                        try:
                            mat = fitz.Matrix(dpi / 72.0, dpi / 72.0)
                            pix = page.get_pixmap(matrix=mat, alpha=False)
                            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                            ocr_jobs.append((page_num, img))
                        except Exception as exc:
                            batch_results[page_num] = PageContent(
                                page_number=page_num,
                                text=text,
                                extraction_method="ocr_pdf",
                                ocr_confidence=0.0,
                                warnings=[f"Failed to rasterize page {page_num} for OCR: {exc}"],
                            )

                # Run OCR on scanned pages in parallel across worker threads
                if ocr_jobs:
                    ocr_pages_count += len(ocr_jobs)
                    max_workers = min(self.settings.ingestion_workers, len(ocr_jobs))
                    if max_workers <= 1:
                        for pnum, img in ocr_jobs:
                            batch_results[pnum] = self._ocr_pdf_page(pnum, img)
                    else:
                        with ThreadPoolExecutor(max_workers=max_workers) as pool:
                            futures = [
                                (pnum, pool.submit(self._ocr_pdf_page, pnum, img))
                                for pnum, img in ocr_jobs
                            ]
                            for pnum, fut in futures:
                                batch_results[pnum] = fut.result()

                for page_idx in range(batch_start, batch_end):
                    pages.append(batch_results[page_idx + 1])

                if progress_cb:
                    progress_cb(
                        batch_end,
                        pages_to_process,
                        f"Processed PDF pages {batch_start + 1}-{batch_end}/{pages_to_process}",
                    )

            metadata = {
                "total_pages": total_pages,
                "processed_pages": pages_to_process,
                "digital_pages": digital_pages_count,
                "ocr_pages": ocr_pages_count,
                "pdf_metadata": {k: str(v) for k, v in (doc.metadata or {}).items() if v},
            }
            return IngestedDocument(
                file_path=file_path,
                file_type="pdf",
                page_count=pages_to_process,
                pages=pages,
                warnings=warnings,
                metadata=metadata,
            )
        finally:
            doc.close()

    def _ocr_pdf_page(self, page_number: int, img: Image.Image) -> PageContent:
        try:
            res = self.ocr_engine.extract_text(img, preprocess=True)
            warns: List[str] = []
            if res.quality and res.quality.is_low_quality:
                warns.append("Low image quality detected; enhanced preprocessing applied.")
            if res.confidence < 0.65:
                warns.append(f"Low OCR confidence ({res.confidence:.2f}) on page {page_number}.")
            return PageContent(
                page_number=page_number,
                text=res.text,
                extraction_method=f"ocr_pdf:{res.engine}",
                ocr_confidence=res.confidence,
                warnings=warns,
            )
        except Exception as exc:
            return PageContent(
                page_number=page_number,
                text="",
                extraction_method="ocr_pdf",
                ocr_confidence=0.0,
                warnings=[f"OCR failed on page {page_number}: {exc}"],
            )

    # ------------------------------------------------------------------
    # Image Processing (JPG, PNG, Multi-page TIFF)
    # ------------------------------------------------------------------
    def _ingest_image(
        self,
        file_path: Path,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> IngestedDocument:
        try:
            img = Image.open(file_path)
            img.load()
        except (UnidentifiedImageError, OSError, Exception) as exc:
            raise DocumentCorruptionError(f"Corrupted or unreadable image file: {exc}") from exc

        frames: List[Image.Image] = []
        try:
            for frame in ImageSequence.Iterator(img):
                frames.append(frame.convert("RGB"))
        except Exception as exc:
            raise DocumentCorruptionError(f"Failed while decoding image frames: {exc}") from exc
        finally:
            img.close()

        if not frames:
            raise DocumentCorruptionError("Image contains no readable frames.")

        pages: List[PageContent] = []
        total = len(frames)
        for idx, frame in enumerate(frames, start=1):
            res = self.ocr_engine.extract_text(frame, preprocess=True)
            warns: List[str] = []
            if res.quality and res.quality.is_low_quality:
                warns.append(
                    f"Low scan quality detected (contrast={res.quality.contrast_std}, "
                    f"skew={res.quality.estimated_skew_deg}deg); preprocessing applied."
                )
            if res.used_aggressive_preprocessing:
                warns.append("Aggressive binarization fallback used for readability.")
            pages.append(
                PageContent(
                    page_number=idx,
                    text=res.text,
                    extraction_method=f"ocr_image:{res.engine}",
                    ocr_confidence=res.confidence,
                    warnings=warns,
                )
            )
            if progress_cb:
                progress_cb(idx, total, f"OCR completed for image frame {idx}/{total}")

        return IngestedDocument(
            file_path=file_path,
            file_type="image",
            page_count=total,
            pages=pages,
            metadata={"frame_count": total, "format": file_path.suffix.lower().lstrip(".")},
        )

    # ------------------------------------------------------------------
    # Spreadsheet Processing (XLSX / XLS multi-sheet)
    # ------------------------------------------------------------------
    def _ingest_excel(
        self,
        file_path: Path,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> IngestedDocument:
        ext = file_path.suffix.lower()
        engine = "openpyxl" if ext == ".xlsx" else "xlrd"
        try:
            xls = pd.ExcelFile(file_path, engine=engine)
        except Exception as exc:
            raise DocumentCorruptionError(
                f"Corrupted or unreadable Excel ({ext}) workbook: {exc}"
            ) from exc

        sheet_names = xls.sheet_names
        if not sheet_names:
            raise DocumentCorruptionError("Excel workbook contains no sheets.")

        pages: List[PageContent] = []
        warnings: List[str] = []
        total = len(sheet_names)

        for idx, sheet in enumerate(sheet_names, start=1):
            try:
                df = xls.parse(sheet)
            except Exception as exc:
                warnings.append(f"Failed to parse sheet '{sheet}': {exc}")
                continue

            df = df.dropna(how="all").dropna(axis=1, how="all")
            df.columns = [str(c).strip() for c in df.columns]
            records = _dataframe_to_clean_records(df)
            text_repr = _records_to_text(sheet, list(df.columns), records)

            pages.append(
                PageContent(
                    page_number=idx,
                    text=text_repr,
                    extraction_method="spreadsheet_sheet",
                    ocr_confidence=1.0,
                    sheet_name=sheet,
                    rows=records,
                )
            )
            if progress_cb:
                progress_cb(idx, total, f"Parsed Excel sheet '{sheet}' ({idx}/{total})")

        if not pages:
            raise DocumentCorruptionError("Excel workbook had no parseable sheets.")

        return IngestedDocument(
            file_path=file_path,
            file_type="spreadsheet",
            page_count=len(pages),
            pages=pages,
            warnings=warnings,
            metadata={
                "sheet_names": [p.sheet_name for p in pages],
                "total_rows": sum(len(p.rows) for p in pages),
            },
        )

    # ------------------------------------------------------------------
    # CSV Processing (encoding + delimiter resilient)
    # ------------------------------------------------------------------
    def _ingest_csv(
        self,
        file_path: Path,
        progress_cb: Optional[ProgressCallback] = None,
    ) -> IngestedDocument:
        raw_bytes = file_path.read_bytes()
        if b"\x00" in raw_bytes[:2048]:
            raise DocumentCorruptionError("CSV file contains binary null bytes (likely corrupted).")

        decoded: Optional[str] = None
        used_encoding = "utf-8"
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                decoded = raw_bytes.decode(enc)
                used_encoding = enc
                break
            except UnicodeDecodeError:
                continue

        if decoded is None or not decoded.strip():
            raise DocumentCorruptionError("CSV file is empty or unreadable.")

        # Sniff delimiter cleanly
        delimiter = ","
        try:
            sample = decoded[:4096]
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","

        try:
            df = pd.read_csv(io.StringIO(decoded), sep=delimiter, engine="python")
        except Exception as exc:
            raise DocumentCorruptionError(f"Malformed CSV file: {exc}") from exc

        df = df.dropna(how="all").dropna(axis=1, how="all")
        if df.empty and len(df.columns) == 0:
            raise DocumentCorruptionError("CSV file contains no structured rows or columns.")

        df.columns = [str(c).strip() for c in df.columns]
        records = _dataframe_to_clean_records(df)
        text_repr = _records_to_text("CSV", list(df.columns), records)

        if progress_cb:
            progress_cb(1, 1, f"Parsed CSV ({len(records)} rows)")

        return IngestedDocument(
            file_path=file_path,
            file_type="csv",
            page_count=1,
            pages=[
                PageContent(
                    page_number=1,
                    text=text_repr,
                    extraction_method="csv",
                    ocr_confidence=1.0,
                    sheet_name="CSV",
                    rows=records,
                )
            ],
            metadata={
                "encoding": used_encoding,
                "delimiter": delimiter,
                "total_rows": len(records),
                "columns": list(df.columns),
            },
        )


def _dataframe_to_clean_records(df: pd.DataFrame) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for row in df.to_dict(orient="records"):
        clean: Dict[str, Any] = {}
        for k, v in row.items():
            if pd.isna(v):
                clean[str(k)] = None
            elif hasattr(v, "isoformat"):
                clean[str(k)] = v.isoformat()[:10]
            else:
                clean[str(k)] = v
        if any(val is not None and str(val).strip() != "" for val in clean.values()):
            records.append(clean)
    return records


def _records_to_text(title: str, columns: List[str], records: List[Dict[str, Any]]) -> str:
    lines = [f"Table: {title}", "Columns: " + " | ".join(columns)]
    for idx, rec in enumerate(records, start=1):
        vals = [f"{k}={rec.get(k)}" for k in columns if rec.get(k) is not None]
        lines.append(f"Row {idx}: " + "; ".join(vals))
    return "\n".join(lines)
