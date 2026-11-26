from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

EXTRACTION_SYSTEM_PROMPT = """You are a precision financial document extraction engine.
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
}"""

EXTRACTION_USER_TEMPLATE = """Extract structured invoice information from the following document text.
Remember: return null for any missing or uncertain field. Never fabricate values.

DOCUMENT TEXT:
\"\"\"
{text}
\"\"\""""


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    # Extract outermost JSON object if wrapped in prose
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


class BaseLLMProvider(ABC):
    name: str = "base"

    @abstractmethod
    def extract_invoice_json(self, text: str) -> Dict[str, Any]:
        """Extract raw structured invoice dictionary from text."""


class GeminiLLMProvider(BaseLLMProvider):
    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout: float = 45.0) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def extract_invoice_json(self, text: str) -> Dict[str, Any]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        payload = {
            "system_instruction": {"parts": [{"text": EXTRACTION_SYSTEM_PROMPT}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [{"text": EXTRACTION_USER_TEMPLATE.format(text=text[:24000])}],
                }
            ],
            "generationConfig": {
                "temperature": 0.0,
                "responseMimeType": "application/json",
            },
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        return json.loads(_strip_json_fences(raw_text))


class OpenAILLMProvider(BaseLLMProvider):
    name = "openai"

    def __init__(self, api_key: str, model: str, timeout: float = 45.0) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def extract_invoice_json(self, text: str) -> Dict[str, Any]:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {"Authorization": f"Bearer {self.api_key}"}
        payload = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": EXTRACTION_USER_TEMPLATE.format(text=text[:24000]),
                },
            ],
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        raw_text = data["choices"][0]["message"]["content"]
        return json.loads(_strip_json_fences(raw_text))


class OllamaLLMProvider(BaseLLMProvider):
    name = "ollama"

    def __init__(self, base_url: str, model: str, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

    def extract_invoice_json(self, text: str) -> Dict[str, Any]:
        url = f"{self.base_url}/api/chat"
        payload = {
            "model": self.model,
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.0},
            "messages": [
                {"role": "system", "content": EXTRACTION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": EXTRACTION_USER_TEMPLATE.format(text=text[:18000]),
                },
            ],
        }
        with httpx.Client(timeout=self.timeout) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
        raw_text = data["message"]["content"]
        return json.loads(_strip_json_fences(raw_text))


class HeuristicLLMProvider(BaseLLMProvider):
    """
    Deterministic, zero-hallucination rule-based extractor used:
      - In offline / CI / automated test environments without external API keys
      - As a resilient automatic fallback if an external LLM API times out or rate-limits
    """

    name = "heuristic"

    def extract_invoice_json(self, text: str) -> Dict[str, Any]:
        from app.services.extraction import heuristic_extract_from_text

        return heuristic_extract_from_text(text)


def get_llm_provider(provider_override: Optional[str] = None) -> BaseLLMProvider:
    settings = get_settings()
    choice = (provider_override or settings.llm_provider).lower()

    if choice == "gemini":
        if not settings.gemini_api_key:
            logger.warning("GEMINI_API_KEY not set; falling back to heuristic extractor.")
            return HeuristicLLMProvider()
        return GeminiLLMProvider(
            settings.gemini_api_key, settings.gemini_model, settings.llm_timeout_seconds
        )

    if choice == "openai":
        if not settings.openai_api_key:
            logger.warning("OPENAI_API_KEY not set; falling back to heuristic extractor.")
            return HeuristicLLMProvider()
        return OpenAILLMProvider(
            settings.openai_api_key, settings.openai_model, settings.llm_timeout_seconds
        )

    if choice == "ollama":
        return OllamaLLMProvider(
            settings.ollama_base_url, settings.ollama_model, settings.llm_timeout_seconds
        )

    if choice == "heuristic":
        return HeuristicLLMProvider()

    # Auto-detect best configured provider
    if settings.gemini_api_key:
        return GeminiLLMProvider(
            settings.gemini_api_key, settings.gemini_model, settings.llm_timeout_seconds
        )
    if settings.openai_api_key:
        return OpenAILLMProvider(
            settings.openai_api_key, settings.openai_model, settings.llm_timeout_seconds
        )
    return HeuristicLLMProvider()


