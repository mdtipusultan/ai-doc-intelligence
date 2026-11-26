from __future__ import annotations

import secrets
from typing import Optional

from fastapi import Header, HTTPException, status

from app.config import get_settings


def verify_api_key(x_api_key: Optional[str] = Header(default=None)) -> None:
    """
    Optional API-key guard: active whenever API_KEY is configured in environment.
    Uses constant-time comparison to prevent timing side-channels.
    """
    settings = get_settings()
    if not settings.api_key:
        return
    if not x_api_key or not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-Key header.",
        )
