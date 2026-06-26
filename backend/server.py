from __future__ import annotations

import json
import re
from cgi import FieldStorage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import unquote, urlparse

from .ai.attachment_reader import extract_attachment_text
from .ai.ocr import OcrSettings
from .assets import AssetStore
from .config import ServerConfig, get_config
from .html_renderer import render_catalog_html
from .pdf import (
    PdfPatchError,
    read_source_pdf_asset,
    render_catalog_pdf,
    render_pdf_preview_pages,
)
from .store import AttachmentSummary, CatalogStore


class CatalogApiHandler(BaseHTTPRequestHandler):
    config: ServerConfig
    store: CatalogStore

    server_version = "CatalogApi/1.0"

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        try:
            if not self.authorized():
                return

            route = self.route_path()
            if route == "/health":
                self.write_json({"status": "ok"})
                return

            catalog_match = re.fullmatch(r"/catalog/([^/]+)", route)
            if catalog_match:
                catalog_id = unquote(catalog_match.group(1))
                catalog = self.store.get_catalog(catalog_id)
                if not catalog:
                    self.write_json(
                        {"error": f"Catalog '{catalog_id}' was not found."},
                        status=404,
                    )
                    return
                self.write_json(catalog)
                return

            versions_match = re.fullmatch(r"/catalog/([^/]+)/versions", route)
            if versions_match:
                catalog_id = unquote(versions_match.group(1))
                self.write_json({"versions": self.store.get_versions(catalog_id)})
                return

            preview_match = re.fullmatch(r"/catalog/([^/]+)/preview-html", route)
            if preview_match:
                self.handle_preview_html(unquote(preview_match.group(1)))
                return

            self.write_json({"error": "Route not found."}, status=404)
        except StopRequest:
            return

    def do_POST(self) -> None:
        try:
            if not self.authorized():
                return

            route = self.route_path()
            if route == "/catalog/update":
                self.handle_update()
                return
            if route == "/catalog/approve":
                self.handle_approve()
                return
            if route == "/catalog/submit-review":
                self.handle_transition("in_review")
                return
            if route == "/catalog/reject":
                self.handle_transition("rejected")
                return
            if route == "/catalog/release":
                self.handle_transition("released")
                return
            if route == "/catalog/export-pdf":
                self.handle_export_pdf()
                return
            if route == "/catalog/preview-pdf":
                self.handle_preview_pdf()
                return
            if route == "/catalog/preview-pages":
                self.handle_preview_pages()
                return

            self.write_json({"error": "Route not found."}, status=404)
        except StopRequest:
            return

    def handle_update(self) -> None:
        fields, attachments = self.parse_form_request()
        prompt = fields.get("prompt", "").strip()
        if not prompt:
            self.write_json({"error": "Prompt is required."}, status=400)
            return

        catalog = self.store.update_catalog(
            catalog_id=blank_to_none(fields.get("catalog_id")),
            existing_catalog=fields.get("existing_catalog", ""),
            prompt=prompt,
            attachments=attachments,
            actor=blank_to_none(self.headers.get("X-Catalog-Actor")),
        )
        self.write_json(catalog)

    def handle_approve(self) -> None:
        payload = self.parse_json_request()
        updated_catalog = str(payload.get("updated_catalog", "")).strip()
        if not updated_catalog:
            self.write_json({"error": "Updated catalog is required."}, status=400)
            return

        catalog = self.store.approve_catalog(
            catalog_id=blank_to_none(payload.get("catalog_id")),
            version_id=blank_to_none(payload.get("version_id")),
            updated_catalog=updated_catalog,
            actor=blank_to_none(self.headers.get("X-Catalog-Actor")),
        )
        self.write_json(catalog)

    def handle_transition(self, workflow_status: str) -> None:
        payload = self.parse_json_request()
        try:
            catalog = self.store.transition_catalog(
                catalog_id=blank_to_none(payload.get("catalog_id")),
                version_id=blank_to_none(payload.get("version_id")),
                workflow_status=workflow_status,
                actor=blank_to_none(self.headers.get("X-Catalog-Actor")),
                reason=blank_to_none(payload.get("reason")),
            )
        except KeyError:
            self.write_json({"error": "Catalog or version was not found."}, status=404)
            return
        except ValueError as exc:
            self.write_json({"error": str(exc)}, status=409)
            return
        self.write_json(catalog)

    def handle_export_pdf(self) -> None:
        payload = self.parse_json_request()
        updated_catalog = str(payload.get("updated_catalog", "")).strip()
        catalog_id = blank_to_none(payload.get("catalog_id"))
        structured_catalog = payload.get("structured_catalog")
        layout_preview = payload.get("layout_preview")
        field_mappings = payload.get("field_mappings")
        source_pdf = payload.get("source_pdf")
        if not updated_catalog and catalog_id:
            catalog = self.store.get_catalog(catalog_id)
            if catalog:
                updated_catalog = catalog.get("updated_catalog", "")
                structured_catalog = catalog.get("structured_catalog")
                layout_preview = catalog.get("layout_preview")
                field_mappings = catalog.get("field_mappings")
                source_pdf = catalog.get("source_pdf")
        elif catalog_id:
            catalog = self.store.get_catalog(catalog_id)
            if catalog:
                structured_catalog = structured_catalog or catalog.get("structured_catalog")
                layout_preview = layout_preview or catalog.get("layout_preview")
                field_mappings = field_mappings or catalog.get("field_mappings")
                source_pdf = source_pdf or catalog.get("source_pdf")
        if not updated_catalog:
            self.write_json({"error": "Updated catalog is required."}, status=400)
            return

        file_stem = safe_file_stem(catalog_id or payload.get("version_id") or "catalog")
        try:
            pdf = render_catalog_pdf(
                "AI Catalog Export",
                updated_catalog,
                structured_catalog if isinstance(structured_catalog, dict) else None,
                layout_preview if isinstance(layout_preview, dict) else None,
                self.config.asset_store_path,
                source_pdf if isinstance(source_pdf, dict) else None,
                field_mappings if isinstance(field_mappings, list) else None,
            )
        except PdfPatchError as exc:
            self.write_json({"error": str(exc)}, status=422)
            return
        self.send_response(200)
        self.send_cors_headers()
        self.send_header("Content-Type", "application/pdf")
        self.send_header(
            "Content-Disposition",
            f'attachment; filename="{file_stem}.pdf"',
        )
        self.send_header("Content-Length", str(len(pdf)))
        self.end_headers()
        self.wfile.write(pdf)

    def handle_preview_pdf(self) -> None:
        payload = self.parse_json_request()
        try:
            pdf = self.preview_pdf_bytes(payload)
        except StopRequest:
            return

        self.send_response(200)
        self.send_cors_headers()
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(pdf)))
        self.end_headers()
        self.wfile.write(pdf)

    def handle_preview_pages(self) -> None:
        payload = self.parse_json_request()
        try:
            pdf = self.preview_pdf_bytes(payload)
            pages = render_pdf_preview_pages(pdf, self.config.pdf_preview_render_dpi)
        except PdfPatchError as exc:
            self.write_json({"error": str(exc)}, status=422)
            return
        except StopRequest:
            return
        self.write_json({"pages": pages})

    def preview_pdf_bytes(self, payload: dict[str, Any]) -> bytes:
        catalog_id = blank_to_none(payload.get("catalog_id"))
        version_id = blank_to_none(payload.get("version_id"))
        preview_kind = str(payload.get("kind") or "after").strip().lower()
        if preview_kind not in {"before", "after"}:
            self.write_json({"error": "Preview kind must be before or after."}, status=400)
            raise StopRequest
        if not catalog_id:
            self.write_json({"error": "Catalog ID is required."}, status=400)
            raise StopRequest

        catalog = self.store.get_catalog(catalog_id)
        if not catalog:
            self.write_json({"error": f"Catalog '{catalog_id}' was not found."}, status=404)
            raise StopRequest
        catalog_payload = catalog_version_payload(catalog, version_id)

        if preview_kind == "before":
            pdf = read_source_pdf_asset(
                catalog_payload.get("source_pdf")
                if isinstance(catalog_payload.get("source_pdf"), dict)
                else None,
                self.config.asset_store_path,
            )
            if not pdf:
                self.write_json({"error": "Source PDF preview is not available."}, status=422)
                raise StopRequest
        else:
            try:
                pdf = render_catalog_pdf(
                    "Updated Catalog Preview",
                    str(catalog_payload.get("updated_catalog") or ""),
                    catalog_payload.get("structured_catalog")
                    if isinstance(catalog_payload.get("structured_catalog"), dict)
                    else None,
                    catalog_payload.get("layout_preview")
                    if isinstance(catalog_payload.get("layout_preview"), dict)
                    else None,
                    self.config.asset_store_path,
                    catalog_payload.get("source_pdf")
                    if isinstance(catalog_payload.get("source_pdf"), dict)
                    else None,
                    catalog_payload.get("field_mappings")
                    if isinstance(catalog_payload.get("field_mappings"), list)
                    else None,
                )
            except PdfPatchError as exc:
                self.write_json({"error": str(exc)}, status=422)
                raise StopRequest
        return pdf

    def handle_preview_html(self, catalog_id: str) -> None:
        catalog = self.store.get_catalog(catalog_id)
        if not catalog:
            self.write_json(
                {"error": f"Catalog '{catalog_id}' was not found."},
                status=404,
            )
            return

        html = catalog.get("html_preview")
        if not html and isinstance(catalog.get("structured_catalog"), dict):
            html = render_catalog_html(
                catalog["structured_catalog"],
                catalog.get("layout_preview")
                if isinstance(catalog.get("layout_preview"), dict)
                else None,
            )
        if not html:
            self.write_json({"error": "HTML preview is not available."}, status=404)
            return

        data = str(html).encode("utf-8")
        self.send_response(200)
        self.send_cors_headers()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def parse_json_request(self) -> dict[str, Any]:
        raw_body = self.read_body()
        if not raw_body.strip():
            return {}
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except json.JSONDecodeError:
            self.write_json({"error": "Request body must be valid JSON."}, status=400)
            raise StopRequest
        return payload if isinstance(payload, dict) else {}

    def parse_form_request(self) -> tuple[dict[str, str], list[AttachmentSummary]]:
        content_type = self.headers.get("Content-Type", "")
        if content_type.startswith("multipart/form-data"):
            return self.parse_multipart_form()
        if content_type.startswith("application/json"):
            payload = self.parse_json_request()
            return {key: str(value) for key, value in payload.items()}, []
        self.write_json(
            {"error": "Request body must be multipart form data or JSON."},
            status=415,
        )
        raise StopRequest

    def parse_multipart_form(self) -> tuple[dict[str, str], list[AttachmentSummary]]:
        form = FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": self.headers.get("Content-Type", ""),
                "CONTENT_LENGTH": self.headers.get("Content-Length", "0"),
            },
            keep_blank_values=True,
        )
        fields: dict[str, str] = {}
        attachments: list[AttachmentSummary] = []

        for key in form.keys():
            values = form[key]
            items = values if isinstance(values, list) else [values]
            for item in items:
                if item.filename:
                    content = item.file.read()
                    attachments.append(
                        AttachmentSummary(
                            name=item.filename,
                            size=len(content),
                            content_type=item.type or "application/octet-stream",
                            text=extract_attachment_text(
                                name=item.filename,
                                content_type=item.type or "application/octet-stream",
                                content=content,
                                ocr_settings=self.ocr_settings(),
                            ),
                            asset=self.asset_store().save_upload(
                                name=item.filename,
                                content_type=item.type or "application/octet-stream",
                                content=content,
                            ),
                        )
                    )
                else:
                    fields[key] = item.value

        return fields, attachments

    def read_body(self) -> bytes:
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError:
            length = 0
        return self.rfile.read(max(length, 0))

    def route_path(self) -> str:
        path = urlparse(self.path).path
        prefix = self.config.api_prefix
        if prefix and path.startswith(prefix):
            stripped = path[len(prefix) :]
            return stripped or "/"
        return path

    def authorized(self) -> bool:
        if self.route_path() == "/health" or not self.config.auth_token:
            return True
        expected = f"Bearer {self.config.auth_token}"
        if self.headers.get("Authorization") == expected:
            return True
        self.write_json({"error": "Unauthorized."}, status=401)
        return False

    def write_json(self, payload: dict[str, Any], status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_cors_headers(self) -> None:
        origin = self.headers.get("Origin")
        origins = self.config.cors_origins
        if "*" in origins:
            self.send_header("Access-Control-Allow-Origin", "*")
        elif origin and origin in origins:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header(
            "Access-Control-Allow-Headers",
            "Content-Type, Authorization, X-Catalog-Actor",
        )
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def log_message(self, format: str, *args: Any) -> None:
        return

    def ocr_settings(self) -> OcrSettings:
        return OcrSettings(
            api_key=self.config.openai_api_key,
            api_base_url=self.config.openai_api_base_url,
            model_name=self.config.openai_model_ocr,
            timeout_seconds=self.config.openai_timeout_seconds,
            max_pages=self.config.openai_ocr_max_pages,
            render_dpi=self.config.openai_ocr_render_dpi,
        )

    def asset_store(self) -> AssetStore:
        return AssetStore(
            root_path=self.config.asset_store_path,
            base_url=self.config.asset_base_url,
        )


class StopRequest(RuntimeError):
    pass


def blank_to_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def safe_file_stem(value: Any) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value)).strip("-")
    return text or "catalog"


def catalog_version_payload(catalog: dict[str, Any], version_id: str | None) -> dict[str, Any]:
    if not version_id:
        return catalog
    for version in catalog.get("versions", []):
        if isinstance(version, dict) and version.get("version_id") == version_id:
            return {**catalog, **version}
    return catalog


def run() -> None:
    config = get_config()
    CatalogApiHandler.config = config
    CatalogApiHandler.store = CatalogStore(
        config.store_path,
        config.openai_model_main,
        config.openai_api_key,
        config.openai_api_base_url,
        config.openai_timeout_seconds,
        config.default_template_id,
    )
    server = ThreadingHTTPServer((config.host, config.port), CatalogApiHandler)
    print(f"Catalog API listening on {config.host}:{config.port}{config.api_prefix}")
    server.serve_forever()


if __name__ == "__main__":
    run()
