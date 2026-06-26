from __future__ import annotations

import base64
from io import BytesIO
from pathlib import Path
import re
from textwrap import wrap
from typing import Any

try:
    import fitz
except ImportError:
    fitz = None

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.pdfgen import canvas
except ImportError:
    colors = None
    letter = None
    stringWidth = None
    canvas = None

from .catalog_schema import build_catalog_model, normalize_catalog_model, normalize_field_key
from .layout import DEFAULT_LAYOUT, build_layout_preview


class PdfPatchError(RuntimeError):
    pass


def render_pdf_preview_pages(pdf: bytes, dpi: int) -> list[dict[str, Any]]:
    if fitz is None:
        raise PdfPatchError("PDF preview rendering requires PyMuPDF.")
    document = fitz.open(stream=pdf, filetype="pdf")
    pages: list[dict[str, Any]] = []
    scale = max(dpi, 1) / 72
    matrix = fitz.Matrix(scale, scale)
    for index, page in enumerate(document):
        pixmap = page.get_pixmap(matrix=matrix, alpha=False)
        image = pixmap.tobytes("png")
        pages.append(
            {
                "page_number": index + 1,
                "width": pixmap.width,
                "height": pixmap.height,
                "image": "data:image/png;base64,"
                + base64.b64encode(image).decode("ascii"),
            }
        )
    document.close()
    return pages


def render_catalog_pdf(
    title: str,
    body: str,
    structured_catalog: dict[str, Any] | None = None,
    layout_preview: dict[str, Any] | None = None,
    asset_store_path: Path | None = None,
    source_pdf_asset: dict[str, Any] | None = None,
    field_mappings: list[dict[str, Any]] | None = None,
) -> bytes:
    source_pdf = render_patched_source_pdf(
        structured_catalog=structured_catalog,
        source_pdf_asset=source_pdf_asset,
        field_mappings=field_mappings,
        asset_store_path=asset_store_path,
    )
    if source_pdf:
        return source_pdf
    if source_pdf_asset and source_pdf_patch_requested(structured_catalog, field_mappings):
        raise PdfPatchError("Source PDF could not be patched without changing the original font/layout.")

    if structured_catalog and canvas is not None:
        return render_structured_catalog_pdf(
            structured_catalog,
            layout_preview or build_layout_preview(structured_catalog),
            asset_store_path,
        )
    return render_text_catalog_pdf(title, body)


def source_pdf_patch_requested(
    structured_catalog: dict[str, Any] | None,
    field_mappings: list[dict[str, Any]] | None,
) -> bool:
    if not structured_catalog or not field_mappings:
        return False
    return bool(build_source_pdf_patches(structured_catalog, field_mappings))


def read_source_pdf_asset(
    source_pdf_asset: dict[str, Any] | None,
    asset_store_path: Path | None,
) -> bytes | None:
    if not source_pdf_asset:
        return None
    source_path = resolve_asset_path(source_pdf_asset, asset_store_path)
    if not source_path or source_path.suffix.lower() != ".pdf" or not source_path.exists():
        return None
    try:
        return source_path.read_bytes()
    except OSError:
        return None


def render_patched_source_pdf(
    *,
    structured_catalog: dict[str, Any] | None,
    source_pdf_asset: dict[str, Any] | None,
    field_mappings: list[dict[str, Any]] | None,
    asset_store_path: Path | None,
) -> bytes | None:
    if fitz is None or not structured_catalog or not source_pdf_asset or not field_mappings:
        return None

    source_pdf = read_source_pdf_asset(source_pdf_asset, asset_store_path)
    if not source_pdf:
        return None

    patches = build_source_pdf_patches(structured_catalog, field_mappings, source_pdf)
    if not patches:
        return None

    return patch_source_pdf_bytes(source_pdf, patches)


