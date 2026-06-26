from __future__ import annotations

from typing import Any


ALLOWED_OPERATION_TYPES = {
    "add_list_item",
    "add_note",
    "remove_list_item",
    "replace_image",
    "replace_text",
    "translate_catalog",
    "update_spec",
}


def normalize_operations(operations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for operation in operations:
        if not isinstance(operation, dict):
            continue
        op_type = str(operation.get("type", "")).strip()
        if op_type not in ALLOWED_OPERATION_TYPES:
            continue
        cleaned = {
            key: value
            for key, value in operation.items()
            if value is not None and value != ""
        }
        cleaned["type"] = op_type
        normalized.append(cleaned)
    return normalized


def operation_to_change(operation: dict[str, Any]) -> dict[str, str]:
    op_type = operation.get("type")
    if op_type == "update_spec":
        field = str(operation.get("field") or "Specification")
        value = str(operation.get("value") or "")
        return {
            "type": "Planned",
            "section": "Specifications",
            "detail": f"Set {field} to {value}.",
        }
    if op_type == "replace_text":
        target = str(operation.get("target") or "Catalog Text")
        return {
            "type": "Planned",
            "section": target,
            "detail": "Replace text in the catalog.",
        }
    if op_type == "add_list_item":
        section = str(operation.get("section") or "Catalog")
        item = str(operation.get("item") or operation.get("value") or "")
        return {
            "type": "Planned",
            "section": section,
            "detail": f"Add {item}.",
        }
    if op_type == "remove_list_item":
        section = str(operation.get("section") or "Catalog")
        item = str(operation.get("item") or operation.get("value") or "")
        return {
            "type": "Planned",
            "section": section,
            "detail": f"Remove {item}.",
        }
    if op_type == "replace_image":
        asset = operation.get("asset") if isinstance(operation.get("asset"), dict) else {}
        return {
            "type": "Planned",
            "section": "Assets",
            "detail": f"Use attachment {asset.get('name', 'selected asset')}.",
        }
    if op_type == "translate_catalog":
        language = str(operation.get("language") or "requested language")
        return {
            "type": "Planned",
            "section": "Language",
            "detail": f"Prepare {language} translation.",
        }
    return {
        "type": "Planned",
        "section": "Notes",
        "detail": "Capture request for manual review.",
    }
