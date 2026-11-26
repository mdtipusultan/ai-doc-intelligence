# AI Prompts & AI-Assisted Development Disclosure

## 1. Production AI Extraction Prompts

The exact system and user prompts used by `GeminiLLMProvider`, `OpenAILLMProvider`, and `OllamaLLMProvider` live in `backend/app/services/llm_providers.py`.

### System Prompt (`EXTRACTION_SYSTEM_PROMPT`)

```text
You are a precision financial document extraction engine.
Your job is to extract structured invoice data strictly from the provided document text.

CRITICAL ANTI-HALLUCINATION RULES:
1. NEVER invent, guess, or fabricate values that are not explicitly present in the document text.
2. If a field is missing, illegible, or uncertain, return null for that field and list the field name in "uncertain_fields".
3. Do NOT compute missing subtotal, tax, or total values unless they appear explicitly in the text.
4. Preserve exact numeric values as printed (converted to plain JSON numbers without currency symbols or commas).
5. Normalize invoice_date to ISO format YYYY-MM-DD only when the date is unambiguous; otherwise return the raw string and add "invoice_date" to "uncertain_fields".
6. Normalize currency to a 3-letter ISO 4217 code (e.g., USD, EUR, GBP, BDT, CAD, AUD) only when clearly indicated by code or unambiguous symbol; otherwise null.
7. Return ONLY valid JSON matching the exact schema below, with no markdown fences or extra commentary.

REQUIRED JSON SCHEMA:
{
  "invoice_number": string | null,
  "invoice_date": string | null,
  "supplier_name": string | null,
  "customer_name": string | null,
  "subtotal": number | null,
  "tax": number | null,
  "total": number | null,
  "currency": string | null,
  "line_items": [
    {
      "description": string | null,
      "quantity": number | null,
      "unit_price": number | null,
      "amount": number | null
    }
  ],
  "field_confidences": {
    "invoice_number": number,
    "invoice_date": number,
    "supplier_name": number,
    "customer_name": number,
    "subtotal": number,
    "tax": number,
    "total": number,
    "currency": number
  },
  "uncertain_fields": [string]
}
```

### User Prompt Template (`EXTRACTION_USER_TEMPLATE`)

```text
Extract structured invoice information from the following document text.
Remember: return null for any missing or uncertain field. Never fabricate values.

DOCUMENT TEXT:
"""
{text}
"""
```

### Post-LLM Anti-Hallucination Verification (`verify_groundedness`)

Even with `temperature=0.0` and strict JSON output mode, every LLM response passes through `verify_groundedness()` in `backend/app/services/extraction.py`:
- Verifies that `invoice_number` appears in the source text (ignoring punctuation/whitespace differences).
- Verifies that numeric `subtotal`, `tax`, and `total` values exist in the source text (allowing comma/decimal formatting variants).
- Any ungrounded value is automatically nulled, its confidence set to `0.0`, and the field added to `uncertain_fields` so the Validation Engine flags the record for human review.

---

## 2. Disclosure of AI-Assisted Development

In full compliance with the assignment deliverables, AI coding assistance was used during the development of this project:

- **Tools Used**: AI coding assistant (Google Antigravity / Gemini) for architectural brainstorming, boilerplate scaffolding (FastAPI routers, SQLAlchemy models, Next.js UI components, pytest fixtures), and documentation drafting.
- **Engineering Verification & Ownership**:
  - Every pipeline component (streaming PDF batching, image quality assessment & deskewing, RapidOCR integration, spreadsheet grouping, validation rules, cross-verification logic, and hybrid search) was tested empirically via `pytest` and the labeled benchmark runner.
  - All reported evaluation metrics in `evaluation/results/evaluation_report.md` and `evaluation/results/metrics.json` are **100% real measured outputs** executed locally against generated test artifacts (including real ONNX OCR inference and a real 1,000-page PDF stress test).
  - Production build validation (`next build`) and end-to-end API integration tests were run to confirm zero TypeScript, lint, or runtime failures.
