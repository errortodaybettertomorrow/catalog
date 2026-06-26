from __future__ import annotations

from copy import deepcopy
import re
from typing import Any


LIST_SECTIONS = {
    "features": "Features",
    "standard_accessories": "Standard Accessories",
    "optional_accessories": "Optional Accessories",
    "notes": "Notes",
}

SECTION_ALIASES = {
    "features": {
        "features",
        "key features",
        "highlights",
        "main features",
    },
    "standard_accessories": {
        "standard accessories",
        "standard accessory",
        "included accessories",
    },
    "optional_accessories": {
        "optional accessories",
        "optional accessory",
        "options",
        "optional equipment",
    },
    "specifications": {
        "specification",
        "specifications",
        "technical specifications",
        "machine specifications",
    },
}

SPEC_SEPARATORS = (":", "\u0142", "\u00b3", "-", "=")
NON_SPEC_FIELD_PREFIXES = {
    "bengaluru",
    "e-mail",
    "email",
    "follow us",
    "india",
    "interference diagram",
    "machining range diagram",
    "overall views",
    "power torque",
    "registered office",
    "scan",
    "tel",
    "website",
}
SPEC_FIELD_KEYWORDS = {
    "axis",
    "bar",
    "bearing",
    "bed",
    "bore",
    "capacity",
    "chuck",
    "coolant",
    "dia",
    "diameter",
    "dimensions",
    "fanuc",
    "guideways",
    "length",
    "motor",
    "nose",
    "overall",
    "power",
    "pump",
    "quill",
    "rapid",
    "rate",
    "siemens",
    "spindle",
    "stroke",
    "swing",
    "tailstock",
    "tank",
    "taper",
    "travel",
    "turret",
    "weight",
}
NON_SPEC_STANDALONE_LABELS = {
    "axes",
    "capacity",
    "hydraulic system",
    "spindle",
    "tailstock",
    "tooling",
}


