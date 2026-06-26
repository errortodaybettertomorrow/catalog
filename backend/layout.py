from __future__ import annotations

import math
from dataclasses import dataclass
from textwrap import wrap
from typing import Any

from .catalog_schema import normalize_catalog_model


@dataclass(frozen=True)
class LayoutConfig:
    page_width: float = 612
    page_height: float = 792
    margin: float = 54
    gutter: float = 18
    title_line_height: float = 24
    body_line_height: float = 13
    section_gap: float = 14
    block_padding: float = 12
    table_row_min_height: float = 24
    image_min_height: float = 120
    image_max_height: float = 220
    image_aspect_ratio: float = 1.35


DEFAULT_LAYOUT = LayoutConfig()


def build_layout_preview(
    structured_catalog: dict[str, Any],
    template_id: str | None = None,
    config: LayoutConfig = DEFAULT_LAYOUT,
) -> dict[str, Any]:
    catalog = normalize_catalog_model(structured_catalog)
    resolved_template_id = template_id or catalog.get("template_id") or "technical_catalog"
    content_width = config.page_width - (config.margin * 2)
    column_width = (content_width - config.gutter) / 2
    pages: list[dict[str, Any]] = [{"page_number": 1, "blocks": []}]
    warnings: list[str] = []
    y_cursor = config.margin

    title_height = estimate_text_height(
        catalog["title"],
        width=content_width,
        font_size=20,
        line_height=config.title_line_height,
    )
    y_cursor = add_block(
        pages,
        block(
            "title",
            "Catalog Title",
            config.margin,
            y_cursor,
            content_width,
            title_height,
            {"text": catalog["title"]},
        ),
        config,
    )

    summary_text = catalog.get("summary") or ""
    if summary_text:
        summary_height = estimate_text_height(
            summary_text,
            width=content_width,
            font_size=10,
            line_height=config.body_line_height,
        )
        y_cursor = add_block(
            pages,
            block(
                "summary",
                "Summary",
                config.margin,
                y_cursor,
                content_width,
                summary_height,
                {"text": summary_text},
            ),
            config,
        )

    specs = catalog.get("specifications", {})
    hero_spec_height = estimate_specs_height(specs, column_width, config)
    image_height = image_height_for_content_pressure(
        specs=specs,
        assets=catalog.get("assets", {}),
        target_width=column_width,
        config=config,
    )
    hero_height = max(hero_spec_height, image_height)
    available_height = config.page_height - config.margin - y_cursor
    if hero_height > available_height:
        hero_height = max(config.image_min_height, available_height)
        warnings.append(
            "Specification summary is dense; review exported rows before approval."
        )
    y_cursor = ensure_page_space(pages, y_cursor, hero_height, config)
    current_page = pages[-1]
    current_page["blocks"].append(
        block(
            "spec_summary",
            "Specification Summary",
            config.margin,
            y_cursor,
            column_width,
            hero_height,
            {
                "row_count": len(specs),
                "dynamic_height": hero_spec_height,
            },
        )
    )
    current_page["blocks"].append(
        block(
            "image",
            "Product Visual",
            config.margin + column_width + config.gutter,
            y_cursor,
            column_width,
            image_height,
            {
                "fit": "contain",
                "asset": primary_asset(catalog.get("assets", {})),
                "min_height": config.image_min_height,
                "max_height": config.image_max_height,
            },
        )
    )
    y_cursor += hero_height + config.section_gap

    y_cursor = add_section_blocks(
        pages,
        y_cursor,
        "features",
        "Features",
        catalog.get("features", []),
        config,
    )
    y_cursor = add_section_blocks(
        pages,
        y_cursor,
        "standard_accessories",
        "Standard Accessories",
        catalog.get("standard_accessories", []),
        config,
    )
    y_cursor = add_section_blocks(
        pages,
        y_cursor,
        "optional_accessories",
        "Optional Accessories",
        catalog.get("optional_accessories", []),
        config,
    )
    y_cursor = add_section_blocks(
        pages,
        y_cursor,
        "notes",
        "Notes",
        catalog.get("notes", []),
        config,
    )

    raw_content = catalog.get("raw_content", "")
    if raw_content and not specs and not catalog.get("features"):
        height = estimate_text_height(
            raw_content,
            width=content_width,
            font_size=9,
            line_height=config.body_line_height,
        )
        y_cursor = add_block(
            pages,
            block(
                "reference",
                "Reference Content",
                config.margin,
                y_cursor,
                content_width,
                height,
                {"text_length": len(raw_content)},
            ),
            config,
        )

    for page in pages:
        used_height = sum(item["height"] for item in page["blocks"])
        if used_height > config.page_height - (config.margin * 2):
            warnings.append(
                f"Page {page['page_number']} content is dense; review visual spacing before approval."
            )

    return {
        "template": resolved_template_id,
        "page_size": {"width": config.page_width, "height": config.page_height},
        "pages": pages,
        "warnings": warnings,
        "rules": {
            "text_wrap": True,
            "page_breaks": "automatic",
            "image_fit": "contain",
            "image_height_range": {
                "min": config.image_min_height,
                "max": config.image_max_height,
            },
        },
    }


