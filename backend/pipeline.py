from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from typing import Any

from .ai.operations import operation_to_change
from .ai.prompt_engine import plan_catalog_edits
from .catalog_schema import (
    apply_catalog_operations,
    build_catalog_model,
    render_catalog_text,
    resolve_spec_update,
)
from .html_renderer import render_catalog_html
from .layout import build_layout_preview


@dataclass(frozen=True)
class PlannerSettings:
    model_name: str | None = None
    api_key: str | None = None
    api_base_url: str | None = None
    timeout_seconds: int = 30


MANUAL_REVIEW_TERMS = (
    "diagram",
    "chart",
    "footer",
    "interference",
    "machining range",
    "power torque",
    "qr",
    "torque",
)


def run_catalog_update_pipeline(
    *,
    catalog_id: str,
    existing_catalog: str,
    previous_catalog: dict[str, Any],
    prompt: str,
    attachments: list[Any],
    planner_settings: PlannerSettings,
    template_id: str | None = None,
) -> dict[str, Any]:
    attachment_text = attachment_source_text(attachments)
    source_pdf = source_pdf_attachment(attachments) or previous_catalog.get("source_pdf")
    current_existing = select_source_text(
        explicit_source=existing_catalog,
        attachment_text=attachment_text,
        previous_catalog=previous_catalog,
    )
    base_model = build_base_model(
        current_existing=current_existing,
        explicit_source=existing_catalog,
        attachment_text=attachment_text,
        previous_catalog=previous_catalog,
        template_id=template_id,
    )
    before_layout = build_layout_preview(base_model, template_id=template_id)
    plan = plan_catalog_edits(
        prompt=prompt,
        attachments=attachments,
        model_name=planner_settings.model_name,
        api_key=planner_settings.api_key,
        api_base_url=planner_settings.api_base_url,
        timeout_seconds=planner_settings.timeout_seconds,
    )
    plan = resolve_plan_from_catalog_context(plan, prompt, base_model)
    field_mappings = map_operations_to_fields(base_model, plan["operations"])
    validation = validate_operations(
        base_model=base_model,
        operations=plan["operations"],
        field_mappings=field_mappings,
        prompt=prompt,
    )
    structured_catalog, operation_changes = apply_catalog_operations(
        base_model,
        plan["operations"],
    )
    if template_id:
        structured_catalog["template_id"] = template_id
    updated_catalog = render_catalog_text(structured_catalog)
    layout_preview = build_layout_preview(structured_catalog, template_id=template_id)
    html_preview = render_catalog_html(structured_catalog, layout_preview)
    changes = build_change_summary(
        before=current_existing,
        after=updated_catalog,
        operation_changes=operation_changes,
        validation=validation,
        layout_preview=layout_preview,
        attachments=attachments,
    )
    visual_diff = build_visual_diff(before_layout, layout_preview, field_mappings)

    return {
        "catalog_id": catalog_id,
        "existing_catalog": current_existing,
        "updated_catalog": updated_catalog,
        "structured_catalog": structured_catalog,
        "layout_preview": layout_preview,
        "html_preview": html_preview,
        "source_pdf": source_pdf,
        "detected_changes": changes,
        "operations": plan["operations"],
        "planned_changes": plan["planned_changes"],
        "ai_metadata": {
            **plan["metadata"],
            "pipeline": "structured_catalog_pipeline",
        },
        "field_mappings": field_mappings,
        "validation": validation,
        "visual_diff": visual_diff,
        "pipeline_metadata": {
            "template_id": layout_preview.get("template"),
            "source": {
                "explicit_source": bool(existing_catalog.strip()),
                "attachment_source": bool(attachment_text),
                "source_pdf": bool(source_pdf),
                "previous_version_source": (
                    not existing_catalog.strip()
                    and not attachment_text
                    and bool(previous_catalog)
                ),
            },
            "stages": [
                "catalog_selection",
                "catalog_ingestion",
                "structured_content_model",
                "prompt_understanding",
                "attachment_extraction",
                "field_layout_mapping",
                "validation_risk_checks",
                "draft_content_update",
                "template_rendering_preview",
                "structured_visual_diff",
            ],
        },
    }


