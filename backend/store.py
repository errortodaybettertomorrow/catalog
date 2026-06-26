from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from .pipeline import PlannerSettings, run_catalog_update_pipeline


@dataclass(frozen=True)
class AttachmentSummary:
    name: str
    size: int
    content_type: str
    text: str | None = None
    asset: dict[str, Any] | None = None


class CatalogStore:
    def __init__(
        self,
        store_path: Path,
        model_name: str | None = None,
        openai_api_key: str | None = None,
        openai_api_base_url: str | None = None,
        openai_timeout_seconds: int = 30,
        template_id: str | None = None,
    ):
        self.store_path = store_path
        self.model_name = model_name
        self.openai_api_key = openai_api_key
        self.openai_api_base_url = openai_api_base_url
        self.openai_timeout_seconds = openai_timeout_seconds
        self.template_id = template_id
        self._lock = RLock()

    def get_catalog(self, catalog_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._read()["catalogs"].get(catalog_id)

    def get_versions(self, catalog_id: str) -> list[dict[str, Any]]:
        catalog = self.get_catalog(catalog_id)
        if not catalog:
            return []
        return catalog.get("versions", [])

    def update_catalog(
        self,
        *,
        catalog_id: str | None,
        existing_catalog: str,
        prompt: str,
        attachments: list[AttachmentSummary],
        actor: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            resolved_catalog_id = catalog_id or f"catalog-{uuid4().hex[:12]}"
            previous = data["catalogs"].get(resolved_catalog_id, {})
            pipeline_result = run_catalog_update_pipeline(
                catalog_id=resolved_catalog_id,
                existing_catalog=existing_catalog,
                previous_catalog=previous,
                prompt=prompt,
                attachments=attachments,
                planner_settings=PlannerSettings(
                    model_name=self.model_name,
                    api_key=self.openai_api_key,
                    api_base_url=self.openai_api_base_url,
                    timeout_seconds=self.openai_timeout_seconds,
                ),
                template_id=self.template_id,
            )

            version_id = f"v-{uuid4().hex[:12]}"
            version = {
                "version_id": version_id,
                "status": "draft",
                "workflow_status": "draft",
                "created_at": utc_now(),
                "prompt": prompt,
                "existing_catalog": pipeline_result["existing_catalog"],
                "updated_catalog": pipeline_result["updated_catalog"],
                "detected_changes": pipeline_result["detected_changes"],
                "operations": pipeline_result["operations"],
                "planned_changes": pipeline_result["planned_changes"],
                "ai_metadata": pipeline_result["ai_metadata"],
                "structured_catalog": pipeline_result["structured_catalog"],
                "layout_preview": pipeline_result["layout_preview"],
                "html_preview": pipeline_result["html_preview"],
                "source_pdf": pipeline_result["source_pdf"],
                "field_mappings": pipeline_result["field_mappings"],
                "validation": pipeline_result["validation"],
                "visual_diff": pipeline_result["visual_diff"],
                "pipeline_metadata": pipeline_result["pipeline_metadata"],
                "audit_trail": [
                    audit_event(
                        "draft_created",
                        actor,
                        {"prompt": prompt, "version_id": version_id},
                    )
                ],
            }

            versions = [version] + previous.get("versions", [])
            catalog = {
                "catalog_id": resolved_catalog_id,
                "version_id": version_id,
                "status": "draft",
                "workflow_status": "draft",
                "existing_catalog": pipeline_result["existing_catalog"],
                "updated_catalog": pipeline_result["updated_catalog"],
                "detected_changes": pipeline_result["detected_changes"],
                "operations": pipeline_result["operations"],
                "planned_changes": pipeline_result["planned_changes"],
                "ai_metadata": pipeline_result["ai_metadata"],
                "structured_catalog": pipeline_result["structured_catalog"],
                "layout_preview": pipeline_result["layout_preview"],
                "html_preview": pipeline_result["html_preview"],
                "source_pdf": pipeline_result["source_pdf"],
                "field_mappings": pipeline_result["field_mappings"],
                "validation": pipeline_result["validation"],
                "visual_diff": pipeline_result["visual_diff"],
                "pipeline_metadata": pipeline_result["pipeline_metadata"],
                "audit_trail": version["audit_trail"],
                "versions": versions,
            }
            data["catalogs"][resolved_catalog_id] = catalog
            self._write(data)
            return catalog

    def approve_catalog(
        self,
        *,
        catalog_id: str | None,
        version_id: str | None,
        updated_catalog: str,
        actor: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            resolved_catalog_id = catalog_id or f"catalog-{uuid4().hex[:12]}"
            previous = data["catalogs"].get(resolved_catalog_id, {})
            resolved_version_id = version_id or previous.get("version_id") or f"v-{uuid4().hex[:12]}"
            versions = previous.get("versions", [])
            approved_at = utc_now()
            approved_version: dict[str, Any] | None = None

            matched = False
            for version in versions:
                if version.get("version_id") == resolved_version_id:
                    version["status"] = "approved"
                    version["workflow_status"] = "approved"
                    version["approved_at"] = approved_at
                    version["updated_catalog"] = updated_catalog
                    version.setdefault("audit_trail", []).append(
                        audit_event(
                            "approved",
                            actor,
                            {"version_id": resolved_version_id},
                        )
                    )
                    matched = True
                    approved_version = version
                    break

            if not matched:
                approved_version = {
                    "version_id": resolved_version_id,
                    "status": "approved",
                    "workflow_status": "approved",
                    "created_at": approved_at,
                    "approved_at": approved_at,
                    "existing_catalog": previous.get("existing_catalog", ""),
                    "updated_catalog": updated_catalog,
                    "detected_changes": previous.get("detected_changes", []),
                    "operations": previous.get("operations", []),
                    "planned_changes": previous.get("planned_changes", []),
                    "ai_metadata": previous.get("ai_metadata", {}),
                    "structured_catalog": previous.get("structured_catalog"),
                    "layout_preview": previous.get("layout_preview"),
                    "html_preview": previous.get("html_preview", ""),
                    "source_pdf": previous.get("source_pdf"),
                    "field_mappings": previous.get("field_mappings", []),
                    "validation": previous.get("validation", {}),
                    "visual_diff": previous.get("visual_diff", {}),
                    "pipeline_metadata": previous.get("pipeline_metadata", {}),
                    "audit_trail": [
                        audit_event(
                            "approved",
                            actor,
                            {"version_id": resolved_version_id},
                        )
                    ],
                }
                versions.insert(0, approved_version)

            catalog = {
                "catalog_id": resolved_catalog_id,
                "version_id": resolved_version_id,
                "status": "approved",
                "workflow_status": "approved",
                "existing_catalog": previous.get("existing_catalog", ""),
                "updated_catalog": updated_catalog,
                "detected_changes": (
                    approved_version.get("detected_changes", [])
                    if approved_version
                    else []
                ),
                "operations": approved_version.get("operations", []) if approved_version else [],
                "planned_changes": approved_version.get("planned_changes", []) if approved_version else [],
                "ai_metadata": approved_version.get("ai_metadata", {}) if approved_version else {},
                "structured_catalog": approved_version.get("structured_catalog") if approved_version else None,
                "layout_preview": approved_version.get("layout_preview") if approved_version else None,
                "html_preview": approved_version.get("html_preview", "") if approved_version else "",
                "source_pdf": approved_version.get("source_pdf") if approved_version else None,
                "field_mappings": approved_version.get("field_mappings", []) if approved_version else [],
                "validation": approved_version.get("validation", {}) if approved_version else {},
                "visual_diff": approved_version.get("visual_diff", {}) if approved_version else {},
                "pipeline_metadata": approved_version.get("pipeline_metadata", {}) if approved_version else {},
                "audit_trail": approved_version.get("audit_trail", []) if approved_version else [],
                "versions": versions,
            }
            data["catalogs"][resolved_catalog_id] = catalog
            self._write(data)
            return catalog

    def transition_catalog(
        self,
        *,
        catalog_id: str | None,
        version_id: str | None,
        workflow_status: str,
        actor: str | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            data = self._read()
            resolved_catalog_id = catalog_id or ""
            if not resolved_catalog_id:
                raise ValueError("Catalog ID is required.")
            previous = data["catalogs"].get(resolved_catalog_id)
            if not previous:
                raise KeyError(resolved_catalog_id)

            resolved_version_id = version_id or previous.get("version_id")
            version = find_version(previous.get("versions", []), resolved_version_id)
            if not version:
                raise KeyError(resolved_version_id or "")

            current_status = str(version.get("workflow_status") or version.get("status") or "")
            validate_transition(current_status, workflow_status)
            changed_at = utc_now()
            version["status"] = workflow_status
            version["workflow_status"] = workflow_status
            version[f"{workflow_status}_at"] = changed_at
            version.setdefault("audit_trail", []).append(
                audit_event(
                    workflow_status,
                    actor,
                    {
                        "version_id": resolved_version_id,
                        "reason": reason or "",
                    },
                )
            )

            catalog = {
                **previous,
                "version_id": resolved_version_id,
                "status": workflow_status,
                "workflow_status": workflow_status,
                "existing_catalog": version.get("existing_catalog", previous.get("existing_catalog", "")),
                "updated_catalog": version.get("updated_catalog", previous.get("updated_catalog", "")),
                "detected_changes": version.get("detected_changes", []),
                "operations": version.get("operations", []),
                "planned_changes": version.get("planned_changes", []),
                "ai_metadata": version.get("ai_metadata", {}),
                "structured_catalog": version.get("structured_catalog"),
                "layout_preview": version.get("layout_preview"),
                "html_preview": version.get("html_preview", ""),
                "source_pdf": version.get("source_pdf", previous.get("source_pdf")),
                "field_mappings": version.get("field_mappings", []),
                "validation": version.get("validation", {}),
                "visual_diff": version.get("visual_diff", {}),
                "pipeline_metadata": version.get("pipeline_metadata", {}),
                "audit_trail": version.get("audit_trail", []),
                "versions": previous.get("versions", []),
            }
            data["catalogs"][resolved_catalog_id] = catalog
            self._write(data)
            return catalog

    def _read(self) -> dict[str, Any]:
        if not self.store_path.exists():
            return {"catalogs": {}}
        try:
            data = json.loads(self.store_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise RuntimeError("Catalog store contains invalid JSON.") from exc
        if not isinstance(data, dict) or not isinstance(data.get("catalogs"), dict):
            return {"catalogs": {}}
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.store_path.with_name(
            f"{self.store_path.name}.{uuid4().hex}.tmp"
        )
        temp_path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        temp_path.replace(self.store_path)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def audit_event(
    action: str,
    actor: str | None,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "action": action,
        "actor": actor,
        "timestamp": utc_now(),
        "details": details or {},
    }


def find_version(
    versions: list[dict[str, Any]],
    version_id: str | None,
) -> dict[str, Any] | None:
    if not version_id and versions:
        return versions[0]
    for version in versions:
        if version.get("version_id") == version_id:
            return version
    return None


def validate_transition(current_status: str, next_status: str) -> None:
    allowed = {
        "draft": {"in_review", "approved", "rejected"},
        "in_review": {"approved", "rejected"},
        "approved": {"released", "rejected"},
        "rejected": {"draft"},
        "released": set(),
    }
    if next_status not in {
        "draft",
        "in_review",
        "approved",
        "rejected",
        "released",
    }:
        raise ValueError("Unsupported workflow status.")
    if current_status == next_status:
        return
    if next_status not in allowed.get(current_status, set()):
        raise ValueError(f"Cannot move catalog from {current_status} to {next_status}.")