def build_source_pdf_patches(
    structured_catalog: dict[str, Any],
    field_mappings: list[dict[str, Any]],
    source_pdf: bytes | None = None,
) -> list[dict[str, str]]:
    catalog = normalize_catalog_model(structured_catalog)
    specs = catalog.get("specifications", {})
    patches: dict[str, dict[str, str]] = {}
    for field_mapping in field_mappings:
        if field_mapping.get("operation_type") != "update_spec":
            continue
        field, old_value, new_value = resolve_pdf_patch_values(specs, field_mapping)
        if not field or not old_value or not new_value or old_value == new_value:
            continue
        patches[normalize_field_key(field)] = {
            "field": field,
            "old_value": old_value,
            "new_value": new_value,
        }

    if source_pdf:
        for patch in build_cumulative_source_pdf_patches(specs, source_pdf):
            patches[normalize_field_key(patch["field"])] = patch

    return list(patches.values())


def build_cumulative_source_pdf_patches(
    current_specs: dict[str, str],
    source_pdf: bytes,
) -> list[dict[str, str]]:
    source_specs = source_pdf_specifications(source_pdf)
    if not source_specs:
        return []

    patches: list[dict[str, str]] = []
    current_by_key = unique_specs_by_key(current_specs)
    source_by_key = unique_specs_by_key(source_specs)
    for normalized_key, source in source_by_key.items():
        current = current_by_key.get(normalized_key)
        if not current:
            continue
        source_field, source_value_text = source
        _, current_value = current
        if not source_value_text or source_value_text == current_value:
            continue
        patches.append(
            {
                "field": source_field,
                "old_value": source_value_text,
                "new_value": current_value,
            }
        )
    return patches


def unique_specs_by_key(specs: dict[str, str]) -> dict[str, tuple[str, str]]:
    values: dict[str, tuple[str, str] | None] = {}
    for field, value in specs.items():
        field_text = str(field).strip()
        value_text = str(value).strip()
        if not field_text or not value_text:
            continue
        key = normalize_field_key(field_text)
        if not key:
            continue
        if key in values:
            values[key] = None
        else:
            values[key] = (field_text, value_text)
    return {key: value for key, value in values.items() if value is not None}


def source_pdf_specifications(source_pdf: bytes) -> dict[str, str]:
    if fitz is None:
        return {}
    try:
        document = fitz.open(stream=source_pdf, filetype="pdf")
        text = "\n".join(page.get_text() for page in document)
        document.close()
    except Exception:
        return {}
    if not text.strip():
        return {}
    return normalize_catalog_model(build_catalog_model(text)).get("specifications", {})


def resolve_pdf_patch_values(
    specs: dict[str, str],
    field_mapping: dict[str, Any],
) -> tuple[str, str, str]:
    field = str(field_mapping.get("field") or "").strip()
    old_value = str(field_mapping.get("current_value") or "").strip()
    new_value = str(specs.get(field) or "").strip()
    alias_field, alias_value = matching_spec_alias(specs, field)

    if old_value and not new_value and alias_field:
        return alias_field, old_value, alias_value
    if old_value and new_value and alias_field and old_value == alias_value:
        return alias_field, old_value, new_value
    if not old_value and new_value and alias_field and alias_value != new_value:
        return alias_field, alias_value, new_value
    if not old_value and not new_value and alias_field:
        return alias_field, "", alias_value
    return field, old_value, new_value


def matching_spec_alias(
    specs: dict[str, str],
    field: str,
) -> tuple[str, str] | tuple[None, None]:
    normalized = normalize_field_key(field)
    for spec_field, spec_value in specs.items():
        if spec_field == field:
            continue
        if normalize_field_key(spec_field) == normalized:
            return spec_field, str(spec_value)
    return None, None


def patch_source_pdf_bytes(source_pdf: bytes, patches: list[dict[str, str]]) -> bytes | None:
    document = fitz.open(stream=source_pdf, filetype="pdf")
    targets: list[tuple[int, Any, dict[str, Any], str, str]] = []

    for patch in patches:
        target = find_patch_target(document, patch)
        if not target:
            document.close()
            raise PdfPatchError(f"Could not locate source PDF value for {patch['field']}.")
        page_index, rect, style = target
        if not can_stream_patch_text(style, patch["old_value"], patch["new_value"]):
            document.close()
            raise PdfPatchError(f"Original PDF text for {patch['field']} cannot be patched exactly.")
        targets.append((page_index, rect, style, patch["old_value"], patch["new_value"]))

    if not targets:
        document.close()
        return None

    for page_index, rect, style, old_value, new_value in targets:
        page = document[page_index]
        if not patch_page_text_stream(document, page, rect, style, old_value, new_value):
            document.close()
            raise PdfPatchError("Source PDF text stream could not be patched exactly.")

    buffer = BytesIO()
    document.save(buffer, garbage=4, deflate=True)
    document.close()
    return buffer.getvalue()


