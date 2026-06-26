from __future__ import annotations

from pathlib import PurePath
from zipfile import BadZipFile, ZipFile
import xml.etree.ElementTree as ET

from .ocr import OcrSettings, extract_pdf_text_with_openai_ocr
from .text_normalizer import normalize_extracted_catalog_text

try:
    import pdfplumber
except ImportError:
    pdfplumber = None

try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None


TEXT_EXTENSIONS = {".csv", ".json", ".md", ".text", ".txt"}
TEXT_PREVIEW_LIMIT_BYTES = 24000
PDF_PREVIEW_LIMIT_CHARS = 60000
OFFICE_PREVIEW_LIMIT_CHARS = 60000


def extract_attachment_text(
    *,
    name: str,
    content_type: str,
    content: bytes,
    ocr_settings: OcrSettings | None = None,
) -> str | None:
    if is_pdf_attachment(name=name, content_type=content_type):
        return extract_pdf_text(content, ocr_settings)

    if is_docx_attachment(name=name, content_type=content_type):
        return extract_docx_text(content)

    if is_xlsx_attachment(name=name, content_type=content_type):
        return extract_xlsx_text(content)

    if not is_text_attachment(name=name, content_type=content_type):
        return None

    preview = content[:TEXT_PREVIEW_LIMIT_BYTES]
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return preview.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return None


def extract_pdf_text(
    content: bytes,
    ocr_settings: OcrSettings | None = None,
) -> str | None:
    text = extract_pdf_text_with_pdfplumber(content)
    if text:
        return normalized_pdf_preview(text)
    text = extract_pdf_text_with_pypdf(content)
    if text:
        return normalized_pdf_preview(text)
    text = extract_pdf_text_with_openai_ocr(content, ocr_settings)
    if text:
        return normalized_pdf_preview(text)
    return None


def normalized_pdf_preview(text: str) -> str | None:
    normalized = normalize_extracted_catalog_text(text)
    return normalized[:PDF_PREVIEW_LIMIT_CHARS].strip() or None


def extract_pdf_text_with_pdfplumber(content: bytes) -> str | None:
    if pdfplumber is None:
        return None
    try:
        from io import BytesIO

        with pdfplumber.open(BytesIO(content)) as pdf:
            page_text = [page.extract_text() or "" for page in pdf.pages]
    except Exception:
        return None
    return "\n\n".join(text for text in page_text if text.strip()).strip() or None


def extract_pdf_text_with_pypdf(content: bytes) -> str | None:
    if PdfReader is None:
        return None
    try:
        from io import BytesIO

        reader = PdfReader(BytesIO(content))
        page_text = [page.extract_text() or "" for page in reader.pages]
    except Exception:
        return None
    return "\n\n".join(text for text in page_text if text.strip()).strip() or None


def extract_docx_text(content: bytes) -> str | None:
    try:
        with ZipFileBytes(content) as archive:
            xml = archive.read("word/document.xml")
    except (BadZipFile, KeyError, OSError):
        return None
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return None

    paragraphs: list[str] = []
    for paragraph in root.iter(docx_tag_name("p")):
        parts = [
            node.text or ""
            for node in paragraph.iter(docx_tag_name("t"))
            if node.text
        ]
        text = "".join(parts).strip()
        if text:
            paragraphs.append(text)
    return preview_text("\n".join(paragraphs))


def extract_xlsx_text(content: bytes) -> str | None:
    try:
        with ZipFileBytes(content) as archive:
            shared_strings = read_shared_strings(archive)
            sheet_names = workbook_sheet_names(archive)
            sheet_paths = sorted(
                path
                for path in archive.namelist()
                if path.startswith("xl/worksheets/sheet") and path.endswith(".xml")
            )
            lines: list[str] = []
            for index, path in enumerate(sheet_paths):
                title = sheet_names[index] if index < len(sheet_names) else PurePath(path).stem
                rows = read_sheet_rows(archive, path, shared_strings)
                if rows:
                    lines.append(f"Sheet: {title}")
                    lines.extend(format_spreadsheet_rows(rows))
    except (BadZipFile, KeyError, OSError, ET.ParseError):
        return None
    return preview_text("\n".join(lines))


