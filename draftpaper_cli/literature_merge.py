"""Preview/apply transactions for multi-source literature synchronization."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .literature_repository import write_literature_registry
from .literature_transactions import literature_write
from .literature_sources import collect_registered_sources
from .project_scaffold import _write_json
from .project_state import load_project
from .state_kernel import atomic_write_json
from .references import _load_existing_literature_items, _reference_identity, normalize_reference_items, refresh_reference_outputs, write_reference_outputs


PREVIEW_RELATIVE_PATH = "references/literature_merge_preview.json"
MATERIAL_PREVIEW_RELATIVE_PATH = "references/literature_material_merge_preview.json"
RECEIPT_RELATIVE_PATH = "references/literature_merge_receipt.json"


def _packet_hash(payload: dict[str, Any]) -> str:
    body = {key: value for key, value in payload.items() if key not in {"packet_hash", "created_at"}}
    return "sha256:" + hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return default


def _baseline_binding(references_dir: Path) -> dict[str, str | None]:
    return {
        name: "sha256:" + hashlib.sha256((references_dir / name).read_bytes()).hexdigest()
        if (references_dir / name).is_file() else None
        for name in ("literature_items.json", "literature_work_registry.json", "literature_source_registry.json")
    }


def _field_changes(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    changes: list[str] = []
    for key in sorted(set(before) | set(after)):
        if before.get(key) != after.get(key):
            changes.append(key)
    return changes


@literature_write
def build_literature_merge_preview(
    project: str | Path,
    *,
    incoming: list[dict[str, Any]] | None = None,
    mode: str = "augment",
    source_report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = load_project(project)
    material = isinstance(source_report, dict) and "material_request_binding" in source_report
    if material and mode != "augment":
        raise ValueError("Material request binding requires an augment-only merge")
    preview_relative = MATERIAL_PREVIEW_RELATIVE_PATH if material else PREVIEW_RELATIVE_PATH
    baseline = _load_existing_literature_items(state.path / "references") if mode != "replace" else []
    incoming_items = [item for item in incoming or [] if isinstance(item, dict) and str(item.get("title") or "").strip()]
    if material:
        incoming_ids = {_reference_identity(item) for item in incoming_items}
        merged = normalize_reference_items([*[item for item in baseline if _reference_identity(item) not in incoming_ids], *incoming_items])
    else:
        merged = normalize_reference_items([*baseline, *incoming_items])
    baseline_map = {_reference_identity(item): item for item in baseline if _reference_identity(item)}
    merged_map = {_reference_identity(item): item for item in merged if _reference_identity(item)}
    additions = sorted(set(merged_map) - set(baseline_map))
    changes = [
        {
            "work_id": work_id,
            "title": str(merged_map[work_id].get("title") or ""),
            "changed_fields": _field_changes(baseline_map[work_id], merged_map[work_id]),
        }
        for work_id in sorted(set(baseline_map) & set(merged_map))
        if _field_changes(baseline_map[work_id], merged_map[work_id])
    ]
    payload: dict[str, Any] = {
        "schema_version": "dpl.literature_merge_packet.v2" if material else "dpl.literature_merge_packet.v1",
        "project_path": str(state.path),
        "mode": mode,
        "baseline_binding": _baseline_binding(state.path / "references"),
        "baseline_count": len(baseline),
        "incoming_count": len(incoming_items),
        "proposed_count": len(merged),
        "added_work_ids": additions,
        "changed_records": changes,
        "preserved_work_ids": sorted(set(baseline_map) & set(merged_map)),
        "incoming": deepcopy(incoming_items),
        "source_report": source_report or {},
    }
    payload["packet_hash"] = _packet_hash(payload)
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    _write_json(state.path / preview_relative, payload)
    return {
        "status": "preview",
        "packet_hash": payload["packet_hash"],
        "preview": preview_relative,
        "baseline_count": len(baseline),
        "incoming_count": len(incoming_items),
        "proposed_count": len(merged),
        "added_count": len(additions),
        "changed_count": len(changes),
    }


def _merge_rollback_receipt(project: str | Path, *, packet_hash: str) -> None:
    state = load_project(project)
    atomic_write_json(state.path / RECEIPT_RELATIVE_PATH, {
        "schema_version": "dpl.literature_merge_receipt.v1",
        "status": "rolled_back",
        "packet_hash": packet_hash,
        "rollback_reason": "apply_failed",
        "applied_at": datetime.now(timezone.utc).isoformat(),
    })


def _selected_preview(root: Path, packet_hash: str) -> tuple[str, dict[str, Any]]:
    matches = [
        (relative, payload)
        for relative in (PREVIEW_RELATIVE_PATH, MATERIAL_PREVIEW_RELATIVE_PATH)
        if isinstance(payload := _read_json(root / relative, {}), dict)
        and str(payload.get("packet_hash") or "") == str(packet_hash)
    ]
    if len(matches) != 1:
        raise ValueError("Literature merge packet hash does not match the current preview.")
    return matches[0]


def apply_literature_merge(project: str | Path, *, packet_hash: str) -> dict[str, Any]:
    from .literature_material_requests import material_result_guard
    from .literature_transactions import literature_read_lock

    state = load_project(project)
    with literature_read_lock(state.path):
        relative, payload = _selected_preview(state.path, packet_hash)
        if relative == MATERIAL_PREVIEW_RELATIVE_PATH:
            report = payload.get("source_report")
            binding = report.get("material_request_binding") if isinstance(report, dict) else None
            if not isinstance(binding, dict) or not isinstance(binding.get("request_id"), str) or not isinstance(binding.get("result_ref"), dict):
                raise ValueError("Invalid material request binding")
            with material_result_guard(state.path, request_id=binding["request_id"], result_ref=binding["result_ref"]):
                return _apply_literature_merge(state.path, packet_hash=packet_hash)
        return _apply_literature_merge(state.path, packet_hash=packet_hash)


@literature_write(on_rollback=_merge_rollback_receipt)
def _apply_literature_merge(project: str | Path, *, packet_hash: str) -> dict[str, Any]:
    state = load_project(project)
    relative, payload = _selected_preview(state.path, packet_hash)
    expected_schema = "dpl.literature_merge_packet.v2" if relative == MATERIAL_PREVIEW_RELATIVE_PATH else "dpl.literature_merge_packet.v1"
    if payload.get("schema_version") != expected_schema:
        raise ValueError("Incompatible literature merge preview schema or location")
    if _packet_hash(payload) != str(packet_hash):
        raise ValueError("Literature merge preview contents changed after hashing.")
    references_dir = state.path / "references"
    if payload.get("baseline_binding") != _baseline_binding(references_dir):
        raise ValueError("Literature merge baseline changed or is unbound; regenerate the preview before applying.")
    report = payload.get("source_report") or {}
    if relative == MATERIAL_PREVIEW_RELATIVE_PATH:
        from .literature_fetch_requests import verify_material_merge_binding

        if payload.get("mode") != "augment" or not isinstance(report, dict):
            raise ValueError("Invalid material request binding mode")
        expected = verify_material_merge_binding(state.path, payload)
        from .literature_repository import project_registry_items, replace_literature_records

        records = project_registry_items(state.path)
        records = [expected if item["work_id"] == expected["work_id"] else item for item in records]
        if report["material_request_binding"].get("pending_candidate_sha256"):
            records.append(expected)
        result = replace_literature_records(state.path, records)
    elif isinstance(report, dict) and "material_request_binding" in report:
        raise ValueError("Material request binding requires the versioned material preview")
    else:
        result = write_reference_outputs(
            state.path,
            payload.get("incoming") or [],
            query=str(state.metadata.get("idea") or ""),
            search_queries={"mode": "apply_literature_merge", "merge_mode": str(payload.get("mode") or "augment"), "packet_hash": packet_hash},
        )
    registry = write_literature_registry(state.path, _load_existing_literature_items(state.path / "references"))
    receipt = {
        "schema_version": "dpl.literature_merge_receipt.v1",
        "status": "applied",
        "packet_hash": packet_hash,
        "snapshot_hash": _read_json(state.path / "references" / "literature_snapshot.json", {}).get("snapshot_hash"),
        "registry_hash": registry.get("registry_hash"),
        "result": {"item_count": result.get("item_count"), "outputs": result.get("outputs")},
        "applied_at": datetime.now(timezone.utc).isoformat(),
    }
    _write_json(state.path / RECEIPT_RELATIVE_PATH, receipt)
    return {"status": "applied", "packet_hash": packet_hash, "receipt": RECEIPT_RELATIVE_PATH, "registry": registry, "item_count": result.get("item_count")}


def sync_literature_sources(project: str | Path, *, apply: bool = False, packet_hash: str | None = None) -> dict[str, Any]:
    state = load_project(project)
    if apply and packet_hash:
        return apply_literature_merge(state.path, packet_hash=packet_hash)
    items, report = collect_registered_sources(state.path)
    preview = build_literature_merge_preview(state.path, incoming=items, mode="augment", source_report=report)
    if not apply:
        return {**preview, "source_collection": report}
    return apply_literature_merge(state.path, packet_hash=packet_hash or str(preview["packet_hash"]))


def repair_literature_identities(project: str | Path, *, apply: bool = False) -> dict[str, Any]:
    state = load_project(project)
    items = _load_existing_literature_items(state.path / "references")
    normalized = normalize_reference_items(items)
    changes = [
        {"title": item.get("title"), "before": original.get("work_id"), "after": item.get("work_id")}
        for original, item in zip(items, normalized)
        if str(original.get("work_id") or "") != str(item.get("work_id") or "")
    ]
    preview = {"schema_version": "dpl.literature_identity_repair.v1", "status": "preview", "change_count": len(changes), "changes": changes}
    _write_json(state.path / "references" / "literature_identity_repair_preview.json", preview)
    if not apply:
        return {"status": "preview", "preview": "references/literature_identity_repair_preview.json", "change_count": len(changes)}
    result = write_reference_outputs(state.path, normalized, query=str(state.metadata.get("idea") or ""), search_queries={"merge_mode": "replace", "mode": "repair_literature_identities"}, limit=max(30, len(normalized)))
    registry = write_literature_registry(state.path, _load_existing_literature_items(state.path / "references"))
    return {"status": "applied", "change_count": len(changes), "item_count": result.get("item_count"), "registry": registry}


def rebuild_literature_index(
    project: str | Path, *, attachment_read_budget: int | None = None, reading_plan: str | None = None,
    record_reading_plan: bool = False,
) -> dict[str, Any]:
    result = refresh_reference_outputs(project, attachment_read_budget=attachment_read_budget, reading_plan=reading_plan,
                                       record_reading_plan=record_reading_plan)
    return {
        "status": "rebuilt",
        "review_index": result.get("review_index"),
        "detail_index": result.get("detail_index"),
        "outputs": result.get("outputs") or [],
        "item_count": result.get("item_count", 0),
        "snapshot_hash": result.get("snapshot_hash"),
        "manifest": result.get("manifest"),
        "review_publication": result.get("review_publication"),
    }