def select_source_text(
    *,
    explicit_source: str,
    attachment_text: str,
    previous_catalog: dict[str, Any],
) -> str:
    previous_existing = str(previous_catalog.get("existing_catalog") or "").strip()
    previous_updated = str(previous_catalog.get("updated_catalog") or "").strip()
    explicit = explicit_source.strip()
    attachment = attachment_text.strip()

    if previous_updated:
        return previous_updated
    return (
        explicit
        or attachment
        or previous_existing
        or ""
    )


def build_base_model(
    *,
    current_existing: str,
    explicit_source: str,
    attachment_text: str,
    previous_catalog: dict[str, Any],
    template_id: str | None,
) -> dict[str, Any]:
    previous_model = previous_catalog.get("structured_catalog")
    if isinstance(previous_model, dict) and previous_catalog.get("updated_catalog"):
        base_model = build_catalog_model("", previous_model)
    else:
        base_model = build_catalog_model(current_existing)
    if template_id and not base_model.get("template_id"):
        base_model["template_id"] = template_id
    return base_model


def resolve_plan_from_catalog_context(
    plan: dict[str, Any],
    prompt: str,
    base_model: dict[str, Any],
) -> dict[str, Any]:
    operations = plan.get("operations", [])
    if any(operation.get("type") != "add_note" for operation in operations):
        return plan

    inferred_operation = infer_spec_update_from_prompt(prompt, base_model)
    if not inferred_operation:
        return plan

    metadata = dict(plan.get("metadata", {}))
    metadata["catalog_context_resolver"] = "spec_field_match"
    return {
        **plan,
        "operations": [inferred_operation],
        "planned_changes": [operation_to_change(inferred_operation)],
        "metadata": metadata,
    }


def infer_spec_update_from_prompt(
    prompt: str,
    base_model: dict[str, Any],
) -> dict[str, Any] | None:
    specs = base_model.get("specifications", {})
    if not isinstance(specs, dict) or not specs:
        return None

    next_value = prompt_update_value(prompt)
    if not next_value:
        return None

    field = best_prompt_field_match(prompt, specs.keys())
    if not field:
        return None

    return {
        "type": "update_spec",
        "field": field,
        "value": next_value,
        "confidence": "catalog_context",
    }


def prompt_update_value(prompt: str) -> str:
    values = [
        clean_prompt_value(match.group(0))
        for match in re.finditer(
            r"[~<>]?\s*\d+(?:\.\d+)?(?:\s*[xX]\s*\d+(?:\.\d+)?)*(?:\s*[A-Za-zÂµÂ²/%.-]+)?",
            prompt,
        )
    ]
    return values[-1] if values else ""


def best_prompt_field_match(prompt: str, fields: Any) -> str | None:
    prompt_tokens = set(normalized_prompt_tokens(prompt))
    best_field = ""
    best_score = 0.0
    for field in fields:
        field_text = str(field)
        field_tokens = normalized_prompt_tokens(field_text)
        if not field_tokens:
            continue
        matched = sum(1 for token in set(field_tokens) if token in prompt_tokens)
        score = matched / len(set(field_tokens))
        if score > best_score:
            best_field = field_text
            best_score = score
    return best_field if best_score >= 0.75 else None


def normalized_prompt_tokens(value: str) -> list[str]:
    raw_tokens = re.findall(r"[A-Za-z0-9]+", str(value).lower())
    tokens = []
    for token in raw_tokens:
        normalized = "axis" if token == "axes" else token
        tokens.append(normalized)
    for index in range(len(raw_tokens) - 1):
        if raw_tokens[index] == "over" and raw_tokens[index + 1] == "all":
            tokens.append("overall")
    return tokens


