from __future__ import annotations

from html import escape
from typing import Any

from .catalog_schema import normalize_catalog_model


def render_catalog_html(
    structured_catalog: dict[str, Any],
    layout_preview: dict[str, Any] | None = None,
) -> str:
    catalog = normalize_catalog_model(structured_catalog)
    template_id = (
        (layout_preview or {}).get("template")
        or catalog.get("template_id")
        or "technical_catalog"
    )
    return "\n".join(
        [
            "<!doctype html>",
            '<html lang="en">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f"<title>{escape(catalog['title'])}</title>",
            f"<style>{catalog_css()}</style>",
            "</head>",
            f'<body data-template="{escape(str(template_id))}">',
            '<main class="catalog-page">',
            render_header(catalog),
            '<section class="catalog-grid">',
            render_specs(catalog),
            render_product_visual(catalog),
            "</section>",
            render_list_section("Features", catalog.get("features", [])),
            render_list_section("Standard Accessories", catalog.get("standard_accessories", [])),
            render_list_section("Optional Accessories", catalog.get("optional_accessories", [])),
            render_list_section("Notes", catalog.get("notes", [])),
            "</main>",
            "</body>",
            "</html>",
        ]
    )


def render_header(catalog: dict[str, Any]) -> str:
    parts = [
        '<header class="catalog-header">',
        f"<h1>{escape(catalog['title'])}</h1>",
    ]
    if catalog.get("summary"):
        parts.append(f"<p>{escape(catalog['summary'])}</p>")
    parts.append("</header>")
    return "\n".join(parts)


def render_specs(catalog: dict[str, Any]) -> str:
    specs = catalog.get("specifications", {})
    rows = [
        '<section class="card spec-card">',
        "<h2>Specification Summary</h2>",
        '<table class="spec-table">',
    ]
    if specs:
        for field, value in specs.items():
            rows.append(
                "<tr>"
                f"<th>{escape(str(field))}</th>"
                f"<td>{escape(str(value))}</td>"
                "</tr>"
            )
    else:
        rows.append('<tr><td colspan="2">No specifications available.</td></tr>')
    rows.extend(["</table>", "</section>"])
    return "\n".join(rows)


def render_product_visual(catalog: dict[str, Any]) -> str:
    asset = primary_asset(catalog.get("assets", {}))
    parts = [
        '<section class="card visual-card">',
        "<h2>Product Visual</h2>",
    ]
    if asset and asset.get("url"):
        parts.append(
            f'<img src="{escape(str(asset["url"]))}" alt="{escape(asset_name(asset))}">'
        )
    else:
        label = asset_name(asset) if asset else "Image area"
        parts.append(f'<div class="image-placeholder">{escape(label)}</div>')
    parts.append("</section>")
    return "\n".join(parts)


def render_list_section(title: str, items: list[str]) -> str:
    if not items:
        return ""
    lines = [
        '<section class="card list-card">',
        f"<h2>{escape(title)}</h2>",
        "<ul>",
    ]
    lines.extend(f"<li>{escape(str(item))}</li>" for item in items)
    lines.extend(["</ul>", "</section>"])
    return "\n".join(lines)


def primary_asset(assets: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(assets, dict):
        return None
    for key in ("product_image", "hero_image"):
        value = assets.get(key)
        if isinstance(value, dict):
            return value
    for value in assets.values():
        if isinstance(value, dict):
            return value
    return None


def asset_name(asset: dict[str, Any] | None) -> str:
    if not asset:
        return "Image area"
    return str(asset.get("name") or "Image area")


def catalog_css() -> str:
    return """
@page { size: letter; margin: 0.6in; }
* { box-sizing: border-box; }
body {
  margin: 0;
  background: #f5f5f5;
  color: #111;
  font-family: Arial, Helvetica, sans-serif;
}
.catalog-page {
  width: min(8.5in, 100%);
  min-height: 11in;
  margin: 0 auto;
  padding: 0.55in;
  background: #fff;
}
.catalog-header {
  border-top: 1px solid #111;
  padding-top: 24px;
  margin-bottom: 24px;
}
h1 {
  margin: 0;
  font-size: 30px;
  line-height: 1.1;
}
h2 {
  margin: 0 0 14px;
  font-size: 16px;
}
.catalog-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 22px;
  align-items: start;
}
.card {
  border: 1px solid #d3d3d3;
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 18px;
}
.spec-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.spec-table th,
.spec-table td {
  border-top: 1px solid #e0e0e0;
  padding: 9px 0;
  text-align: left;
  vertical-align: top;
}
.spec-table th {
  width: 48%;
  padding-right: 14px;
  font-weight: 700;
}
.image-placeholder {
  min-height: 150px;
  border: 2px solid #333;
  display: grid;
  place-items: center;
  color: #333;
}
.visual-card img {
  display: block;
  max-width: 100%;
  height: auto;
}
ul {
  margin: 0;
  padding-left: 20px;
}
li {
  margin: 6px 0;
}
""".strip()