def add_section_blocks(
    pages: list[dict[str, Any]],
    y_cursor: float,
    block_type: str,
    label: str,
    items: list[str],
    config: LayoutConfig,
) -> float:
    if not items:
        return y_cursor

    content_width = config.page_width - (config.margin * 2)
    height = estimate_list_height(items, content_width, config)
    return add_block(
        pages,
        block(
            block_type,
            label,
            config.margin,
            y_cursor,
            content_width,
            height,
            {"item_count": len(items)},
        ),
        config,
    )


def add_block(
    pages: list[dict[str, Any]],
    item: dict[str, Any],
    config: LayoutConfig,
) -> float:
    y = ensure_page_space(pages, item["y"], item["height"], config)
    if y != item["y"]:
        item = {**item, "y": y}
    pages[-1]["blocks"].append(item)
    return y + item["height"] + config.section_gap


def ensure_page_space(
    pages: list[dict[str, Any]],
    y_cursor: float,
    needed_height: float,
    config: LayoutConfig,
) -> float:
    max_y = config.page_height - config.margin
    if y_cursor + needed_height <= max_y:
        return y_cursor
    pages.append({"page_number": len(pages) + 1, "blocks": []})
    return config.margin


def block(
    block_type: str,
    label: str,
    x: float,
    y: float,
    width: float,
    height: float,
    meta: dict[str, Any],
) -> dict[str, Any]:
    return {
        "type": block_type,
        "label": label,
        "x": round(x, 2),
        "y": round(y, 2),
        "width": round(width, 2),
        "height": round(height, 2),
        "meta": meta,
    }


def image_height_for_content_pressure(
    *,
    specs: dict[str, str],
    assets: dict[str, Any],
    target_width: float,
    config: LayoutConfig,
) -> float:
    natural_height = target_width / config.image_aspect_ratio
    content_pressure = sum(spec_pressure(field, value) for field, value in specs.items())
    adjusted = natural_height - max(0, content_pressure - 6) * 4
    if primary_asset(assets):
        adjusted += 14
    return clamp(adjusted, config.image_min_height, config.image_max_height)


def estimate_specs_height(
    specs: dict[str, str],
    width: float,
    config: LayoutConfig,
) -> float:
    if not specs:
        return config.image_min_height
    height = 34
    value_width = width * 0.58
    for field, value in specs.items():
        line_count = max(
            1,
            estimated_line_count(str(field), width * 0.35, 9),
            estimated_line_count(str(value), value_width, 9),
        )
        height += max(config.table_row_min_height, line_count * config.body_line_height)
    return height + config.block_padding


def estimate_list_height(
    items: list[str],
    width: float,
    config: LayoutConfig,
) -> float:
    height = 32
    text_width = width - config.block_padding * 2
    for item in items:
        height += estimated_line_count(item, text_width, 10) * config.body_line_height
    return height + config.block_padding


def estimate_text_height(
    text: str,
    *,
    width: float,
    font_size: float,
    line_height: float,
) -> float:
    return estimated_line_count(text, width, font_size) * line_height


def estimated_line_count(text: str, width: float, font_size: float) -> int:
    if not text:
        return 1
    average_char_width = max(font_size * 0.48, 1)
    chars_per_line = max(int(width / average_char_width), 12)
    return max(1, len(wrap(text, width=chars_per_line)) or 1)


def spec_pressure(field: str, value: str) -> int:
    return math.ceil((len(str(field)) + len(str(value))) / 28)


def primary_asset(assets: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(assets, dict) or not assets:
        return None
    for preferred in ("product_image", "hero_image"):
        asset = assets.get(preferred)
        if isinstance(asset, dict):
            return asset
    first = next(iter(assets.values()))
    return first if isinstance(first, dict) else {"name": str(first)}


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))