def clean_prompt_value(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def map_operations_to_fields(
    base_model: dict[str, Any],
    operations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    mappings: list[dict[str, Any]] = []
    for index, operation in enumerate(operations):
        op_type = operation.get("type")
        if op_type == "update_spec":
            mappings.append(map_update_spec(index, base_model, operation))
        elif op_type == "replace_text":
            mappings.append(map_replace_text(index, operation))
        elif op_type in {"add_list_item", "remove_list_item"}:
            section = str(operation.get("section") or "notes")
            mappings.append(
                mapping(index, operation, section, section, section, True)
            )
        elif op_type == "replace_image":
            target = str(operation.get("target") or "product_image")
            mappings.append(
                mapping(index, operation, f"assets.{target}", target, "image", True)
            )
        elif op_type == "translate_catalog":
            mappings.append(
                mapping(index, operation, "all_text_blocks", "language", "all_text", True)
            )
        else:
            mappings.append(
                mapping(index, operation, "notes", "notes", "notes", True)
            )
    return mappings


def map_update_spec(
    index: int,
    base_model: dict[str, Any],
    operation: dict[str, Any],
) -> dict[str, Any]:
    resolved = resolve_spec_update(
        base_model,
        str(operation.get("field") or ""),
        str(operation.get("value") or ""),
        str(operation.get("previous_value") or ""),
    )
    field = resolved["field"]
    current_value = base_model.get("specifications", {}).get(field)
    return mapping(
        index,
        operation,
        f"specifications.{field}",
        field,
        "spec_summary",
        True,
        current_value=current_value,
    )


def map_replace_text(index: int, operation: dict[str, Any]) -> dict[str, Any]:
    target = str(operation.get("target") or "catalog_text").lower()
    if target in {"title", "heading", "catalog title"}:
        return mapping(index, operation, "title", "title", "catalog_title", True)
    return mapping(index, operation, "raw_content", "catalog_text", "reference", True)


def mapping(
    index: int,
    operation: dict[str, Any],
    content_path: str,
    field: str,
    layout_zone: str,
    editable: bool,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "operation_index": index,
        "operation_type": operation.get("type"),
        "content_path": content_path,
        "field": field,
        "layout_zone": layout_zone,
        "editable": editable,
        **extra,
    }


def validate_operations(
    *,
    base_model: dict[str, Any],
    operations: list[dict[str, Any]],
    field_mappings: list[dict[str, Any]],
    prompt: str,
) -> dict[str, Any]:
    warnings: list[dict[str, str]] = []
    risks: list[dict[str, str]] = []

    if mentions_manual_review_area(prompt):
        risks.append(
            risk(
                "manual_review_area",
                "Prompt mentions diagrams, charts, QR, footer, or torque areas that should be reviewed manually.",
            )
        )

    for operation, field_mapping in zip(operations, field_mappings):
        if not field_mapping.get("editable", True):
            risks.append(
                risk(
                    "locked_field",
                    f"{field_mapping.get('content_path')} is not editable by the AI pipeline.",
                )
            )
        if operation.get("type") == "update_spec":
            validate_spec_update(base_model, operation, field_mapping, warnings)
        elif operation.get("type") == "translate_catalog":
            warnings.append(
                warning(
                    "translation_layout",
                    "Translation can expand text; review the layout preview before approval.",
                )
            )

    return {
        "passed": not risks,
        "warnings": warnings,
        "risks": risks,
    }


def validate_spec_update(
    base_model: dict[str, Any],
    operation: dict[str, Any],
    field_mapping: dict[str, Any],
    warnings: list[dict[str, str]],
) -> None:
    field = str(field_mapping.get("field") or "")
    specs = base_model.get("specifications", {})
    current_value = str(specs.get(field) or "")
    previous_value = str(operation.get("previous_value") or "")
    next_value = str(operation.get("value") or "")

    if not current_value:
        warnings.append(
            warning(
                "new_spec_field",
                f"{field} does not exist in the current structured specifications and will be added.",
            )
        )
    if previous_value and previous_value.lower() not in current_value.lower():
        warnings.append(
            warning(
                "old_value_not_found",
                f"Expected old value '{previous_value}' was not found in {field}.",
            )
        )
    if current_value and unit_suffix(current_value) and not unit_suffix(next_value):
        warnings.append(
            warning(
                "unit_inferred",
                f"{field} has an existing unit; the pipeline will preserve it if the prompt omits it.",
            )
        )


def build_change_summary(
    *,
    before: str,
    after: str,
    operation_changes: list[dict[str, str]],
    validation: dict[str, Any],
    layout_preview: dict[str, Any],
    attachments: list[Any],
) -> list[dict[str, str]]:
    changes = operation_changes or summarize_text_diff(before, after)
    for item in validation.get("warnings", []):
        changes.append(
            {
                "type": "Validation Warning",
                "section": item.get("code", "Validation"),
                "detail": item.get("message", ""),
            }
        )
    for item in validation.get("risks", []):
        changes.append(
            {
                "type": "Manual Review",
                "section": item.get("code", "Validation"),
                "detail": item.get("message", ""),
            }
        )
    for layout_warning in layout_preview.get("warnings", []):
        changes.append(
            {
                "type": "Layout Warning",
                "section": "Template",
                "detail": layout_warning,
            }
        )
    changes.extend(attachment_change_summary(attachments))
    return changes


def build_visual_diff(
    before_layout: dict[str, Any],
    after_layout: dict[str, Any],
    field_mappings: list[dict[str, Any]],
) -> dict[str, Any]:
    zones = sorted(
        {
            str(item.get("layout_zone"))
            for item in field_mappings
            if item.get("layout_zone")
        }
    )
    return {
        "changed_layout_zones": zones,
        "before_page_count": len(before_layout.get("pages", [])),
        "after_page_count": len(after_layout.get("pages", [])),
        "warnings": after_layout.get("warnings", []),
    }


def summarize_text_diff(before: str, after: str) -> list[dict[str, str]]:
    if not before and after:
        return [
            {
                "type": "Added",
                "section": "Catalog",
                "detail": "Created catalog content from the request.",
            }
        ]
    if before == after:
        return []

    changes: list[dict[str, str]] = []
    matcher = difflib.SequenceMatcher(a=before.splitlines(), b=after.splitlines())
    for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            changes.append(
                {
                    "type": "Added",
                    "section": f"After line {old_start}",
                    "detail": f"{new_end - new_start} line(s) added.",
                }
            )
        elif tag == "delete":
            changes.append(
                {
                    "type": "Removed",
                    "section": f"Lines {old_start + 1}-{old_end}",
                    "detail": f"{old_end - old_start} line(s) removed.",
                }
            )
        else:
            changes.append(
                {
                    "type": "Modified",
                    "section": f"Lines {old_start + 1}-{old_end}",
                    "detail": f"{old_end - old_start} line(s) replaced with {new_end - new_start} line(s).",
                }
            )
    return changes[:12]


def attachment_source_text(attachments: list[Any]) -> str:
    readable_parts = [
        attachment.text.strip()
        for attachment in attachments
        if getattr(attachment, "text", None) and attachment.text.strip()
    ]
    return "\n\n".join(readable_parts).strip()


def attachment_change_summary(attachments: list[Any]) -> list[dict[str, str]]:
    if not attachments:
        return []
    readable_count = sum(1 for item in attachments if getattr(item, "text", None))
    asset_count = sum(1 for item in attachments if getattr(item, "asset", None))
    detail = f"Reviewed {len(attachments)} attachment(s)."
    if readable_count:
        detail += f" Extracted text from {readable_count} attachment(s)."
    if asset_count:
        detail += f" Stored {asset_count} upload asset(s)."
    return [
        {
            "type": "Reviewed",
            "section": "Attachments",
            "detail": detail,
        }
    ]


def source_pdf_attachment(attachments: list[Any]) -> dict[str, Any] | None:
    for attachment in attachments:
        asset = getattr(attachment, "asset", None)
        if not isinstance(asset, dict):
            continue
        content_type = str(asset.get("content_type") or "").lower().split(";", 1)[0]
        storage_key = str(asset.get("storage_key") or "")
        if content_type == "application/pdf" or storage_key.lower().endswith(".pdf"):
            return asset
    return None


def mentions_manual_review_area(value: str) -> bool:
    normalized = value.lower()
    return any(term in normalized for term in MANUAL_REVIEW_TERMS)


def unit_suffix(value: str) -> str:
    match = re.search(r"\d+(?:\.\d+)?\s*([A-Za-z/%.-]+)", value)
    return match.group(1) if match else ""


def warning(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}


def risk(code: str, message: str) -> dict[str, str]:
    return {"code": code, "message": message}