def find_patch_target(
    document: Any,
    patch: dict[str, str],
) -> tuple[int, Any, dict[str, Any]] | None:
    best: tuple[float, int, Any, dict[str, Any]] | None = None
    field_terms = search_terms(patch["field"])
    value_terms = search_terms(patch["old_value"])

    for page_index in range(document.page_count):
        page = document[page_index]
        label_rects = search_page_rects(page, field_terms)
        if not label_rects:
            continue
        value_rects = search_page_rects(page, value_terms)
        if not value_rects:
            continue
        for label_rect in label_rects:
            for value_rect in value_rects:
                score = field_value_score(label_rect, value_rect)
                if score is None:
                    continue
                style = text_style_for_rect(page, value_rect, patch["old_value"])
                if best is None or score < best[0]:
                    best = (score, page_index, value_rect, style)

    if not best:
        return None
    return best[1], best[2], best[3]


def search_terms(value: str) -> list[str]:
    cleaned = str(value or "").strip()
    if not cleaned:
        return []
    terms = [cleaned]
    without_prefix = re.sub(r"^[~<>]\s*", "", cleaned).strip()
    if without_prefix and without_prefix not in terms:
        terms.append(without_prefix)
    collapsed_separator = cleaned.replace(":", "").replace("-", " ")
    collapsed_separator = re.sub(r"\s+", " ", collapsed_separator).strip()
    if collapsed_separator and collapsed_separator not in terms:
        terms.append(collapsed_separator)
    return terms


def search_page_rects(page: Any, terms: list[str]) -> list[Any]:
    rects: list[Any] = []
    seen: set[tuple[int, int, int, int]] = set()
    for term in terms:
        for rect in page.search_for(term):
            key = tuple(round(value * 10) for value in (rect.x0, rect.y0, rect.x1, rect.y1))
            if key in seen:
                continue
            seen.add(key)
            rects.append(rect)
    return rects


def field_value_score(label_rect: Any, value_rect: Any) -> float | None:
    label_center_y = (label_rect.y0 + label_rect.y1) / 2
    value_center_y = (value_rect.y0 + value_rect.y1) / 2
    vertical_gap = value_center_y - label_center_y
    if vertical_gap < -6 or vertical_gap > 55:
        return None
    if value_rect.x0 < label_rect.x0 - 3:
        return None
    horizontal_gap = max(value_rect.x0 - label_rect.x1, 0)
    overlap_penalty = max(label_rect.x1 - value_rect.x0, 0) * 10
    return abs(vertical_gap) * 8 + horizontal_gap + overlap_penalty


def text_style_for_rect(page: Any, rect: Any, old_value: str = "") -> dict[str, Any]:
    style = {
        "size": 9.0,
        "color": (0, 0, 0),
        "origin": (rect.x0, rect.y1 - 2),
        "bbox": rect,
        "fontname": "helv",
    }
    trace = text_trace_for_rect(page, rect, old_value)
    if trace:
        style["trace_text"] = trace.get("text", "")
        style["font"] = trace.get("font", "")
        style["glyph_map"] = glyph_map_for_font(page, str(trace.get("font") or ""))
        style["char_widths"] = char_widths_for_font(page, str(trace.get("font") or ""))
        style["size"] = float(trace.get("size") or style["size"])
        style["color"] = trace.get("color") or style["color"]
    text = page.get_text("dict")
    best_span: dict[str, Any] | None = None
    best_area = 0.0
    for block in text.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                span_rect = fitz.Rect(span.get("bbox"))
                area = rect_intersection_area(rect, span_rect)
                if area > best_area:
                    best_area = area
                    best_span = span
    if not best_span:
        return style
    span_rect = fitz.Rect(best_span.get("bbox"))
    style["bbox"] = span_rect
    style["size"] = float(best_span.get("size") or style["size"])
    style["color"] = pdf_color_tuple(best_span.get("color"))
    origin = best_span.get("origin")
    if isinstance(origin, (list, tuple)) and len(origin) == 2:
        style["origin"] = (float(origin[0]), float(origin[1]))
    return style


