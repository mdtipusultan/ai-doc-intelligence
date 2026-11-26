from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.services.ingestion import IngestedDocument, PageContent
from app.services.llm_providers import BaseLLMProvider, HeuristicLLMProvider, get_llm_provider

logger = logging.getLogger(__name__)


class ExtractedLineItem(BaseModel):
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None


class ExtractedInvoiceData(BaseModel):
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: List[ExtractedLineItem] = Field(default_factory=list)
    field_confidences: Dict[str, float] = Field(default_factory=dict)
    uncertain_fields: List[str] = Field(default_factory=list)
    source_pages: List[int] = Field(default_factory=list)
    extraction_provider: str = "heuristic"


# ------------------------------------------------------------------
# Helper parsers (strict — never fabricate missing values)
# ------------------------------------------------------------------
CURRENCY_SYMBOL_MAP = {
    "$": "USD",
    "US$": "USD",
    "€": "EUR",
    "£": "GBP",
    "৳": "BDT",
    "TK": "BDT",
    "BDT": "BDT",
    "USD": "USD",
    "EUR": "EUR",
    "GBP": "GBP",
    "CAD": "CAD",
    "AUD": "AUD",
    "INR": "INR",
    "₹": "INR",
    "JPY": "JPY",
    "¥": "JPY",
}

DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%m-%d-%Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
)