def build_catalog_model(
    source_text: str,
    existing_model: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if existing_model:
        model = deepcopy(existing_model)
        if source_text.strip():
            model["raw_content"] = source_text.strip()
        return normalize_catalog_model(model)

    text = source_text.strip()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    title = first_title(lines)
    model: dict[str, Any] = {
        "title": title,
        "template_id": "",
        "language": "English",
        "summary": "",
        "specifications": {},
        "features": [],
        "standard_accessories": [],
        "optional_accessories": [],
        "notes": [],
        "assets": {},
        "raw_content": text,
    }
    parse_sections(lines[1:], model)
    infer_specs_from_lines(lines, model)
    return normalize_catalog_model(model)


def apply_catalog_operations(
    model: dict[str, Any],
    operations: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    next_model = normalize_catalog_model(deepcopy(model))
    changes: list[dict[str, str]] = []

    for operation in operations:
        op_type = str(operation.get("type", "")).strip()
        if op_type == "update_spec":
            change = apply_update_spec(next_model, operation)
        elif op_type == "replace_text":
            change = apply_replace_text(next_model, operation)
        elif op_type == "add_list_item":
            change = apply_add_list_item(next_model, operation)
        elif op_type == "remove_list_item":
            change = apply_remove_list_item(next_model, operation)
        elif op_type == "replace_image":
            change = apply_replace_image(next_model, operation)
        elif op_type == "translate_catalog":
            change = apply_translation_request(next_model, operation)
        elif op_type == "add_note":
            change = apply_add_note(next_model, operation)
        else:
            change = None

        if change:
            changes.append(change)

    return next_model, changes


def render_catalog_text(model: dict[str, Any]) -> str:
    catalog = normalize_catalog_model(model)
    sections: list[str] = []
    title = catalog.get("title", "").strip()
    if title:
        sections.append(title)

    language = catalog.get("language", "English")
    if language and language != "English":
        sections.append(f"Language: {language}")

    summary = catalog.get("summary", "").strip()
    if summary:
        sections.append(f"Summary\n{summary}")

    specs = catalog.get("specifications", {})
    if specs:
        lines = [f"- {field}: {value}" for field, value in specs.items()]
        sections.append("Specifications\n" + "\n".join(lines))

    for key, label in LIST_SECTIONS.items():
        items = catalog.get(key, [])
        if items:
            sections.append(label + "\n" + "\n".join(f"- {item}" for item in items))

    assets = catalog.get("assets", {})
    if assets:
        asset_lines = []
        for target, asset in assets.items():
            name = asset.get("name") if isinstance(asset, dict) else str(asset)
            asset_lines.append(f"- {target}: {name}")
        sections.append("Assets\n" + "\n".join(asset_lines))

    raw_content = catalog.get("raw_content", "").strip()
    has_structured_content = bool(
        specs
        or catalog.get("features")
        or catalog.get("standard_accessories")
        or catalog.get("optional_accessories")
        or catalog.get("notes")
        or assets
        or summary
    )
    if raw_content and not has_structured_content:
        return raw_content

    return "\n\n".join(section for section in sections if section.strip()).strip()


def normalize_catalog_model(model: dict[str, Any]) -> dict[str, Any]:
    normalized = {
        "title": str(model.get("title") or "Untitled Catalog").strip(),
        "template_id": str(model.get("template_id") or "").strip(),
        "language": str(model.get("language") or "English").strip(),
        "summary": str(model.get("summary") or "").strip(),
        "specifications": normalize_specs(model.get("specifications")),
        "features": normalize_list(model.get("features")),
        "standard_accessories": normalize_list(model.get("standard_accessories")),
        "optional_accessories": normalize_list(model.get("optional_accessories")),
        "notes": normalize_list(model.get("notes")),
        "assets": model.get("assets") if isinstance(model.get("assets"), dict) else {},
        "raw_content": str(model.get("raw_content") or "").strip(),
    }
    return normalized


def parse_sections(lines: list[str], model: dict[str, Any]) -> None:
    section: str | None = None
    for line in lines:
        next_section = section_key(line)
        if next_section:
            section = next_section
            continue
        if not section:
            continue
        item = clean_list_item(line)
        if not item:
            continue
        if section == "specifications":
            field, value = split_spec_line(item)
            if field and value:
                model["specifications"][field] = value
        elif section in LIST_SECTIONS:
            model[section].append(item)


def infer_specs_from_lines(lines: list[str], model: dict[str, Any]) -> None:
    specs = model["specifications"]
    for index, line in enumerate(lines):
        raw_line = line.strip()
        normalized_line = normalize_heading(raw_line)
        if normalized_line in {"overall views", "power torque diagram"}:
            break
        if raw_line.lstrip().startswith(("-", "*")):
            continue
        cleaned_line = clean_list_item(raw_line)
        field, value = split_spec_line(cleaned_line) if ":" in cleaned_line else (None, None)
        if not field or not value:
            field, value = split_trailing_spec_value(cleaned_line)
        if field and field.endswith("-"):
            field, value = split_spec_line(cleaned_line)
        if not field or not value:
            pair = adjacent_spec_pair(lines, index)
            if pair:
                specs.setdefault(pair[0], pair[1])
            continue
        if not is_spec_candidate(raw_line, field, value):
            continue
        specs.setdefault(field, value)


def apply_update_spec(
    model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, str] | None:
    field = clean_field(operation.get("field"))
    value = clean_value(operation.get("value"))
    if not field or not value:
        return None

    previous_value = clean_value(operation.get("previous_value"))
    resolved = resolve_spec_update(model, field, value, previous_value)
    field = resolved["field"]
    value = resolved["value"]
    previous_value = resolved["previous_value"]
    old_value = model["specifications"].get(field)
    model["specifications"][field] = value
    if previous_value:
        model["raw_content"] = model["raw_content"].replace(previous_value, value)

    detail = f"{field} set to {value}."
    if old_value and old_value != value:
        detail = f"{field} changed from {old_value} to {value}."
    return {"type": "Modified", "section": "Specifications", "detail": detail}


def resolve_spec_update(
    model: dict[str, Any],
    field: str,
    value: str,
    previous_value: str,
) -> dict[str, str]:
    if is_unknown_previous_value(previous_value):
        previous_value = ""

    if previous_value:
        return {
            "field": field,
            "value": preserve_value_unit(previous_value, value),
            "previous_value": previous_value,
        }

    field_lower = field.lower()
    normalized_field = normalize_field_key(field)
    for spec_field, spec_value in model["specifications"].items():
        spec_field_lower = spec_field.lower()
        if (
            normalized_field == normalize_field_key(spec_field)
            or field_lower in spec_field_lower
            or spec_field_lower in field_lower
        ):
            spec_value_text = str(spec_value)
            return {
                "field": spec_field,
                "value": preserve_value_unit(spec_value_text, value),
                "previous_value": spec_value_text,
            }

    token_match = matching_spec_field_by_tokens(model["specifications"], field)
    if token_match:
        spec_value_text = str(model["specifications"][token_match])
        return {
            "field": token_match,
            "value": preserve_value_unit(spec_value_text, value),
            "previous_value": spec_value_text,
        }

    for spec_field, spec_value in model["specifications"].items():
        spec_value_text = str(spec_value)
        if field_lower in spec_value_text.lower():
            return {
                "field": spec_field,
                "value": preserve_value_unit(spec_value_text, value),
                "previous_value": spec_value_text,
            }

    return {"field": field, "value": value, "previous_value": previous_value}


def matching_spec_field_by_tokens(specs: dict[str, str], field: str) -> str | None:
    field_tokens = set(spec_field_tokens(field))
    if not field_tokens:
        return None

    best_field = ""
    best_score = 0.0
    for spec_field in specs:
        candidate_tokens = set(spec_field_tokens(spec_field))
        if not candidate_tokens or not field_tokens.issubset(candidate_tokens):
            continue
        score = len(field_tokens) / len(candidate_tokens)
        if score > best_score:
            best_field = spec_field
            best_score = score

    if len(field_tokens) == 1 and best_score < 0.5:
        return None
    return best_field or None


def spec_field_tokens(value: str) -> list[str]:
    tokens: list[str] = []
    for token in re.findall(r"[A-Za-z0-9]+", str(value).lower()):
        tokens.append("axis" if token == "axes" else token)
    return tokens


def is_unknown_previous_value(value: str) -> bool:
    normalized = value.strip().lower()
    return normalized in {"unknown", "n/a", "na", "none", "null", "not specified"}


def preserve_value_unit(previous_value: str, next_value: str) -> str:
    normalized_next = normalize_unit_spacing(next_value)
    previous_parts = split_numeric_value(previous_value)
    next_parts = split_numeric_value(normalized_next)
    if not previous_parts:
        return normalized_next

    prefix = previous_parts["prefix"]
    if any(char.isalpha() for char in normalized_next):
        if prefix and next_parts and not next_parts["prefix"]:
            return f"{prefix} {normalized_next}".strip()
        return normalized_next

    suffix = previous_parts["suffix"]
    if suffix:
        normalized_next = f"{normalized_next} {suffix}".strip()
    if prefix and next_parts and not next_parts["prefix"]:
        return f"{prefix} {normalized_next}".strip()
    if not normalized_next:
        return normalized_next
    return normalized_next


def split_numeric_value(value: str) -> dict[str, str] | None:
    match = re.match(
        r"^\s*(?P<prefix>[~<>]?)\s*"
        r"(?P<number>\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)*)"
        r"\s*(?P<suffix>.*?)\s*$",
        value,
    )
    if not match:
        return None
    return {
        "prefix": match.group("prefix").strip(),
        "number": re.sub(r"\s+", " ", match.group("number")).strip(),
        "suffix": match.group("suffix").strip(),
    }


def normalize_unit_spacing(value: str) -> str:
    return re.sub(r"^([~<>]?\s*\d+(?:\.\d+)?)([A-Za-z]+)$", r"\1 \2", value).strip()


def apply_replace_text(
    model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, str] | None:
    target = str(operation.get("target") or "").strip().lower()
    value = clean_value(operation.get("value"))
    find_text = clean_value(operation.get("find"))
    replace_text = clean_value(operation.get("replace"))

    if target in {"title", "heading", "catalog title"} and value:
        previous = model.get("title", "")
        model["title"] = value
        return {
            "type": "Modified",
            "section": "Title",
            "detail": f"Title changed from {previous or 'blank'} to {value}.",
        }

    if find_text and replace_text:
        replacements = replace_everywhere(model, find_text, replace_text)
        if replacements:
            return {
                "type": "Modified",
                "section": "Catalog Text",
                "detail": f"Replaced '{find_text}' with '{replace_text}' in {replacements} place(s).",
            }

    return None


def apply_add_list_item(
    model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, str] | None:
    section = normalize_list_section(operation.get("section"))
    item = clean_value(operation.get("item") or operation.get("value"))
    if not section or not item:
        return None
    items = model[section]
    if item not in items:
        items.append(item)
    return {
        "type": "Added",
        "section": LIST_SECTIONS[section],
        "detail": f"Added {item}.",
    }


def apply_remove_list_item(
    model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, str] | None:
    section = normalize_list_section(operation.get("section"))
    item = clean_value(operation.get("item") or operation.get("value"))
    if not section or not item:
        return None
    original_count = len(model[section])
    model[section] = [
        value for value in model[section] if value.lower() != item.lower()
    ]
    if len(model[section]) == original_count:
        return None
    return {
        "type": "Removed",
        "section": LIST_SECTIONS[section],
        "detail": f"Removed {item}.",
    }


def apply_replace_image(
    model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, str] | None:
    target = clean_value(operation.get("target")) or "product_image"
    asset = operation.get("asset")
    if not isinstance(asset, dict) or not asset.get("name"):
        return None
    model["assets"][target] = normalize_asset(asset)
    return {
        "type": "Modified",
        "section": "Assets",
        "detail": f"Updated {target.replace('_', ' ')} to {asset.get('name')}.",
    }


def normalize_asset(asset: dict[str, Any]) -> dict[str, Any]:
    normalized = {
        "name": str(asset.get("name")),
        "content_type": str(asset.get("content_type") or ""),
        "size": int(asset.get("size") or 0),
    }
    for key in ("asset_id", "storage_key", "sha256", "url"):
        if asset.get(key):
            normalized[key] = str(asset[key])
    return normalized


def apply_translation_request(
    model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, str] | None:
    language = clean_value(operation.get("language"))
    if not language:
        return None
    model["language"] = language
    note = f"Translation requested for {language}; final copy needs model/provider translation."
    if note not in model["notes"]:
        model["notes"].append(note)
    return {
        "type": "Modified",
        "section": "Language",
        "detail": f"Marked catalog for {language} translation.",
    }


def apply_add_note(
    model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, str] | None:
    note = clean_value(operation.get("note") or operation.get("value"))
    if not note:
        return None
    if note not in model["notes"]:
        model["notes"].append(note)
    return {
        "type": "Added",
        "section": "Notes",
        "detail": "Added review note for a request that needs manual refinement.",
    }


def replace_everywhere(model: dict[str, Any], find_text: str, replace_text: str) -> int:
    count = 0
    for key in ("title", "summary", "raw_content"):
        value = model.get(key, "")
        next_value = value.replace(find_text, replace_text)
        if next_value != value:
            count += value.count(find_text)
            model[key] = next_value

    for field, value in list(model["specifications"].items()):
        next_value = value.replace(find_text, replace_text)
        if next_value != value:
            count += value.count(find_text)
            model["specifications"][field] = next_value

    for key in LIST_SECTIONS:
        next_items = []
        for item in model[key]:
            next_item = item.replace(find_text, replace_text)
            if next_item != item:
                count += item.count(find_text)
            next_items.append(next_item)
        model[key] = next_items

    return count


def first_title(lines: list[str]) -> str:
    for line in lines:
        cleaned = clean_list_item(line)
        if cleaned and any(char.isalnum() for char in cleaned):
            return cleaned
    return "Untitled Catalog"


def section_key(line: str) -> str | None:
    normalized = normalize_heading(line)
    for key, aliases in SECTION_ALIASES.items():
        if normalized in aliases:
            return key
    return None


def normalize_heading(value: str) -> str:
    return str(value).strip().strip(":").lower()


def split_spec_line(line: str) -> tuple[str | None, str | None]:
    for separator in (":", "\u0142", "\u00b3", "="):
        if separator in line:
            field, value = line.split(separator, 1)
            field = clean_field(field)
            value = clean_value(value)
            return (field, value) if field and value else (None, None)
    if " - " in line:
        field, value = line.split(" - ", 1)
        field = clean_field(field)
        value = clean_value(value)
        return (field, value) if field and value else (None, None)
    if "-" in line and not line.lower().startswith(("x-axis", "z-axis")):
        field, value = line.split("-", 1)
        field = clean_field(field)
        value = clean_value(value)
        return (field, value) if field and value else (None, None)
    return None, None


def split_trailing_spec_value(line: str) -> tuple[str | None, str | None]:
    match = re.match(
        r"^(.+?)\s+([~<>]?\s*\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)*(?:\s+[A-Za-zµ²/%().]+)?)$",
        line,
    )
    if not match:
        return None, None
    field = clean_field(match.group(1))
    value = clean_value(match.group(2))
    return (field, value) if field and value else (None, None)


def adjacent_spec_pair(lines: list[str], index: int) -> tuple[str, str] | None:
    if index + 1 >= len(lines):
        return None
    if lines[index].lstrip().startswith(("-", "*")):
        return None
    if lines[index + 1].lstrip().startswith(("-", "*")):
        return None
    field = clean_field(clean_list_item(lines[index]))
    if any(char.isdigit() for char in field):
        return None
    next_field, next_value = split_trailing_spec_value(clean_list_item(lines[index + 1]))
    if next_field and next_value and is_spec_candidate(lines[index + 1], next_field, next_value):
        return None
    value = clean_value(lines[index + 1])
    if not is_standalone_spec_label(field) or not is_standalone_spec_value(value):
        return None
    return field, value


def is_standalone_spec_label(value: str) -> bool:
    if not value or len(value.split()) > 6:
        return False
    normalized = normalize_heading(value)
    if normalized in NON_SPEC_STANDALONE_LABELS:
        return False
    if normalized in SECTION_ALIASES.get("specifications", set()):
        return False
    if any(normalized.startswith(prefix) for prefix in NON_SPEC_FIELD_PREFIXES):
        return False
    return has_spec_keyword(normalized)


def is_standalone_spec_value(value: str) -> bool:
    if not value or not any(char.isdigit() for char in value):
        return False
    if len(value.split()) > 10:
        return False
    return bool(re.search(r"[A-Za-zÂµÂ²/%]", value) or re.search(r"\d\s*[xX]\s*\d", value))


def is_spec_candidate(raw_line: str, field: str, value: str) -> bool:
    if raw_line.lstrip().startswith(("-", "*")):
        return False
    field_lower = field.lower()
    if field_lower.startswith("(") or "=" in field_lower:
        return False
    if any(field_lower.startswith(prefix) for prefix in NON_SPEC_FIELD_PREFIXES):
        return False
    if not any(char.isalpha() for char in field):
        return False
    if len(field.split()) > 8:
        return False
    if not has_spec_keyword(field_lower):
        return False
    return True


def normalize_field_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def has_spec_keyword(value: str) -> bool:
    tokens = set(re.findall(r"[a-z]+", value.lower()))
    return any(keyword in tokens for keyword in SPEC_FIELD_KEYWORDS)


def clean_field(value: Any) -> str:
    text = clean_value(value)
    return text.strip("*").strip()


def clean_value(value: Any) -> str:
    return str(value or "").strip().strip('"').strip("'").strip()


def clean_list_item(value: str) -> str:
    return value.strip().lstrip("-*0123456789. )").strip()


def normalize_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [clean_value(item) for item in value if clean_value(item)]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def normalize_specs(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    specs: dict[str, str] = {}
    for key, item in value.items():
        field = clean_field(key)
        spec_value = clean_value(item)
        if field and spec_value:
            specs[field] = spec_value
    return specs


def normalize_list_section(value: Any) -> str | None:
    normalized = normalize_heading(str(value or "").replace("_", " "))
    if normalized in {"feature", "features", "key features"}:
        return "features"
    if normalized in {"standard accessories", "standard accessory", "included accessories"}:
        return "standard_accessories"
    if normalized in {"optional accessories", "optional accessory", "options", "optional equipment"}:
        return "optional_accessories"
    if normalized in {"notes", "note"}:
        return "notes"
    return None