def text_trace_for_rect(page: Any, rect: Any, old_value: str) -> dict[str, Any] | None:
    best_trace: dict[str, Any] | None = None
    best_score = 0.0
    for trace in page.get_texttrace():
        chars = trace.get("chars", [])
        if not chars:
            continue
        trace_rect = fitz.Rect(trace.get("bbox"))
        area = rect_intersection_area(rect, trace_rect)
        if area <= 0:
            continue
        trace_text = "".join(chr(char[0]) for char in chars if char and char[0])
        score = area
        if old_value and old_value in trace_text:
            score += rect.width * rect.height
        if score > best_score:
            best_trace = {**trace, "text": trace_text}
            best_score = score
    return best_trace


def glyph_map_for_font(page: Any, font_name: str) -> dict[str, str]:
    glyph_map: dict[str, str] = {}
    if not font_name:
        return glyph_map
    for trace in page.get_texttrace():
        if str(trace.get("font") or "") != font_name:
            continue
        for char in trace.get("chars", []):
            if not char or not char[0]:
                continue
            value = chr(char[0])
            glyph_code = int(char[1])
            glyph_map.setdefault(value, f"{glyph_code:04x}")
    return glyph_map


def char_widths_for_font(page: Any, font_name: str) -> dict[str, float]:
    widths: dict[str, float] = {}
    if not font_name:
        return widths
    for trace in page.get_texttrace():
        if str(trace.get("font") or "") != font_name:
            continue
        for char in trace.get("chars", []):
            if not char or not char[0] or len(char) < 4:
                continue
            char_rect = fitz.Rect(char[3])
            widths.setdefault(chr(char[0]), char_rect.width)
    return widths


def can_stream_patch_text(style: dict[str, Any], old_value: str, new_value: str) -> bool:
    glyph_map = style.get("glyph_map") if isinstance(style.get("glyph_map"), dict) else {}
    old_hex = encode_text_for_stream(old_value, glyph_map)
    new_hex = encode_text_for_stream(new_value, glyph_map)
    if not old_hex:
        return False
    if not new_hex:
        return False
    old_width = estimated_text_width(old_value, style)
    new_width = estimated_text_width(new_value, style)
    if len(old_hex) == len(new_hex):
        same_length_tolerance = max(old_width * 0.1, float(style.get("size") or 9.0) * 0.4)
        return new_width <= old_width + same_length_tolerance
    tolerance = max(float(style.get("size") or 9.0) * 0.08, 0.35)
    return abs(new_width - old_width) <= tolerance


def encode_text_for_stream(value: str, glyph_map: dict[str, str]) -> str:
    encoded = []
    for char in value:
        glyph = glyph_map.get(char)
        if not glyph:
            return ""
        encoded.append(glyph)
    return "".join(encoded)


def estimated_text_width(value: str, style: dict[str, Any]) -> float:
    widths = style.get("char_widths") if isinstance(style.get("char_widths"), dict) else {}
    return sum(float(widths.get(char, 0.0)) for char in value)