class ZipFileBytes(ZipFile):
    def __init__(self, content: bytes):
        from io import BytesIO

        super().__init__(BytesIO(content))


def read_shared_strings(archive: ZipFile) -> list[str]:
    try:
        xml = archive.read("xl/sharedStrings.xml")
    except KeyError:
        return []
    root = ET.fromstring(xml)
    strings: list[str] = []
    for item in root.iter(tag_name("si")):
        text = "".join(
            node.text or ""
            for node in item.iter(tag_name("t"))
            if node.text
        ).strip()
        strings.append(text)
    return strings


def workbook_sheet_names(archive: ZipFile) -> list[str]:
    try:
        xml = archive.read("xl/workbook.xml")
    except KeyError:
        return []
    root = ET.fromstring(xml)
    return [
        sheet.attrib.get("name", "").strip()
        for sheet in root.iter(tag_name("sheet"))
        if sheet.attrib.get("name", "").strip()
    ]


def read_sheet_rows(
    archive: ZipFile,
    path: str,
    shared_strings: list[str],
) -> list[list[str]]:
    root = ET.fromstring(archive.read(path))
    rows: list[list[str]] = []
    for row in root.iter(tag_name("row")):
        values = [
            cell_value(cell, shared_strings)
            for cell in row.iter(tag_name("c"))
        ]
        cleaned = [value for value in values if value]
        if cleaned:
            rows.append(cleaned)
    return rows


def cell_value(cell: ET.Element, shared_strings: list[str]) -> str:
    value_node = cell.find(tag_name("v"))
    inline_node = cell.find(f"{tag_name('is')}/{tag_name('t')}")
    if inline_node is not None and inline_node.text:
        return inline_node.text.strip()
    if value_node is None or value_node.text is None:
        return ""

    raw_value = value_node.text.strip()
    if cell.attrib.get("t") == "s":
        try:
            return shared_strings[int(raw_value)].strip()
        except (ValueError, IndexError):
            return ""
    return raw_value


def format_spreadsheet_rows(rows: list[list[str]]) -> list[str]:
    lines: list[str] = []
    for row in rows:
        if len(row) == 2:
            lines.append(f"{row[0]}: {row[1]}")
        else:
            lines.append(" | ".join(row))
    return lines


def tag_name(local_name: str) -> str:
    return f"{{http://schemas.openxmlformats.org/spreadsheetml/2006/main}}{local_name}"


def docx_tag_name(local_name: str) -> str:
    return f"{{http://schemas.openxmlformats.org/wordprocessingml/2006/main}}{local_name}"


def preview_text(value: str) -> str | None:
    text = value[:OFFICE_PREVIEW_LIMIT_CHARS].strip()
    return text or None


def is_pdf_attachment(*, name: str, content_type: str) -> bool:
    normalized_type = content_type.lower().split(";", 1)[0].strip()
    return normalized_type == "application/pdf" or PurePath(name).suffix.lower() == ".pdf"


def is_docx_attachment(*, name: str, content_type: str) -> bool:
    normalized_type = content_type.lower().split(";", 1)[0].strip()
    return (
        normalized_type
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        or PurePath(name).suffix.lower() == ".docx"
    )


def is_xlsx_attachment(*, name: str, content_type: str) -> bool:
    normalized_type = content_type.lower().split(";", 1)[0].strip()
    return (
        normalized_type
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        or PurePath(name).suffix.lower() == ".xlsx"
    )


def is_text_attachment(*, name: str, content_type: str) -> bool:
    normalized_type = content_type.lower().split(";", 1)[0].strip()
    if normalized_type.startswith("text/"):
        return True
    if normalized_type in {
        "application/csv",
        "application/json",
        "application/x-ndjson",
    }:
        return True
    return PurePath(name).suffix.lower() in TEXT_EXTENSIONS