# ------------------------------------------------------------------
# Embedding Providers (for pgvector & local cosine semantic search)
# ------------------------------------------------------------------
class EmbeddingProvider:
    """
    Generates normalized fixed-dimension embeddings (default 384d).
    Supports Gemini / OpenAI / Ollama when API keys are present, plus a
    deterministic hybrid word + character-trigram semantic projection vector
    that works offline with zero downloads and strong lexical/morphological similarity.
    """

    def __init__(self, dim: Optional[int] = None, provider: Optional[str] = None) -> None:
        settings = get_settings()
        self.dim = dim or settings.embedding_dim
        self.provider = (provider or settings.embedding_provider).lower()
        self.settings = settings

    def embed(self, text: str) -> List[float]:
        clean = (text or "").strip()
        if not clean:
            return [0.0] * self.dim

        if self.provider in ("auto", "gemini") and self.settings.gemini_api_key:
            try:
                return self._embed_gemini(clean)
            except Exception as exc:
                logger.warning("Gemini embedding failed (%s); falling back to local_hash.", exc)

        if self.provider in ("auto", "openai") and self.settings.openai_api_key:
            try:
                return self._embed_openai(clean)
            except Exception as exc:
                logger.warning("OpenAI embedding failed (%s); falling back to local_hash.", exc)

        return self._embed_local_hash(clean)

    def _embed_gemini(self, text: str) -> List[float]:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"text-embedding-004:embedContent?key={self.settings.gemini_api_key}"
        )
        payload = {
            "model": "models/text-embedding-004",
            "content": {"parts": [{"text": text[:8000]}]},
            "outputDimensionality": self.dim,
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            vec = resp.json()["embedding"]["values"]
        return _resize_and_normalize(vec, self.dim)

    def _embed_openai(self, text: str) -> List[float]:
        url = "https://api.openai.com/v1/embeddings"
        headers = {"Authorization": f"Bearer {self.settings.openai_api_key}"}
        payload = {
            "model": "text-embedding-3-small",
            "input": text[:8000],
            "dimensions": self.dim,
        }
        with httpx.Client(timeout=20.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            vec = resp.json()["data"][0]["embedding"]
        return _resize_and_normalize(vec, self.dim)

    def _embed_local_hash(self, text: str) -> List[float]:
        """
        Feature-hashing embedding combining normalized tokens, word bigrams,
        character 3-grams, and financial domain synonyms so queries like
        'vendor medical supplies' match 'supplier healthcare consumables'.
        """
        vec = [0.0] * self.dim
        normalized = text.lower()
        tokens = re.findall(r"[a-z0-9]+", normalized)

        # Lightweight financial domain concept expansion for stronger offline semantic recall
        synonyms = {
            "vendor": ["supplier", "seller", "provider"],
            "supplier": ["vendor", "seller", "provider"],
            "client": ["customer", "buyer", "billto"],
            "customer": ["client", "buyer", "billto"],
            "receipt": ["invoice", "bill", "statement"],
            "invoice": ["receipt", "bill", "statement"],
            "vat": ["tax", "gst", "duty"],
            "tax": ["vat", "gst", "duty"],
            "medical": ["healthcare", "clinical", "hospital", "care"],
            "healthcare": ["medical", "clinical", "hospital", "care"],
            "cloud": ["hosting", "server", "saas", "infrastructure"],
            "software": ["saas", "license", "subscription", "cloud"],
            "logistics": ["freight", "shipping", "delivery", "transport"],
            "shipping": ["logistics", "freight", "delivery"],
        }

        features: List[tuple[str, float]] = []
        for idx, tok in enumerate(tokens):
            features.append((f"w:{tok}", 2.0))
            for syn in synonyms.get(tok, []):
                features.append((f"w:{syn}", 1.1))
            if idx + 1 < len(tokens):
                features.append((f"bg:{tok}_{tokens[idx + 1]}", 1.5))
            if len(tok) >= 4:
                padded = f"^{tok}$"
                for i in range(len(padded) - 2):
                    features.append((f"c3:{padded[i : i + 3]}", 0.5))

        for feat, weight in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            val = int.from_bytes(digest, "little")
            bucket = val % self.dim
            sign = 1.0 if (val >> 63) == 0 else -1.0
            vec[bucket] += sign * weight

        return _normalize(vec)


def _normalize(vec: List[float]) -> List[float]:
    norm = math.sqrt(sum(v * v for v in vec))
    if norm <= 1e-12:
        return vec
    return [round(v / norm, 6) for v in vec]


def _resize_and_normalize(vec: List[float], dim: int) -> List[float]:
    if len(vec) > dim:
        vec = vec[:dim]
    elif len(vec) < dim:
        vec = list(vec) + [0.0] * (dim - len(vec))
    return _normalize(vec)