def patch_page_text_stream(
    document: Any,
    page: Any,
    rect: Any,
    style: dict[str, Any],
    old_value: str,
    new_value: str,
) -> bool:
    glyph_map = style.get("glyph_map") if isinstance(style.get("glyph_map"), dict) else {}
    old_hex = encode_text_for_stream(old_value, glyph_map)
    new_hex = encode_text_for_stream(new_value, glyph_map)
    if not old_hex or not new_hex:
        return False

    occurrence_index = value_occurrence_index(page, rect, old_value)
    occurrences: list[tuple[int, bytes, Any]] = []
    old_bytes = old_hex.encode("ascii")
    for xref in page.get_contents():
        stream = document.xref_stream(xref)
        start = 0
        while True:
            index = stream.find(old_bytes, start)
            if index < 0:
                break
            occurrences.append((xref, stream, index))
            start = index + len(old_bytes)

    if not occurrences:
        return False
    if len(occurrences) > 1 and occurrence_index >= len(occurrences):
        return False
    selected = occurrences[occurrence_index if len(occurrences) > 1 else 0]
    xref, stream, index = selected
    updated = (
        stream[:index]
        + new_hex.encode("ascii")
        + stream[index + len(old_bytes) :]
    )
    document.update_stream(xref, updated)
    return True


def value_occurrence_index(page: Any, rect: Any, old_value: str) -> int:
    rects = search_page_rects(page, search_terms(old_value))
    for index, value_rect in enumerate(rects):
        if rect_intersection_area(rect, value_rect) > 0:
            return index
    return 0


def rect_intersection_area(first: Any, second: Any) -> float:
    x0 = max(first.x0, second.x0)
    y0 = max(first.y0, second.y0)
    x1 = min(first.x1, second.x1)
    y1 = min(first.y1, second.y1)
    if x1 <= x0 or y1 <= y0:
        return 0.0
    return (x1 - x0) * (y1 - y0)


def pdf_color_tuple(value: Any) -> tuple[float, float, float]:
    if not isinstance(value, int):
        return (0, 0, 0)
    red = ((value >> 16) & 255) / 255
    green = ((value >> 8) & 255) / 255
    blue = (value & 255) / 255
    return red, green, blue


def render_structured_catalog_pdf(
    structured_catalog: dict[str, Any],
    layout_preview: dict[str, Any],
    asset_store_path: Path | None = None,
) -> bytes:
    catalog = normalize_catalog_model(structured_catalog)
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)

    pages = layout_preview.get("pages") or [{"page_number": 1, "blocks": []}]
    for page in pages:
        draw_page_background(pdf)
        draw_page_footer(pdf, page.get("page_number", 1), len(pages))
        for item in page.get("blocks", []):
            draw_layout_block(pdf, item, catalog, asset_store_path)
        pdf.showPage()

    pdf.save()
    return buffer.getvalue()


def draw_page_background(pdf: Any) -> None:
    width, height = letter
    pdf.setFillColor(colors.white)
    pdf.rect(0, 0, width, height, stroke=0, fill=1)
    pdf.setStrokeColor(colors.black)
    pdf.setLineWidth(0.75)
    pdf.line(DEFAULT_LAYOUT.margin, height - 42, width - DEFAULT_LAYOUT.margin, height - 42)


def draw_page_footer(pdf: Any, page_number: int, page_count: int) -> None:
    width, _ = letter
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica", 8)
    pdf.drawRightString(
        width - DEFAULT_LAYOUT.margin,
        28,
        f"Page {page_number} of {page_count}",
    )


def draw_layout_block(
    pdf: Any,
    item: dict[str, Any],
    catalog: dict[str, Any],
    asset_store_path: Path | None,
) -> None:
    block_type = item.get("type")
    x = float(item.get("x", DEFAULT_LAYOUT.margin))
    y_top = to_pdf_y(float(item.get("y", DEFAULT_LAYOUT.margin)))
    width = float(item.get("width", 100))
    height = float(item.get("height", 40))
    y = y_top - height

    if block_type == "title":
        draw_title(pdf, x, y, width, height, catalog)
    elif block_type == "summary":
        draw_text_section(pdf, x, y, width, height, "Summary", [catalog.get("summary", "")])
    elif block_type == "spec_summary":
        draw_spec_table(pdf, x, y, width, height, catalog.get("specifications", {}))
    elif block_type == "image":
        draw_product_visual(pdf, x, y, width, height, item, catalog, asset_store_path)
    elif block_type == "features":
        draw_text_section(pdf, x, y, width, height, "Features", catalog.get("features", []))
    elif block_type == "standard_accessories":
        draw_text_section(
            pdf,
            x,
            y,
            width,
            height,
            "Standard Accessories",
            catalog.get("standard_accessories", []),
        )
    elif block_type == "optional_accessories":
        draw_text_section(
            pdf,
            x,
            y,
            width,
            height,
            "Optional Accessories",
            catalog.get("optional_accessories", []),
        )
    elif block_type == "notes":
        draw_text_section(pdf, x, y, width, height, "Notes", catalog.get("notes", []))
    elif block_type == "reference":
        draw_text_section(
            pdf,
            x,
            y,
            width,
            height,
            "Reference Content",
            [catalog.get("raw_content", "")],
        )