def parse_number(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value != value:  # NaN
            return None
        return round(float(value), 4)
    s = str(value).strip()
    if not s or s.lower() in ("n/a", "na", "null", "none", "-", "--", "unknown"):
        return None
    # Detect accounting negative "(123.45)"
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    # Remove currency symbols/codes and commas/spaces
    s = re.sub(r"(?:USD|EUR|GBP|BDT|CAD|AUD|INR|JPY|US\$|TK|[€£৳₹¥$])", "", s, flags=re.I)
    s = s.replace(",", "").replace(" ", "").strip()
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", s):
        return None
    num = float(s)
    if neg and num > 0:
        num = -num
    return round(num, 4)


def parse_date_iso(value: Any) -> Tuple[Optional[str], bool]:
    """Return (iso_date_or_raw, is_valid_iso). Returns (None, False) if empty."""
    if value is None:
        return None, False
    s = str(value).strip()
    if not s or s.lower() in ("n/a", "na", "null", "none", "-"):
        return None, False
    # Clean ordinal suffixes like "12th"
    cleaned = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", s, flags=re.I)
    cleaned = re.sub(r"\s+", " ", cleaned)
    for fmt in DATE_FORMATS:
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.strftime("%Y-%m-%d"), True
        except ValueError:
            continue
    return s, False


def detect_currency(text: str) -> Optional[str]:
    if not text:
        return None
    # Explicit "Currency: USD"
    m = re.search(
        r"\bcurrency\s*[:#-]?\s*(USD|EUR|GBP|BDT|CAD|AUD|INR|JPY)\b", text, flags=re.I
    )
    if m:
        return m.group(1).upper()
    # Standalone ISO codes near totals
    m = re.search(r"\b(USD|EUR|GBP|BDT|CAD|AUD|INR|JPY)\b", text)
    if m:
        return m.group(1).upper()
    # Unambiguous currency symbols
    for sym, code in (("US$", "USD"), ("€", "EUR"), ("£", "GBP"), ("৳", "BDT"), ("₹", "INR"), ("$", "USD")):
        if sym in text:
            return code
    return None


# ------------------------------------------------------------------
# Deterministic Zero-Hallucination Heuristic Extractor
# ------------------------------------------------------------------
_INV_NUM_PATTERNS = [
    re.compile(
        r"(?:invoice\s*(?:no\.?|number|#|id)|inv\s*(?:no\.?|#)|receipt\s*(?:no\.?|#))\s*[:#-]?\s*([A-Z0-9][A-Z0-9\-/]{2,35})",
        re.I,
    ),
    re.compile(r"\b(INV[-_/]\d{2,4}[-_/]?\d{2,8})\b", re.I),
]

_DATE_PATTERNS = [
    re.compile(
        r"(?:invoice\s*date|date\s*of\s*issue|issue\s*date|billed?\s*date|date)\s*[:#-]?\s*"
        r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|[A-Za-z]{3,9}\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
        re.I,
    ),
]

_SUPPLIER_PATTERNS = [
    re.compile(r"(?:supplier|vendor|seller|from|billed\s*by|issued\s*by|company)\s*[:#-]\s*(.+)", re.I),
]

_CUSTOMER_PATTERNS = [
    re.compile(
        r"(?:bill\s*to|billed\s*to|customer(?:\s*name)?|client(?:\s*name)?|sold\s*to|ship\s*to|to)\s*[:#-]\s*(.+)",
        re.I,
    ),
]

_AMOUNT_REGEX = r"([\(]?(?:US\$|USD|EUR|GBP|BDT|CAD|AUD|INR|TK|[€£৳₹¥$])?\s*-?\d[\d,]*(?:\.\d{1,2})?[\)]?)"

_SUBTOTAL_PATTERN = re.compile(
    r"(?:sub[\s-]*total|net\s*amount|merchandise\s*total)\s*[:#-]?\s*" + _AMOUNT_REGEX, re.I
)
_TAX_PATTERN = re.compile(
    r"(?:(?:sales\s*)?tax|vat|gst)(?:\s*\([^)]*\))?(?:\s*\d+(?:\.\d+)?%)?\s*[:#-]?\s*" + _AMOUNT_REGEX,
    re.I,
)
_TOTAL_PATTERNS = [
    re.compile(
        r"(?:grand\s*total|total\s*amount(?:\s*due)?|amount\s*due|balance\s*due|invoice\s*total|total\s*payable)\s*[:#-]?\s*"
        + _AMOUNT_REGEX,
        re.I,
    ),
    re.compile(r"(?:^|\n)\s*total\s*[:#-]?\s*" + _AMOUNT_REGEX, re.I),
]


def _clean_party_name(raw: str) -> Optional[str]:
    val = re.split(r"\s{2,}|\||invoice\s*(?:no|#|date)|date\s*:", raw, maxsplit=1, flags=re.I)[0]
    val = val.strip(" :-|\t\r\n")
    if not val or len(val) < 2 or val.lower() in ("n/a", "none", "null", "unknown"):
        return None
    return val[:140]


def _extract_line_items_heuristic(text: str) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    # Pattern A: "Description | Qty | Unit Price | Amount" or multi-space tabular rows
    row_regex = re.compile(
        r"^(?P<desc>[A-Za-z][A-Za-z0-9\s,&./()\-]{2,80}?)\s+"
        r"(?P<qty>\d+(?:\.\d+)?)\s+"
        r"(?:US\$|USD|EUR|GBP|BDT|[€£৳$])?(?P<unit>\d[\d,]*(?:\.\d{1,2})?)\s+"
        r"(?:US\$|USD|EUR|GBP|BDT|[€£৳$])?(?P<amt>\d[\d,]*(?:\.\d{1,2})?)$"
    )
    # Pattern B: "1. Widget Services - Qty: 3 x $120.00 = $360.00"
    verbose_regex = re.compile(
        r"^(?:\d+[.)]\s*)?(?P<desc>[A-Za-z][A-Za-z0-9\s,&./()\-]{2,80}?)\s*[-–|]\s*"
        r"(?:qty\s*[:=]?\s*)?(?P<qty>\d+(?:\.\d+)?)\s*[x×*]\s*"
        r"(?:US\$|USD|EUR|GBP|BDT|[€£৳$])?(?P<unit>\d[\d,]*(?:\.\d{1,2})?)\s*[=|]\s*"
        r"(?:US\$|USD|EUR|GBP|BDT|[€£৳$])?(?P<amt>\d[\d,]*(?:\.\d{1,2})?)$",
        re.I,
    )
    # Pattern C: Pipe-delimited table rows
    pipe_regex = re.compile(
        r"^(?P<desc>[^|]{2,80}?)\s*\|\s*(?P<qty>\d+(?:\.\d+)?)\s*\|\s*"
        r"(?:US\$|USD|EUR|GBP|BDT|[€£৳$])?(?P<unit>\d[\d,]*(?:\.\d{1,2})?)\s*\|\s*"
        r"(?:US\$|USD|EUR|GBP|BDT|[€£৳$])?(?P<amt>\d[\d,]*(?:\.\d{1,2})?)$"
    )

    skip_headers = ("subtotal", "sub-total", "tax", "vat", "gst", "total", "amount due", "balance", "invoice")

    for ln in lines:
        low = ln.lower()
        if any(low.startswith(h) for h in skip_headers):
            continue
        m = pipe_regex.match(ln) or verbose_regex.match(ln) or row_regex.match(ln)
        if m:
            desc = m.group("desc").strip(" -|.")
            if desc.lower() in ("description", "item", "service", "product"):
                continue
            items.append(
                {
                    "description": desc,
                    "quantity": parse_number(m.group("qty")),
                    "unit_price": parse_number(m.group("unit")),
                    "amount": parse_number(m.group("amt")),
                }
            )
    return items


def heuristic_extract_from_text(text: str) -> Dict[str, Any]:
    invoice_number: Optional[str] = None
    for pat in _INV_NUM_PATTERNS:
        m = pat.search(text)
        if m:
            cand = m.group(1).strip().rstrip(".,;:")
            if cand.lower() not in ("date", "number", "no", "id", "total"):
                invoice_number = cand
                break

    invoice_date: Optional[str] = None
    date_valid = False
    for pat in _DATE_PATTERNS:
        m = pat.search(text)
        if m:
            invoice_date, date_valid = parse_date_iso(m.group(1))
            break

    supplier_name: Optional[str] = None
    for pat in _SUPPLIER_PATTERNS:
        m = pat.search(text)
        if m:
            supplier_name = _clean_party_name(m.group(1))
            if supplier_name:
                break

    customer_name: Optional[str] = None
    for pat in _CUSTOMER_PATTERNS:
        m = pat.search(text)
        if m:
            customer_name = _clean_party_name(m.group(1))
            if customer_name:
                break

    # If supplier still missing, check if first non-header line looks like a company letterhead
    if supplier_name is None:
        for ln in text.splitlines()[:5]:
            s = ln.strip()
            if (
                s
                and not s.startswith("---")
                and not re.match(r"^(?:tax\s+)?invoice\b|receipt\b|bill\b|page\s+\d", s, re.I)
                and any(
                    kw in s.lower()
                    for kw in ("ltd", "llc", "inc", "corp", "co.", "limited", "solutions", "care", "services", "medical", "logistics", "systems", "group", "technologies", "tech", "supplies")
                )
            ):
                supplier_name = _clean_party_name(s)
                break

    subtotal: Optional[float] = None
    m_sub = _SUBTOTAL_PATTERN.search(text)
    if m_sub:
        subtotal = parse_number(m_sub.group(1))

    tax: Optional[float] = None
    m_tax = _TAX_PATTERN.search(text)
    if m_tax:
        tax = parse_number(m_tax.group(1))

    total: Optional[float] = None
    for pat in _TOTAL_PATTERNS:
        matches = list(pat.finditer(text))
        if matches:
            total = parse_number(matches[-1].group(1))
            if total is not None:
                break

    currency = detect_currency(text)
    line_items = _extract_line_items_heuristic(text)

    fields = {
        "invoice_number": invoice_number,
        "invoice_date": invoice_date,
        "supplier_name": supplier_name,
        "customer_name": customer_name,
        "subtotal": subtotal,
        "tax": tax,
        "total": total,
        "currency": currency,
    }
    confidences: Dict[str, float] = {}
    uncertain: List[str] = []
    for k, v in fields.items():
        if v is None:
            confidences[k] = 0.0
            uncertain.append(k)
        elif k == "invoice_date" and not date_valid:
            confidences[k] = 0.45
            uncertain.append(k)
        else:
            confidences[k] = 0.92

    return {
        **fields,
        "line_items": line_items,
        "field_confidences": confidences,
        "uncertain_fields": uncertain,
    }


# ------------------------------------------------------------------
# Spreadsheet / CSV Row Extractor
# ------------------------------------------------------------------
COLUMN_ALIASES: Dict[str, Tuple[str, ...]] = {
    "invoice_number": ("invoice_number", "invoice no", "invoice_no", "inv_no", "inv #", "invoice #", "invoice id", "invoice_id", "invoice"),
    "invoice_date": ("invoice_date", "invoice date", "date", "issue_date", "issue date", "bill_date"),
    "supplier_name": ("supplier_name", "supplier", "vendor", "vendor_name", "seller", "from"),
    "customer_name": ("customer_name", "customer", "client", "client_name", "bill_to", "bill to", "buyer"),
    "subtotal": ("subtotal", "sub_total", "sub total", "net_amount", "net amount"),
    "tax": ("tax", "vat", "gst", "tax_amount", "tax amount"),
    "total": ("total", "total_amount", "total amount", "grand_total", "grand total", "amount_due", "invoice_total"),
    "currency": ("currency", "curr", "ccy"),
    "description": ("description", "item", "item_description", "product", "service", "line_item"),
    "quantity": ("quantity", "qty", "units", "count"),
    "unit_price": ("unit_price", "unit price", "rate", "price"),
    "line_amount": ("line_amount", "line amount", "amount", "line_total", "line total"),
}


def _map_columns(row_keys: List[str]) -> Dict[str, str]:
    mapping: Dict[str, str] = {}
    normalized_keys = {re.sub(r"[\s_\-]+", " ", k.lower()).strip(): k for k in row_keys}
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            norm_alias = re.sub(r"[\s_\-]+", " ", alias.lower()).strip()
            if norm_alias in normalized_keys:
                mapping[canonical] = normalized_keys[norm_alias]
                break
    return mapping


def extract_invoices_from_spreadsheet(ingested: IngestedDocument) -> List[ExtractedInvoiceData]:
    """
    Parse structured rows across all sheets in Excel/CSV workbooks.
    Groups line-item rows belonging to the same invoice_number without fabricating missing cells.
    """
    grouped: Dict[str, ExtractedInvoiceData] = {}
    order: List[str] = []
    anon_idx = 0

    for page in ingested.pages:
        if not page.rows:
            continue
        all_keys: List[str] = []
        for r in page.rows:
            for k in r.keys():
                if k not in all_keys:
                    all_keys.append(k)
        col_map = _map_columns(all_keys)
        if not col_map:
            continue

        for row in page.rows:
            raw_inv = row.get(col_map["invoice_number"]) if "invoice_number" in col_map else None
            inv_num = str(raw_inv).strip() if raw_inv is not None and str(raw_inv).strip() else None

            key = inv_num or f"__row_{page.page_number}_{anon_idx}"
            if inv_num is None:
                anon_idx += 1

            raw_date = row.get(col_map["invoice_date"]) if "invoice_date" in col_map else None
            parsed_date, date_ok = parse_date_iso(raw_date)

            supplier = row.get(col_map["supplier_name"]) if "supplier_name" in col_map else None
            supplier_str = str(supplier).strip() if supplier is not None and str(supplier).strip() else None

            customer = row.get(col_map["customer_name"]) if "customer_name" in col_map else None
            customer_str = str(customer).strip() if customer is not None and str(customer).strip() else None

            subtotal = parse_number(row.get(col_map["subtotal"])) if "subtotal" in col_map else None
            tax = parse_number(row.get(col_map["tax"])) if "tax" in col_map else None
            total = parse_number(row.get(col_map["total"])) if "total" in col_map else None

            raw_curr = row.get(col_map["currency"]) if "currency" in col_map else None
            curr_str = str(raw_curr).strip().upper() if raw_curr is not None and str(raw_curr).strip() else None
            if curr_str and curr_str in CURRENCY_SYMBOL_MAP:
                curr_str = CURRENCY_SYMBOL_MAP[curr_str]

            if key not in grouped:
                uncertain: List[str] = []
                confs: Dict[str, float] = {}
                for fname, val in (
                    ("invoice_number", inv_num),
                    ("invoice_date", parsed_date),
                    ("supplier_name", supplier_str),
                    ("customer_name", customer_str),
                    ("subtotal", subtotal),
                    ("tax", tax),
                    ("total", total),
                    ("currency", curr_str),
                ):
                    if val is None:
                        confs[fname] = 0.0
                        uncertain.append(fname)
                    elif fname == "invoice_date" and not date_ok:
                        confs[fname] = 0.45
                        uncertain.append(fname)
                    else:
                        confs[fname] = 0.99

                grouped[key] = ExtractedInvoiceData(
                    invoice_number=inv_num,
                    invoice_date=parsed_date,
                    supplier_name=supplier_str,
                    customer_name=customer_str,
                    subtotal=subtotal,
                    tax=tax,
                    total=total,
                    currency=curr_str,
                    line_items=[],
                    field_confidences=confs,
                    uncertain_fields=uncertain,
                    source_pages=[page.page_number],
                    extraction_provider="spreadsheet_parser",
                )
                order.append(key)
            else:
                existing = grouped[key]
                if page.page_number not in existing.source_pages:
                    existing.source_pages.append(page.page_number)
                if existing.subtotal is None and subtotal is not None:
                    existing.subtotal = subtotal
                if existing.tax is None and tax is not None:
                    existing.tax = tax
                if existing.total is None and total is not None:
                    existing.total = total

            # Attach line item if row has line-item columns
            desc = row.get(col_map["description"]) if "description" in col_map else None
            qty = parse_number(row.get(col_map["quantity"])) if "quantity" in col_map else None
            unit_p = parse_number(row.get(col_map["unit_price"])) if "unit_price" in col_map else None
            line_amt = parse_number(row.get(col_map["line_amount"])) if "line_amount" in col_map else None

            if any(x is not None for x in (desc, qty, unit_p, line_amt)):
                grouped[key].line_items.append(
                    ExtractedLineItem(
                        description=str(desc).strip() if desc is not None else None,
                        quantity=qty,
                        unit_price=unit_p,
                        amount=line_amt,
                    )
                )

    return [grouped[k] for k in order]


# ------------------------------------------------------------------
# Multi-page PDF Invoice Segmentation & Groundedness Verification
# ------------------------------------------------------------------
def segment_pages_into_invoices(pages: List[PageContent]) -> List[Tuple[List[int], str]]:
    """
    Split a multi-page (or 1,000-page) PDF into logical invoice chunks.
    When a new distinct invoice number appears on a later page, start a new chunk.
    """
    if not pages:
        return []
    if len(pages) == 1:
        return [([pages[0].page_number], pages[0].text)]

    chunks: List[Tuple[List[int], List[str]]] = []
    current_inv_num: Optional[str] = None

    for page in pages:
        found_inv: Optional[str] = None
        for pat in _INV_NUM_PATTERNS:
            m = pat.search(page.text)
            if m:
                found_inv = m.group(1).strip().upper()
                break

        starts_new = False
        if not chunks:
            starts_new = True
        elif found_inv and current_inv_num and found_inv != current_inv_num:
            starts_new = True
        elif found_inv and not current_inv_num and len(chunks[-1][0]) >= 1:
            starts_new = True

        if starts_new:
            chunks.append(([page.page_number], [page.text]))
            current_inv_num = found_inv
        else:
            chunks[-1][0].append(page.page_number)
            chunks[-1][1].append(page.text)
            if found_inv and not current_inv_num:
                current_inv_num = found_inv

    return [(pnums, "\n\n".join(texts)) for pnums, texts in chunks]


def verify_groundedness(data: ExtractedInvoiceData, source_text: str) -> ExtractedInvoiceData:
    """
    Post-extraction anti-hallucination guard:
    Verify LLM-extracted invoice_number and monetary amounts actually appear in source_text.
    If an LLM invents a number not present in the source text, null it and flag as uncertain.
    """
    compact_source = re.sub(r"[\s,]", "", source_text.lower())

    if data.invoice_number:
        compact_inv = re.sub(r"[\s\-]", "", data.invoice_number.lower())
        compact_src_nodash = compact_source.replace("-", "")
        if compact_inv and compact_inv not in compact_src_nodash:
            logger.warning("Hallucination guard nulled ungrounded invoice_number=%s", data.invoice_number)
            data.invoice_number = None
            data.field_confidences["invoice_number"] = 0.0
            if "invoice_number" not in data.uncertain_fields:
                data.uncertain_fields.append("invoice_number")

    for num_field in ("subtotal", "tax", "total"):
        val = getattr(data, num_field)
        if val is None:
            continue
        candidates = {
            f"{val:.2f}",
            f"{val:.1f}",
            str(int(val)) if float(val).is_integer() else f"{val:g}",
        }
        if not any(c in compact_source for c in candidates):
            logger.warning("Hallucination guard nulled ungrounded %s=%s", num_field, val)
            setattr(data, num_field, None)
            data.field_confidences[num_field] = 0.0
            if num_field not in data.uncertain_fields:
                data.uncertain_fields.append(num_field)

    return data


class InvoiceExtractor:
    def __init__(self, llm_provider: Optional[BaseLLMProvider] = None) -> None:
        self.llm_provider = llm_provider or get_llm_provider()
        self._fallback = HeuristicLLMProvider()

    def extract_document(self, ingested: IngestedDocument) -> List[ExtractedInvoiceData]:
        if ingested.file_type in ("spreadsheet", "csv"):
            records = extract_invoices_from_spreadsheet(ingested)
            if records:
                return records
            # Fallback to text extraction if spreadsheet didn't match tabular columns

        chunks = segment_pages_into_invoices(ingested.pages)
        results: List[ExtractedInvoiceData] = []

        for page_nums, chunk_text in chunks:
            if not chunk_text.strip():
                results.append(
                    ExtractedInvoiceData(
                        source_pages=page_nums,
                        uncertain_fields=[
                            "invoice_number",
                            "invoice_date",
                            "supplier_name",
                            "customer_name",
                            "subtotal",
                            "tax",
                            "total",
                            "currency",
                        ],
                        extraction_provider=self.llm_provider.name,
                    )
                )
                continue

            results.append(self.extract_from_text(chunk_text, source_pages=page_nums))

        return results

    def extract_from_text(
        self,
        text: str,
        source_pages: Optional[List[int]] = None,
    ) -> ExtractedInvoiceData:
        provider_used = self.llm_provider.name
        try:
            raw = self.llm_provider.extract_invoice_json(text)
        except Exception as exc:
            logger.warning(
                "LLM provider '%s' failed (%s); falling back to heuristic extractor.",
                self.llm_provider.name,
                exc,
            )
            raw = self._fallback.extract_invoice_json(text)
            provider_used = f"{self.llm_provider.name}->heuristic"

        return self._normalize_raw(raw, text, source_pages or [1], provider_used)

    def _normalize_raw(
        self,
        raw: Dict[str, Any],
        source_text: str,
        source_pages: List[int],
        provider_used: str,
    ) -> ExtractedInvoiceData:
        date_val, date_ok = parse_date_iso(raw.get("invoice_date"))
        raw_items = raw.get("line_items") or []
        items: List[ExtractedLineItem] = []
        if isinstance(raw_items, list):
            for it in raw_items:
                if not isinstance(it, dict):
                    continue
                items.append(
                    ExtractedLineItem(
                        description=str(it["description"]).strip() if it.get("description") else None,
                        quantity=parse_number(it.get("quantity")),
                        unit_price=parse_number(it.get("unit_price")),
                        amount=parse_number(it.get("amount")),
                    )
                )

        curr = raw.get("currency")
        if curr is not None:
            curr = str(curr).strip().upper()
            curr = CURRENCY_SYMBOL_MAP.get(curr, curr if re.fullmatch(r"[A-Z]{3}", curr) else None)

        uncertain = list(raw.get("uncertain_fields") or [])
        if date_val and not date_ok and "invoice_date" not in uncertain:
            uncertain.append("invoice_date")

        raw_confs = raw.get("field_confidences") or {}
        confs: Dict[str, float] = {}
        for k, v in raw_confs.items():
            num = parse_number(v)
            if num is not None:
                confs[str(k)] = max(0.0, min(1.0, float(num)))

        inv_num = raw.get("invoice_number")
        inv_num_str = str(inv_num).strip() if inv_num is not None and str(inv_num).strip() else None

        supplier = raw.get("supplier_name")
        supplier_str = str(supplier).strip() if supplier is not None and str(supplier).strip() else None

        customer = raw.get("customer_name")
        customer_str = str(customer).strip() if customer is not None and str(customer).strip() else None

        data = ExtractedInvoiceData(
            invoice_number=inv_num_str,
            invoice_date=date_val,
            supplier_name=supplier_str,
            customer_name=customer_str,
            subtotal=parse_number(raw.get("subtotal")),
            tax=parse_number(raw.get("tax")),
            total=parse_number(raw.get("total")),
            currency=curr,
            line_items=items,
            field_confidences=confs,
            uncertain_fields=sorted(set(uncertain)),
            source_pages=source_pages,
            extraction_provider=provider_used,
        )
        return verify_groundedness(data, source_text)
