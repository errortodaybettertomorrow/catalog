from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


ENV_FILE_NAME = ".env"


@dataclass(frozen=True)
class ServerConfig:
    host: str
    port: int
    api_prefix: str
    store_path: Path
    auth_token: str | None
    cors_origins: tuple[str, ...]
    openai_api_key: str | None
    openai_api_base_url: str | None
    openai_model_main: str | None
    openai_model_ocr: str | None
    openai_timeout_seconds: int
    openai_ocr_max_pages: int
    openai_ocr_render_dpi: int
    pdf_preview_render_dpi: int
    default_template_id: str | None
    asset_store_path: Path
    asset_base_url: str | None


def load_env_file() -> None:
    env_path = project_root() / ENV_FILE_NAME
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key and key not in os.environ:
            os.environ[key] = value.strip().strip('"').strip("'")


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def get_config() -> ServerConfig:
    load_env_file()

    host = required_env("CATALOG_BACKEND_HOST")
    port = parse_port(required_env("CATALOG_BACKEND_PORT"))
    api_prefix = normalize_prefix(os.getenv("CATALOG_API_PREFIX", "/api"))
    store_path = configured_store_path()
    cors_origins = tuple(
        item.strip()
        for item in os.getenv("CATALOG_CORS_ORIGINS", "").split(",")
        if item.strip()
    )

    return ServerConfig(
        host=host,
        port=port,
        api_prefix=api_prefix,
        store_path=store_path,
        auth_token=os.getenv("CATALOG_API_TOKEN") or None,
        cors_origins=cors_origins,
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        openai_api_base_url=os.getenv("OPENAI_API_BASE_URL") or None,
        openai_model_main=os.getenv("OPENAI_MODEL_MAIN") or None,
        openai_model_ocr=os.getenv("OPENAI_MODEL_OCR") or None,
        openai_timeout_seconds=parse_positive_int(
            os.getenv("OPENAI_API_TIMEOUT_SECONDS", "30"),
            "OPENAI_API_TIMEOUT_SECONDS",
        ),
        openai_ocr_max_pages=parse_positive_int(
            os.getenv("OPENAI_OCR_MAX_PAGES", "3"),
            "OPENAI_OCR_MAX_PAGES",
        ),
        openai_ocr_render_dpi=parse_positive_int(
            os.getenv("OPENAI_OCR_RENDER_DPI", "150"),
            "OPENAI_OCR_RENDER_DPI",
        ),
        pdf_preview_render_dpi=parse_positive_int(
            os.getenv("CATALOG_PDF_PREVIEW_RENDER_DPI", "120"),
            "CATALOG_PDF_PREVIEW_RENDER_DPI",
        ),
        default_template_id=os.getenv("CATALOG_DEFAULT_TEMPLATE_ID") or None,
        asset_store_path=configured_asset_store_path(),
        asset_base_url=os.getenv("CATALOG_ASSET_BASE_URL") or None,
    )


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} must be configured.")
    return value


def parse_port(value: str) -> int:
    try:
        port = int(value)
    except ValueError as exc:
        raise RuntimeError("CATALOG_BACKEND_PORT must be a valid integer.") from exc
    if port < 1 or port > 65535:
        raise RuntimeError("CATALOG_BACKEND_PORT must be between 1 and 65535.")
    return port


def parse_positive_int(value: str, name: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a valid integer.") from exc
    if parsed < 1:
        raise RuntimeError(f"{name} must be greater than zero.")
    return parsed


def normalize_prefix(value: str) -> str:
    stripped = value.strip().strip("/")
    return f"/{stripped}" if stripped else ""


def configured_store_path() -> Path:
    configured = os.getenv("CATALOG_STORE_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
        return path if path.is_absolute() else project_root() / path
    return project_root() / ".catalog_store" / "catalogs.json"


def configured_asset_store_path() -> Path:
    configured = os.getenv("CATALOG_ASSET_STORE_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
        return path if path.is_absolute() else project_root() / path
    return project_root() / ".catalog_store" / "assets"