def draw_title(pdf: Any, x: float, y: float, width: float, height: float, catalog: dict[str, Any]) -> None:
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 20)
    lines = wrap_for_pdf(catalog.get("title", "Untitled Catalog"), width, 20)
    cursor = y + height - 22
    for line in lines:
        pdf.drawString(x, cursor, line)
        cursor -= DEFAULT_LAYOUT.title_line_height
    language = catalog.get("language", "English")
    if language and language != "English":
        pdf.setFont("Helvetica", 9)
        pdf.drawString(x, max(y + 6, cursor), f"Language: {language}")


def draw_spec_table(
    pdf: Any,
    x: float,
    y: float,
    width: float,
    height: float,
    specs: dict[str, str],
) -> None:
    draw_card(pdf, x, y, width, height)
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(x + 10, y + height - 18, "Specification Summary")
    if not specs:
        pdf.setFont("Helvetica", 9)
        pdf.drawString(x + 10, y + height - 38, "No specifications available.")
        return

    cursor = y + height - 38
    field_width = width * 0.46
    value_width = width - field_width - 28
    for field, value in specs.items():
        field_lines = wrap_for_pdf(str(field), field_width, 8.5)
        value_lines = wrap_for_pdf(str(value), value_width, 8.5)
        row_lines = max(len(field_lines), len(value_lines))
        row_height = max(DEFAULT_LAYOUT.table_row_min_height, row_lines * 11 + 8)
        if cursor - row_height < y + 8:
            break
        pdf.setStrokeColor(colors.Color(0.86, 0.86, 0.86))
        pdf.line(x + 10, cursor + 3, x + width - 10, cursor + 3)
        pdf.setFillColor(colors.black)
        pdf.setFont("Helvetica-Bold", 8.5)
        draw_wrapped_lines(pdf, field_lines, x + 10, cursor - 10, 10)
        pdf.setFont("Helvetica", 8.5)
        draw_wrapped_lines(pdf, value_lines, x + 14 + field_width, cursor - 10, 10)
        cursor -= row_height


def draw_product_visual(
    pdf: Any,
    x: float,
    y: float,
    width: float,
    height: float,
    item: dict[str, Any],
    catalog: dict[str, Any],
    asset_store_path: Path | None,
) -> None:
    draw_card(pdf, x, y, width, height)
    inner = 12
    pdf.setFont("Helvetica-Bold", 10)
    pdf.setFillColor(colors.black)
    pdf.drawString(x + inner, y + height - 18, "Product Visual")

    asset = item.get("meta", {}).get("asset")
    asset_path = resolve_asset_path(asset, asset_store_path)
    image_x = x + inner
    image_y = y + inner
    image_width = width - inner * 2
    image_height = height - inner * 2 - 18
    if asset_path and asset_path.exists():
        try:
            pdf.drawImage(
                str(asset_path),
                image_x,
                image_y,
                width=image_width,
                height=image_height,
                preserveAspectRatio=True,
                anchor="c",
                mask="auto",
            )
            return
        except Exception:
            pass

    pdf.setStrokeColor(colors.black)
    pdf.setLineWidth(0.8)
    pdf.rect(image_x, image_y, image_width, image_height, stroke=1, fill=0)
    label = asset.get("name") if isinstance(asset, dict) and asset.get("name") else "Image area"
    pdf.setFont("Helvetica", 9)
    pdf.drawCentredString(x + width / 2, y + height / 2 + 4, str(label))
    pdf.setFont("Helvetica", 7.5)
    pdf.drawCentredString(
        x + width / 2,
        y + height / 2 - 10,
        "Auto-sized by layout rules",
    )


