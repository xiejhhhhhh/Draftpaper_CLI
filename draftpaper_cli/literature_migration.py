"""Hash-bound migration helpers for legacy literature summary indexes."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .literature_identity import canonical_work_id
from .literature_integrity import parse_literature_index
from .literature_repository import write_literature_registry
from .project_scaffold import _write_json
from .project_state import load_project
from .literature_transactions import (
    COMMIT_PATH,
    _outputs,
    _safe_managed_path,
    literature_read_lock,
    literature_transaction,
    literature_write,
    verify_literature_commit,
)
from .state_kernel import atomic_write_bytes
from .references import (
    _literature_snapshot_hash,
    _write_literature_output_manifest,
    _write_reference_projection_bundle,
    _load_existing_literature_items,
    _set_reference_manifest_outputs,
    normalize_reference_items,
)


PREVIEW_RELATIVE_PATH = "references/literature_migration_preview.json"
RECEIPT_RELATIVE_PATH = "references/literature_migration_receipt.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _packet_hash(payload: dict[str, Any]) -> str:
    body = {key: value for key, value in payload.items() if key not in {"packet_hash", "created_at"}}
    encoded = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid literature migration input; no fallback is permitted") from exc


def _managed_names(root: Path, items: list[dict[str, Any]] | None = None) -> list[str]:
    from .literature_html import _safe_filename

    names = set(_outputs(root)) - {COMMIT_PATH, PREVIEW_RELATIVE_PATH, RECEIPT_RELATIVE_PATH}
    names.update(
        f"references/literature_summaries/{index:02d}_{_safe_filename(str(item.get('bibtex_key') or ''), 'paper')}.html"
        for index, item in enumerate(items or [], start=1)
    )
    return sorted(names)


def _input_binding(root: Path, index: Path, items: list[dict[str, Any]]) -> dict[str, Any]:
    # The output manifest is a derived commit projection and can be refreshed
    # when this preview is published; it is not a migration input.
    names = set(_managed_names(root, items)) - {"references/literature_output_manifest.json"}
    return {
        "source_index_sha256": _sha256(index),
        "artifacts": {name: _sha256(path) if path.is_file() else None for name in sorted(names) for path in [_safe_managed_path(root, name)]},
    }


def _archive_path(root: Path, relative: str) -> Path:
    path = root / relative
    prefix = root / ".draftpaper/literature_migration_backups"
    if path.parent != prefix or not re.fullmatch(r"[a-f0-9]{16}-[a-f0-9]{32}", path.name) or not path.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError("Unsafe migration rollback archive")
    return path


def _save_archive(root: Path, packet_hash: str, names: list[str]) -> tuple[Path, dict[str, Any]]:
    relative = f".draftpaper/literature_migration_backups/{packet_hash.removeprefix('sha256:')[:16]}-{uuid4().hex}"
    directory = _archive_path(root, relative)
    directory.mkdir(parents=True)
    entries = []
    for index, name in enumerate(names):
        path = _safe_managed_path(root, name)
        existed = path.is_file()
        entries.append({"path": name, "existed": existed, "sha256": _sha256(path) if existed else None})
        if existed:
            shutil.copyfile(path, directory / f"{index}.bak")
    manifest = {"schema_version": "dpl.literature_migration_archive.v2", "packet_hash": packet_hash, "entries": entries}
    _write_json(directory / "manifest.json", manifest)
    return directory, manifest


def _restore_archive(root: Path, directory: Path, manifest: dict[str, Any]) -> None:
    validated = []
    for index, entry in enumerate(manifest["entries"]):
        if not isinstance(entry, dict) or type(entry.get("existed")) is not bool:
            raise ValueError("Invalid migration archive entry")
        path = _safe_managed_path(root, str(entry.get("path") or ""))
        backup = directory / f"{index}.bak"
        if entry["existed"] and (not backup.is_file() or backup.is_symlink() or _sha256(backup) != entry.get("sha256")):
            raise ValueError("Migration archive integrity changed")
        validated.append((path, backup, entry["existed"]))
    for path, backup, existed in validated:
        if existed:
            atomic_write_bytes(path, backup.read_bytes())
        elif path.is_file():
            path.unlink()


def _as_float(value: Any) -> float | None:
    if value in {None, "", "n/a", "not evaluated", "legacy zero ambiguous"}:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _column_map(headers: list[str], row: list[str]) -> dict[str, str]:
    return {
        str(header).casefold(): str(row[index]).strip() if index < len(row) else ""
        for index, header in enumerate(headers)
    }


def _existing_match(row: dict[str, str], existing: list[dict[str, Any]]) -> dict[str, Any] | None:
    key = row.get("citation key", "").strip().casefold()
    title = row.get("title", "").strip().casefold()
    for item in existing:
        if key and str(item.get("bibtex_key") or "").strip().casefold() == key:
            return deepcopy(item)
    for item in existing:
        if title and str(item.get("title") or "").strip().casefold() == title:
            return deepcopy(item)
    return None


def _source_records(row: dict[str, str]) -> list[dict[str, Any]]:
    records = []
    for source in (part.strip() for part in row.get("source categories", "").split(",")):
        if source:
            records.append({
                "source_type": source,
                "provider": source if source not in {"manual", "unknown"} else "",
                "logical_locator": row.get("local locator") or "legacy_index.html",
                "retention_policy": row.get("retention") or "legacy_preserved",
            })
    return records or [{"source_type": row.get("origin") or "legacy_index", "logical_locator": "legacy_index.html"}]


def _legacy_item(row: dict[str, str], existing: dict[str, Any] | None, index: int) -> dict[str, Any]:
    item = existing or {
        "title": row.get("title") or f"Legacy literature item {index + 1}",
        "authors": [],
        "year": "",
        "abstract": "",
        "publication": "",
    }
    item["title"] = item.get("title") or row.get("title") or f"Legacy literature item {index + 1}"
    item["bibtex_key"] = item.get("bibtex_key") or row.get("citation key") or f"legacy{index + 1}"
    item["source_records"] = list(item.get("source_records") or []) + _source_records(row)
    item["reference_origin"] = item.get("reference_origin") or row.get("origin") or "legacy_index"
    item["selection_policy"] = item.get("selection_policy") or row.get("retention") or "legacy_preserved"
    item["pdf_read_status"] = item.get("pdf_read_status") or row.get("pdf/parser") or "not_parsed"
    item["candidate_state"] = item.get("candidate_state") or row.get("candidate state") or "legacy_imported"
    contexts = [part.strip() for part in row.get("context", "").split(",") if part.strip()]
    if contexts:
        existing_contexts: list[str] = item.get("search_contexts") or []
        item["search_contexts"] = sorted(set([*existing_contexts, *contexts]))
        item["search_context"] = item.get("search_context") or contexts[0]
    if row.get("zotero collection") and row.get("zotero collection") != "n/a":
        item["zotero_collection"] = item.get("zotero_collection") or row["zotero collection"]

    # A legacy table cannot prove that a zero was calculated under the current
    # score contract. Preserve the fact that the cell was zero, but make its
    # interpretation explicit and non-computable until an authorized rerun.
    statuses = dict(item.get("score_status") or {})
    provenance = dict(item.get("score_provenance") or {})
    for field, column in (
        ("citation_weight", "citation weight"),
        ("relevance_score", "relevance"),
        ("journal_score", "journal authority"),
    ):
        observed = _as_float(row.get(column))
        existing_value = _as_float(item.get(field))
        if (observed == 0.0 or existing_value == 0.0 or row.get(column) == "legacy zero ambiguous") and not provenance and not item.get("score_context_hash"):
            item[field] = None
            statuses[field] = "legacy_zero_ambiguous"
        elif existing_value is not None:
            item[field] = existing_value
            statuses.setdefault(field, "legacy_preserved")
        elif observed is not None:
            item[field] = observed
            statuses[field] = "legacy_preserved"
        else:
            item[field] = None
            statuses[field] = "not_evaluated"
    item["score_status"] = statuses
    item["score_provenance"] = provenance
    item["legacy_migration"] = {
        "source": "literature_summaries/index.html",
        "row_number": index + 1,
        "score_interpretation": "legacy_zero_ambiguous" if any(statuses.get(field) == "legacy_zero_ambiguous" for field in ("citation_weight", "relevance_score", "journal_score")) else "preserved",
    }
    item["work_id"] = str(item.get("work_id") or canonical_work_id(item))
    item["canonical_work_id"] = item["work_id"]
    return item


def _migration_items(project_root: Path, index_path: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    from .literature_legacy_review import import_compact_review

    existing = normalize_reference_items(_load_existing_literature_items(project_root / "references"))
    compact = import_compact_review(index_path, existing) if index_path.is_file() else None
    parsed = parse_literature_index(index_path)
    if parsed.get("status") != "parsed":
        raise ValueError(f"Legacy literature index is {parsed.get('status')}: {index_path}")
    headers = list(parsed.get("headers") or [])
    rows = list(parsed.get("rows") or [])
    proposed = deepcopy(existing)
    positions = {item["work_id"]: index for index, item in enumerate(proposed)}
    for index, row in enumerate(rows if compact is None else []):
        columns = _column_map(headers, row)
        item = _legacy_item(columns, _existing_match(columns, existing), index)
        position = positions.get(item["work_id"])
        if position is None:
            positions[item["work_id"]] = len(proposed)
            proposed.append(item)
        else:
            proposed[position] = item
    items = normalize_reference_items(proposed if compact is None else compact)
    legacy_zero_count = sum(
        1
        for item in items
        if any((item.get("score_status") or {}).get(field) == "legacy_zero_ambiguous" for field in ("citation_weight", "relevance_score", "journal_score"))
    )
    parser_counts: dict[str, int] = {}
    for item in items:
        status = str(item.get("pdf_read_status") or "not_parsed")
        parser_counts[status] = parser_counts.get(status, 0) + 1
    return items, {
        "index_sha256": _sha256(index_path),
        "index_row_count": len(rows),
        "existing_item_count": len(existing),
        "proposed_item_count": len(items),
        "legacy_zero_ambiguous_count": legacy_zero_count,
        "pdf_status_counts": parser_counts,
    }


@literature_write
def build_literature_migration_preview(
    project: str | Path,
    *,
    index: str | Path | None = None,
) -> dict[str, Any]:
    state = load_project(project)
    index_path = Path(index).expanduser().resolve() if index else state.path / "references" / "literature_summaries" / "index.html"
    items, counts = _migration_items(state.path, index_path)
    snapshot = _read_json(state.path / "references" / "literature_snapshot.json", {})
    payload: dict[str, Any] = {
        "schema_version": "dpl.literature_migration_preview.v2",
        "project_path": str(state.path),
        "source_index": "references/literature_summaries/index.html" if index is None else str(index_path),
        "before_snapshot_hash": snapshot.get("snapshot_hash"),
        "mode": "local_only_no_network_no_reparse",
        "counts": counts,
        "work_ids": [str(item.get("work_id") or "") for item in items],
        "items": items,
        "input_binding": _input_binding(state.path, index_path, items),
        "handmade_review_action": "archive_before_replace" if (state.path / "references/review/index.html").is_file() else "none",
    }
    payload["packet_hash"] = _packet_hash(payload)
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    _write_json(state.path / PREVIEW_RELATIVE_PATH, payload)
    return {
        "status": "preview",
        "preview": PREVIEW_RELATIVE_PATH,
        "packet_hash": payload["packet_hash"],
        "handmade_review_action": payload["handmade_review_action"],
        **counts,
    }


def migrate_literature_index(
    project: str | Path,
    *,
    index: str | Path | None = None,
    apply: bool = False,
    packet_hash: str | None = None,
) -> dict[str, Any]:
    if apply:
        if not packet_hash:
            raise ValueError("Apply requires the explicit reviewed migration packet hash")
        return apply_literature_migration(project, packet_hash=packet_hash)
    return build_literature_migration_preview(project, index=index)


def _write_migrated_outputs(root: Path, items: list[dict[str, Any]], packet_hash: str) -> dict[str, Any]:
    references = root / "references"
    references.mkdir(parents=True, exist_ok=True)
    search_queries = _read_json(references / "search_queries.json", {})
    snapshot_hash = _literature_snapshot_hash(items, search_queries)
    snapshot_payload = {
        "schema_version": "dpl.literature_snapshot.v2",
        "snapshot_hash": snapshot_hash,
        "merge_mode": "legacy_migration",
        "item_count": len(items),
        "baseline_count": len(items),
        "incoming_count": 0,
        "migration_packet_hash": packet_hash,
        "work_ids": [str(item.get("work_id") or "") for item in items],
    }
    _write_json(references / "literature_merge_report.json", {
        "schema_version": "dpl.literature_merge_report.v1",
        "status": "migrated",
        "merge_mode": "legacy_migration",
        "baseline_count": len(items),
        "incoming_count": 0,
        "final_count": len(items),
        "preserved_work_ids": [str(item.get("work_id") or "") for item in items],
        "dropped_work_ids": [],
        "snapshot_hash": snapshot_hash,
        "migration_packet_hash": packet_hash,
    })
    projection = _write_reference_projection_bundle(
        references,
        items,
        snapshot_hash=snapshot_hash,
        query=str(search_queries.get("idea") or ""),
        snapshot_payload=snapshot_payload,
        review_migration=True,
    )
    items = projection["items"]
    outputs = projection["html_outputs"]
    from .bibliography import build_reference_registry
    build_reference_registry(root)
    registry = write_literature_registry(root, items)
    _set_reference_manifest_outputs(root)
    manifest = _write_literature_output_manifest(references, snapshot_hash)
    return {"snapshot_hash": snapshot_hash, "outputs": outputs, "registry": registry, "manifest": manifest}


def _validated_applied_archive(root: Path, receipt: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    if receipt.get("schema_version") != "dpl.literature_migration_receipt.v2" or receipt.get("status") != "applied":
        raise ValueError("Invalid migration archive receipt; legacy whole-tree rollback is not permitted")
    archive = _archive_path(root, str(receipt.get("rollback_archive") or ""))
    manifest_path = archive / "manifest.json"
    manifest = _read_json(manifest_path, {})
    if not isinstance(manifest, dict) or manifest.get("schema_version") != "dpl.literature_migration_archive.v2" or not isinstance(manifest.get("entries"), list) or not isinstance(manifest.get("after"), dict) or manifest.get("packet_hash") != receipt.get("packet_hash") or manifest_path.is_symlink() or _sha256(manifest_path) != receipt.get("archive_sha256"):
        raise ValueError("Invalid migration archive integrity")
    entries = manifest["entries"]
    if any(not isinstance(entry, dict) or type(entry.get("existed")) is not bool for entry in entries):
        raise ValueError("Invalid migration archive entry")
    names = [str(entry.get("path") or "") for entry in entries]
    if len(set(names)) != len(entries) or set(names) != set(manifest["after"]):
        raise ValueError("Invalid migration archive output contract")
    for index, entry in enumerate(entries):
        path = _safe_managed_path(root, names[index])
        backup = archive / f"{index}.bak"
        if entry["existed"] and (not backup.is_file() or backup.is_symlink() or _sha256(backup) != entry.get("sha256")):
            raise ValueError("Migration archive integrity changed")
        if (_sha256(path) if path.is_file() else None) != manifest["after"][names[index]]:
            raise ValueError("Migration result changed; create and review a new preview")
    return archive, manifest


def apply_literature_migration(project: str | Path, *, packet_hash: str) -> dict[str, Any]:
    state = load_project(project)
    with literature_read_lock(state.path):
        payload = _read_json(state.path / PREVIEW_RELATIVE_PATH, {})
        if not isinstance(payload, dict) or payload.get("schema_version") != "dpl.literature_migration_preview.v2" or payload.get("packet_hash") != packet_hash or _packet_hash(payload) != packet_hash:
            raise ValueError("Literature migration preview hash does not match the current preview.")
        items = payload.get("items")
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError("Invalid migration preview items")
        receipt = _read_json(_safe_managed_path(state.path, RECEIPT_RELATIVE_PATH), {})
        if isinstance(receipt, dict) and receipt.get("packet_hash") == packet_hash and receipt.get("status") == "applied":
            # A replay is a verified read, never a second migration or an
            # excuse to overwrite facts edited since the reviewed operation.
            commit = verify_literature_commit(state.path)
            if commit.get("status") != "complete" or commit.get("outcome") != "committed":
                raise ValueError("Migration result is incomplete; run a Core recovery action")
            _validated_applied_archive(state.path, receipt)
            return {"status": "applied", "reused": True, "receipt": RECEIPT_RELATIVE_PATH, "snapshot_hash": receipt.get("snapshot_hash"), "item_count": len(items)}
        index = state.path / str(payload.get("source_index") or "")
        if payload.get("input_binding") != _input_binding(state.path, index, items):
            raise ValueError("Literature migration inputs changed; create and review a new preview")
        names = _managed_names(state.path, items)
        backup_root, archive = _save_archive(state.path, packet_hash, names)

        def failure_receipt():
            _write_json(state.path / RECEIPT_RELATIVE_PATH, {"schema_version": "dpl.literature_migration_receipt.v2", "status": "rolled_back", "packet_hash": packet_hash, "rollback_reason": "apply_failed"})

        with literature_transaction(state.path, on_rollback=failure_receipt, extra_outputs=tuple(names)):
            result = _write_migrated_outputs(state.path, items, packet_hash)
            archive["after"] = {name: _sha256(path) if path.is_file() else None for name in names for path in [_safe_managed_path(state.path, name)]}
            _write_json(backup_root / "manifest.json", archive)
            receipt = {
                "schema_version": "dpl.literature_migration_receipt.v2", "status": "applied", "packet_hash": packet_hash,
                "snapshot_hash": result["snapshot_hash"], "source_index": payload.get("source_index"), "counts": payload.get("counts") or {},
                "rollback_archive": backup_root.relative_to(state.path).as_posix(), "archive_sha256": _sha256(backup_root / "manifest.json"),
                "applied_at": datetime.now(timezone.utc).isoformat(), "rollback_available": True,
            }
            _write_json(state.path / RECEIPT_RELATIVE_PATH, receipt)
        return {"status": "applied", "receipt": RECEIPT_RELATIVE_PATH, **result, "item_count": len(items)}


def rollback_literature_migration(project: str | Path, *, receipt: str | Path | None = None) -> dict[str, Any]:
    """Restore only hash-checked, explicitly archived managed outputs."""
    state = load_project(project)
    receipt_path = state.path / (receipt or RECEIPT_RELATIVE_PATH)
    if receipt_path != state.path / RECEIPT_RELATIVE_PATH or receipt_path.is_symlink():
        raise ValueError("Unsafe migration receipt path")
    with literature_read_lock(state.path):
        payload = _read_json(receipt_path, {})
        if not isinstance(payload, dict):
            raise ValueError("Invalid migration archive receipt; legacy whole-tree rollback is not permitted")
        archive, manifest = _validated_applied_archive(state.path, payload)
        names = [str(entry["path"]) for entry in manifest["entries"]]
        with literature_transaction(state.path, extra_outputs=tuple(names)):
            _restore_archive(state.path, archive, manifest)
            payload = {**payload, "status": "rolled_back", "rolled_back_at": datetime.now(timezone.utc).isoformat()}
            _write_json(receipt_path, payload)
        return {"status": "rolled_back", "receipt": RECEIPT_RELATIVE_PATH, "restored_from": archive.relative_to(state.path).as_posix()}
