from __future__ import annotations

import json
import re
from typing import Any

try:
    from openai import OpenAI, OpenAIError
except ImportError:
    OpenAI = None  # type: ignore[assignment]

    class OpenAIError(Exception):
        pass

from .operations import normalize_operations, operation_to_change


LIST_SECTION_PHRASES = {
    "features": (
        "feature",
        "features",
        "key features",
    ),
    "standard_accessories": (
        "standard accessory",
        "standard accessories",
        "included accessories",
    ),
    "optional_accessories": (
        "optional accessory",
        "optional accessories",
        "optional equipment",
        "options",
    ),
    "notes": (
        "note",
        "notes",
    ),
}

LANGUAGE_ALIASES = {
    "hindi": "Hindi",
    "tamil": "Tamil",
    "telugu": "Telugu",
    "kannada": "Kannada",
    "malayalam": "Malayalam",
    "marathi": "Marathi",
    "gujarati": "Gujarati",
    "bengali": "Bengali",
    "english": "English",
}


def plan_catalog_edits(
    *,
    prompt: str,
    attachments: list[Any],
    model_name: str | None,
    api_key: str | None = None,
    api_base_url: str | None = None,
    timeout_seconds: int = 30,
) -> dict[str, Any]:
    fallback_reason = ""
    if api_key and api_base_url and model_name:
        try:
            model_plan = request_model_plan(
                prompt=prompt,
                attachments=attachments,
                model_name=model_name,
                api_key=api_key,
                api_base_url=api_base_url,
                timeout_seconds=timeout_seconds,
            )
            if model_plan["operations"]:
                return model_plan
            fallback_reason = "model_returned_no_valid_operations"
        except (OpenAIPlannerError, OpenAIError, ValueError, json.JSONDecodeError):
            fallback_reason = "model_planner_unavailable"

    return deterministic_plan(
        prompt=prompt,
        attachments=attachments,
        model_name=model_name,
        fallback_reason=fallback_reason,
    )


def deterministic_plan(
    *,
    prompt: str,
    attachments: list[Any],
    model_name: str | None,
    fallback_reason: str = "",
) -> dict[str, Any]:
    operations = normalize_operations(
        [
            *parse_spec_updates(prompt),
            *parse_text_replacements(prompt),
            *parse_list_additions(prompt),
            *parse_list_removals(prompt),
            *parse_translation_requests(prompt),
            *parse_image_replacements(prompt, attachments),
        ]
    )

    if not operations:
        operations = [
            {
                "type": "add_note",
                "note": prompt.strip(),
                "confidence": "needs_review",
            }
        ]

    attachment_summaries = [
        {
            "name": attachment.name,
            "size": attachment.size,
            "content_type": attachment.content_type,
            "text_available": bool(getattr(attachment, "text", None)),
        }
        for attachment in attachments
    ]

    return {
        "operations": operations,
        "planned_changes": [operation_to_change(operation) for operation in operations],
        "metadata": {
            "planner": "deterministic_rules",
            "model": model_name or "",
            "attachment_count": len(attachments),
            "attachments": attachment_summaries,
            "fallback_reason": fallback_reason,
        },
    }


def request_model_plan(
    *,
    prompt: str,
    attachments: list[Any],
    model_name: str,
    api_key: str,
    api_base_url: str,
    timeout_seconds: int,
) -> dict[str, Any]:
    if OpenAI is None:
        raise OpenAIPlannerError("OpenAI Python SDK is not installed.")

    client = OpenAI(
        api_key=api_key,
        base_url=api_base_url.rstrip("/"),
        timeout=timeout_seconds,
    )
    response = client.responses.create(
        model=model_name,
        store=False,
        input=[
            {
                "role": "system",
                "content": (
                    "You are an AI catalog edit planner. Return JSON only. "
                    "Infer a safe operation plan from a user prompt. "
                    "Allowed operation types are update_spec, replace_text, "
                    "add_list_item, remove_list_item, replace_image, "
                    "translate_catalog, and add_note. Do not invent facts."
                ),
            },
            {
                "role": "user",
                "content": model_prompt(prompt=prompt, attachments=attachments),
            },
        ],
        text={"format": {"type": "json_object"}},
    )

    text = response_text(response)
    parsed = json.loads(text)
    operations = normalize_operations(parsed.get("operations", []))
    attachment_summaries = [
        {
            "name": attachment.name,
            "size": attachment.size,
            "content_type": attachment.content_type,
            "text_available": bool(getattr(attachment, "text", None)),
        }
        for attachment in attachments
    ]
    return {
        "operations": operations,
        "planned_changes": [operation_to_change(operation) for operation in operations],
        "metadata": {
            "planner": "openai_responses",
            "model": field_value(response, "model") or model_name,
            "response_id": field_value(response, "id"),
            "attachment_count": len(attachments),
            "attachments": attachment_summaries,
            "fallback_reason": "",
        },
    }


def model_prompt(*, prompt: str, attachments: list[Any]) -> str:
    attachment_lines = []
    for attachment in attachments:
        text = getattr(attachment, "text", None)
        line = {
            "name": attachment.name,
            "content_type": attachment.content_type,
            "size": attachment.size,
            "text": text[:3000] if text else "",
        }
        attachment_lines.append(line)
    return json.dumps(
        {
            "instruction": (
                "Return JSON with an operations array. Operation fields may include "
                "type, field, previous_value, value, target, find, replace, "
                "section, item, language, asset, note, and confidence."
            ),
            "prompt": prompt,
            "attachments": attachment_lines,
        },
        ensure_ascii=False,
    )


