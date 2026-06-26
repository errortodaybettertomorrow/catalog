from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Any
from urllib.parse import quote
from uuid import uuid4


IMAGE_CONTENT_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
}

PDF_CONTENT_TYPES = {
    "application/pdf",
}


@dataclass(frozen=True)
class AssetStore:
    root_path: Path
    base_url: str | None = None

    def save_upload(
        self,
        *,
        name: str,
        content_type: str,
        content: bytes,
    ) -> dict[str, Any] | None:
        if not is_storable_attachment(name=name, content_type=content_type):
            return None

        asset_id = uuid4().hex
        suffix = safe_suffix(name, content_type)
        storage_key = f"{asset_id}{suffix}"
        self.root_path.mkdir(parents=True, exist_ok=True)
        target_path = self.root_path / storage_key
        target_path.write_bytes(content)

        metadata: dict[str, Any] = {
            "asset_id": asset_id,
            "name": sanitize_file_name(name),
            "content_type": normalized_content_type(content_type),
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "storage_key": storage_key,
        }
        if self.base_url:
            metadata["url"] = f"{self.base_url.rstrip('/')}/{quote(storage_key)}"
        return metadata


def is_image_attachment(*, name: str, content_type: str) -> bool:
    normalized_type = normalized_content_type(content_type)
    if normalized_type in IMAGE_CONTENT_TYPES:
        return True
    return PurePath(name).suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}


def is_pdf_attachment(*, name: str, content_type: str) -> bool:
    normalized_type = normalized_content_type(content_type)
    return normalized_type in PDF_CONTENT_TYPES or PurePath(name).suffix.lower() == ".pdf"


def is_storable_attachment(*, name: str, content_type: str) -> bool:
    return is_image_attachment(name=name, content_type=content_type) or is_pdf_attachment(
        name=name,
        content_type=content_type,
    )


def normalized_content_type(value: str) -> str:
    return value.lower().split(";", 1)[0].strip() or "application/octet-stream"


def safe_suffix(name: str, content_type: str) -> str:
    suffix = PurePath(name).suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".webp"}:
        return ".jpg" if suffix == ".jpeg" else suffix
    if suffix == ".pdf":
        return ".pdf"
    if normalized_content_type(content_type) == "application/pdf":
        return ".pdf"
    if normalized_content_type(content_type) == "image/jpeg":
        return ".jpg"
    if normalized_content_type(content_type) == "image/webp":
        return ".webp"
    return ".png"


def sanitize_file_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", PurePath(name).name).strip("-")
    return cleaned or "asset"