def resolve_asset_path(asset: Any, asset_store_path: Path | None) -> Path | None:
    if not isinstance(asset, dict) or not asset_store_path:
        return None
    storage_key = asset.get("storage_key")
    if not storage_key:
        return None
    candidate = asset_store_path / str(storage_key)
    try:
        resolved_root = asset_store_path.resolve()
        resolved_candidate = candidate.resolve()
    except OSError:
        return None
    if not str(resolved_candidate).startswith(str(resolved_root)):
        return None
    return resolved_candidate


def draw_text_section(
    pdf: Any,
    x: float,
    y: float,
    width: float,
    height: float,
    title: str,
    items: list[str],
) -> None:
    draw_card(pdf, x, y, width, height)
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(x + 10, y + height - 18, title)

    cursor = y + height - 36
    pdf.setFont("Helvetica", 9)
    for item in items:
        prefix = "- " if len(items) > 1 else ""
        lines = wrap_for_pdf(f"{prefix}{item}", width - 22, 9)
        if cursor - len(lines) * DEFAULT_LAYOUT.body_line_height < y + 8:
            break
        draw_wrapped_lines(pdf, lines, x + 10, cursor, DEFAULT_LAYOUT.body_line_height)
        cursor -= len(lines) * DEFAULT_LAYOUT.body_line_height


def draw_card(pdf: Any, x: float, y: float, width: float, height: float) -> None:
    pdf.setFillColor(colors.Color(0.98, 0.98, 0.98))
    pdf.setStrokeColor(colors.Color(0.82, 0.82, 0.82))
    pdf.setLineWidth(0.75)
    pdf.roundRect(x, y, width, height, 6, stroke=1, fill=1)


def draw_wrapped_lines(
    pdf: Any,
    lines: list[str],
    x: float,
    y: float,
    line_height: float,
) -> None:
    cursor = y
    for line in lines:
        pdf.drawString(x, cursor, line)
        cursor -= line_height


def wrap_for_pdf(text: str, width: float, font_size: float) -> list[str]:
    if stringWidth is not None:
        lines = wrap_by_rendered_width(str(text), width, font_size)
        if lines:
            return lines
    average_char_width = max(font_size * 0.48, 1)
    chars_per_line = max(int(width / average_char_width), 12)
    return wrap(str(text), width=chars_per_line) or [""]


def wrap_by_rendered_width(text: str, width: float, font_size: float) -> list[str]:
    words = text.split()
    if not words:
        return [""]

    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if stringWidth(candidate, "Helvetica", font_size) <= width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = word
    if current:
        lines.append(current)
    return lines


def to_pdf_y(y_from_top: float) -> float:
    return DEFAULT_LAYOUT.page_height - y_from_top


def render_text_catalog_pdf(title: str, body: str) -> bytes:
    lines = build_pdf_lines(title, body)
    stream = "\n".join(lines).encode("latin-1", errors="replace")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]

    content = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, obj in enumerate(objects, start=1):
        offsets.append(len(content))
        content.extend(f"{index} 0 obj\n".encode("ascii"))
        content.extend(obj)
        content.extend(b"\nendobj\n")

    xref_start = len(content)
    content.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    content.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        content.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    content.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_start}\n%%EOF\n".encode("ascii")
    )
    return bytes(content)


def build_pdf_lines(title: str, body: str) -> list[str]:
    lines = [
        "BT",
        "/F1 18 Tf",
        "72 740 Td",
        f"({escape_pdf_text(title)}) Tj",
        "/F1 10 Tf",
        "0 -28 Td",
    ]

    for raw_line in body.splitlines() or [""]:
        wrapped = wrap(raw_line, width=92) or [""]
        for line in wrapped:
            lines.append(f"({escape_pdf_text(line)}) Tj")
            lines.append("0 -14 Td")
    lines.append("ET")
    return lines


def escape_pdf_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