def response_text(payload: Any) -> str:
    direct_text = field_value(payload, "output_text")
    if isinstance(direct_text, str) and direct_text.strip():
        return direct_text

    for item in field_value(payload, "output", []):
        for content in field_value(item, "content", []):
            if field_value(content, "type") == "output_text" and field_value(content, "text"):
                return str(field_value(content, "text"))
    raise OpenAIPlannerError("OpenAI planner returned no output text.")


def field_value(source: Any, key: str, default: Any = "") -> Any:
    if isinstance(source, dict):
        return source.get(key, default)
    return getattr(source, key, default)


def parse_spec_updates(prompt: str) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for match in re.finditer(
        r"\b(?:change|update|replace|set)\s+(.+?)\s+from\s+(.+?)\s+to\s+(.+?)(?=\.|,|;|\band\b|\n|$)",
        prompt,
        flags=re.IGNORECASE,
    ):
        field, previous_value, value = clean_groups(match.groups())
        if field and value:
            operations.append(
                {
                    "type": "update_spec",
                    "field": field,
                    "previous_value": previous_value,
                    "value": value,
                    "confidence": "medium",
                }
            )

    for match in re.finditer(
        r"\b(?:change|update|set)\s+(.+?)\s+to\s+(.+?)(?=\.|,|;|\band\b|\n|$)",
        prompt,
        flags=re.IGNORECASE,
    ):
        field, value = clean_groups(match.groups())
        if not field or not value or is_title_field(field):
            continue
        if " from " in f" {field.lower()} ":
            continue
        if any(
            existing.get("field", "").lower() == field.lower()
            for existing in operations
        ):
            continue
        operations.append(
            {
                "type": "update_spec",
                "field": field,
                "value": value,
                "confidence": "low",
            }
        )

    return operations


def parse_text_replacements(prompt: str) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for match in re.finditer(
        r"\b(?:change|update|set)\s+(?:the\s+)?(?:catalog\s+)?(?:title|heading)\s+to\s+(.+?)(?=\.|,|;|\n|$)",
        prompt,
        flags=re.IGNORECASE,
    ):
        value = clean_text(match.group(1))
        if value:
            operations.append(
                {
                    "type": "replace_text",
                    "target": "title",
                    "value": value,
                    "confidence": "high",
                }
            )

    for match in re.finditer(
        r"\breplace\s+['\"]?(.+?)['\"]?\s+with\s+['\"]?(.+?)['\"]?(?=\.|,|;|\n|$)",
        prompt,
        flags=re.IGNORECASE,
    ):
        find_text, replace_text = clean_groups(match.groups())
        if find_text and replace_text:
            operations.append(
                {
                    "type": "replace_text",
                    "target": "catalog_text",
                    "find": find_text,
                    "replace": replace_text,
                    "confidence": "medium",
                }
            )
    return operations


def parse_list_additions(prompt: str) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for match in re.finditer(
        r"\badd\s+(.+?)\s+(?:under|to|in)\s+(.+?)(?=\.|,|;|\band\b|\n|$)",
        prompt,
        flags=re.IGNORECASE,
    ):
        item, section_text = clean_groups(match.groups())
        section = list_section_from_text(section_text)
        if item and section:
            operations.append(
                {
                    "type": "add_list_item",
                    "section": section,
                    "item": item,
                    "confidence": "high",
                }
            )
    return operations


def parse_list_removals(prompt: str) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for match in re.finditer(
        r"\bremove\s+(.+?)\s+from\s+(.+?)(?=\.|,|;|\band\b|\n|$)",
        prompt,
        flags=re.IGNORECASE,
    ):
        item, section_text = clean_groups(match.groups())
        section = list_section_from_text(section_text)
        if item and section:
            operations.append(
                {
                    "type": "remove_list_item",
                    "section": section,
                    "item": item,
                    "confidence": "high",
                }
            )
    return operations


def parse_translation_requests(prompt: str) -> list[dict[str, Any]]:
    normalized = prompt.lower()
    operations = []
    for key, language in LANGUAGE_ALIASES.items():
        if f"translate" in normalized and key in normalized:
            operations.append(
                {
                    "type": "translate_catalog",
                    "language": language,
                    "confidence": "medium",
                }
            )
            break
    return operations


def parse_image_replacements(
    prompt: str,
    attachments: list[Any],
) -> list[dict[str, Any]]:
    normalized = prompt.lower()
    if not any(word in normalized for word in ("image", "photo", "picture", "hero")):
        return []
    image_attachment = next(
        (
            attachment
            for attachment in attachments
            if attachment.content_type.lower().startswith("image/")
        ),
        None,
    )
    if not image_attachment:
        return []
    asset = getattr(image_attachment, "asset", None)
    if not isinstance(asset, dict):
        asset = {
            "name": image_attachment.name,
            "content_type": image_attachment.content_type,
            "size": image_attachment.size,
        }
    return [
        {
            "type": "replace_image",
            "target": "product_image",
            "asset": asset,
            "confidence": "medium",
        }
    ]


def list_section_from_text(value: str) -> str | None:
    normalized = value.lower().replace("_", " ")
    for section, phrases in LIST_SECTION_PHRASES.items():
        if any(phrase in normalized for phrase in phrases):
            return section
    return None


def is_title_field(value: str) -> bool:
    normalized = value.lower()
    return normalized in {"title", "heading", "catalog title", "the title", "the heading"}


def clean_groups(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(clean_text(value) for value in values)


def clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().strip('"').strip("'").strip()


class OpenAIPlannerError(RuntimeError):
    pass
