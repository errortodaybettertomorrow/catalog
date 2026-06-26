from __future__ import annotations

import re


PDF_BULLET_PATTERN = re.compile(
    r"(^|\s)[\u00b7\u0178\u017a\u2022\u2023\u25aa\u25cf\u25e6]\s+"
)
TABLE_SEPARATOR_PATTERN = re.compile(r"(?<=[A-Za-z])[\u00b3\u0142]\s+(?=\S)")
DIAMETER_PATTERN = re.compile(r"\u0158\s*(?=\d)")
MULTI_SPACE_PATTERN = re.compile(r"[ \t]+")
INLINE_BULLET_SPLIT_PATTERN = re.compile(r"\s-\s(?=[A-Z])")

DASH_TRANSLATION = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
    }
)


def normalize_extracted_catalog_text(text: str) -> str:
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = normalize_extracted_line(raw_line)
        if not line or is_symbol_only_line(line):
            continue
        lines.extend(split_inline_bullet_line(line))
    return "\n".join(lines).strip()


def normalize_extracted_line(raw_line: str) -> str:
    line = raw_line.replace("\ufeff", "").replace("\u00a0", " ")
    line = line.translate(DASH_TRANSLATION)
    line = TABLE_SEPARATOR_PATTERN.sub(": ", line)
    line = DIAMETER_PATTERN.sub("Dia. ", line)
    line = line.replace("\u00ae", "").replace("\u2122", "TM")
    line = line.replace("\ufffd", "")
    line = PDF_BULLET_PATTERN.sub(lambda match: f"{match.group(1)}- ", line)
    line = MULTI_SPACE_PATTERN.sub(" ", line)
    return line.strip()


def split_inline_bullet_line(line: str) -> list[str]:
    if not line.startswith("- "):
        return [line]

    parts = INLINE_BULLET_SPLIT_PATTERN.split(line)
    if len(parts) == 1:
        return [line]

    normalized = []
    for index, part in enumerate(parts):
        text = part.strip()
        if not text:
            continue
        if index == 0 and text.startswith("- "):
            normalized.append(text)
        else:
            normalized.append(f"- {text}")
    return normalized or [line]


def is_symbol_only_line(line: str) -> bool:
    return bool(line) and not any(char.isalnum() for char in line)
