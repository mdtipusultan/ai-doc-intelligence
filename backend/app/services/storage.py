from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Set, Tuple

from app.config import get_settings

ALLOWED_EXTENSIONS: Set[str] = {
    ".pdf",
    ".jpg",
    ".jpeg",
    ".png",
    ".tif",
    ".tiff",
    ".xlsx",
    ".xls",
    ".csv",
}

EXTENSION_TO_MIME: Dict[str, str] = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".csv": "text/csv",
}

EXTENSION_TO_TYPE: Dict[str, str] = {
    ".pdf": "pdf",
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".tif": "image",
    ".tiff": "image",
    ".xlsx": "spreadsheet",
    ".xls": "spreadsheet",
    ".csv": "csv",
}

# Magic byte signatures for security validation (CSV is plain text)
MAGIC_PREFIXES: Dict[str, Tuple[bytes, ...]] = {
    ".pdf": (b"%PDF-",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".tif": (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"),
    ".tiff": (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"),
    ".xlsx": (b"PK\x03\x04", b"PK\x05\x06"),
    ".xls": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",),
}


class StorageValidationError(ValueError):
    """Raised when an uploaded file fails security or format validation."""


@dataclass
class StoredFile:
    original_filename: str
    safe_filename: str
    storage_path: Path
    extension: str
    file_type: str
    mime_type: str
    file_size_bytes: int
    sha256: str
    magic_valid: bool


def sanitize_filename(filename: str) -> str:
    """Strip directory components and dangerous characters to prevent path traversal."""
    base = Path(filename or "upload").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    return cleaned[:180] or "document"


def check_magic_bytes(extension: str, content: bytes) -> bool:
    """Verify binary signature matches declared extension (soft check so corrupted files can still be logged)."""
    if extension == ".csv":
        # Reject binary null bytes in CSV
        return b"\x00" not in content[:2048]
    prefixes = MAGIC_PREFIXES.get(extension)
    if not prefixes:
        return True
    return any(content.startswith(p) for p in prefixes)


def save_uploaded_bytes(
    filename: str,
    content: bytes,
    upload_dir: Path | None = None,
) -> StoredFile:
    settings = get_settings()
    target_dir = upload_dir or settings.upload_path
    target_dir.mkdir(parents=True, exist_ok=True)

    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise StorageValidationError(
            f"Unsupported file extension '{ext or '(none)'}'. "
            f"Supported formats: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    size_bytes = len(content)
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if size_bytes == 0:
        raise StorageValidationError("Uploaded file is empty (0 bytes).")
    if size_bytes > max_bytes:
        raise StorageValidationError(
            f"File exceeds maximum allowed size of {settings.max_upload_mb} MB."
        )

    digest = hashlib.sha256(content).hexdigest()
    unique_name = f"{uuid.uuid4().hex}_{safe_name}"
    dest = (target_dir / unique_name).resolve()

    # Path traversal defense-in-depth
    if target_dir.resolve() not in dest.parents:
        raise StorageValidationError("Resolved storage path escaped upload directory.")

    dest.write_bytes(content)

    return StoredFile(
        original_filename=Path(filename or safe_name).name,
        safe_filename=safe_name,
        storage_path=dest,
        extension=ext,
        file_type=EXTENSION_TO_TYPE[ext],
        mime_type=EXTENSION_TO_MIME[ext],
        file_size_bytes=size_bytes,
        sha256=digest,
        magic_valid=check_magic_bytes(ext, content),
    )
