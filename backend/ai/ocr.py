from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

try:
    import fitz
except ImportError:
    fitz = None

try:
    from openai import OpenAI, OpenAIError
except ImportError:
    OpenAI = None  # type: ignore[assignment]

    class OpenAIError(Exception):
        pass


@dataclass(frozen=True)
class OcrSettings:
    api_key: str | None
    api_base_url: str | None
    model_name: str | None
    timeout_seconds: int
    max_pages: int
    render_dpi: int

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.api_base_url and self.model_name)


def extract_pdf_text_with_openai_ocr(
    content: bytes,
    settings: OcrSettings | None,
) -> str | None:
    if not settings or not settings.enabled or fitz is None or OpenAI is None:
        return None

    client = OpenAI(
        api_key=settings.api_key,
        base_url=settings.api_base_url.rstrip("/"),
        timeout=settings.timeout_seconds,
    )

    page_images = render_pdf_pages(content, settings.max_pages, settings.render_dpi)
    extracted_pages: list[str] = []
    for page_number, image_bytes in page_images:
        try:
            response = client.responses.create(
                model=settings.model_name,
                store=False,
                input=[
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "input_text",
                                "text": (
                                    "Extract all readable catalog text from this scanned PDF page. "
                                    "Preserve headings, specification labels, units, and list items. "
                                    "Return plain text only."
                                ),
                            },
                            {
                                "type": "input_image",
                                "image_url": image_data_url(image_bytes),
                            },
                        ],
                    }
                ],
            )
        except OpenAIError:
            return None

        page_text = response_text(response)
        if page_text:
            extracted_pages.append(f"Page {page_number}\n{page_text.strip()}")

    return "\n\n".join(extracted_pages).strip() or None


def render_pdf_pages(
    content: bytes,
    max_pages: int,
    render_dpi: int,
) -> list[tuple[int, bytes]]:
    if fitz is None:
        return []

    scale = render_dpi / 72
    matrix = fitz.Matrix(scale, scale)
    rendered: list[tuple[int, bytes]] = []
    document = fitz.open(stream=content, filetype="pdf")
    try:
        for index in range(min(max_pages, document.page_count)):
            page = document[index]
            pixmap = page.get_pixmap(matrix=matrix, alpha=False)
            rendered.append((index + 1, pixmap.tobytes("png")))
    finally:
        document.close()
    return rendered


def image_data_url(image_bytes: bytes) -> str:
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def response_text(payload: Any) -> str:
    direct_text = field_value(payload, "output_text")
    if isinstance(direct_text, str) and direct_text.strip():
        return direct_text

    for item in field_value(payload, "output", []):
        for content in field_value(item, "content", []):
            if field_value(content, "type") == "output_text" and field_value(content, "text"):
                return str(field_value(content, "text"))
    return ""


def field_value(source: Any, key: str, default: Any = "") -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)
