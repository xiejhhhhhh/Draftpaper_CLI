"""Explicit, bounded mapping of one external Zotero PDF to an existing work."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from .literature_attachment_integrity import exact_attachment_pdf, hash_attachment_pdf
from .literature_transactions import literature_read_lock, literature_transaction
from .project_state import load_project


def registered_zotero_pdf(source: dict[str, Any]) -> Path:
    """Resolve only the registered file, never enumerate the storage directory."""
    return exact_attachment_pdf(source, kind="Zotero")


def _hash_pdf(path: Path, budget: int) -> str:
    return hash_attachment_pdf(path, budget, kind="Zotero")


def _select(items: list[dict[str, Any]], work_id: str, zotero_key: str) -> dict[str, Any]:
    matches = [item for item in items if item.get("work_id") == work_id]
    if len(matches) != 1:
        raise ValueError("Select one existing canonical work before mapping a Zotero attachment")
    item = matches[0]
    keys = {str(item.get("zotero_key") or "")}
    keys.update(str(record.get("zotero_key") or "") for record in item.get("source_records") or []
                if isinstance(record, dict) and record.get("source_type") in {"zotero", "zotero_collection"})
    if not zotero_key or zotero_key not in keys:
        raise ValueError("Zotero parent key does not match the selected work")
    return item


def register_zotero_attachment(
    project: str | Path, *, work_id: str, zotero_key: str, path: str | Path,
    source_id: str | None = None, attachment_read_budget: int | None = None,
) -> dict[str, Any]:
    """Map or relocate a PDF; this never parses it or grants scientific admission."""
    from .literature_attachment_integrity import attachment_read_budget as validate_budget
    from .literature_repository import project_registry_items, replace_literature_records
    from .literature_sources import _read_registry, _write_registry

    budget = validate_budget(attachment_read_budget)
    root = load_project(project).path
    candidate = Path(path).expanduser()
    if ".." in candidate.parts:
        raise ValueError("Unsafe Zotero attachment path")
    candidate = candidate.absolute()
    probe = {"path": str(candidate.parent), "logical_locator": candidate.name}
    candidate = registered_zotero_pdf(probe)
    identity = source_id or hashlib.sha256(json.dumps([work_id, zotero_key, str(candidate)]).encode()).hexdigest()
    with literature_read_lock(root):
        before = deepcopy(_select(project_registry_items(root), work_id, zotero_key))
        previous = next((source for source in _read_registry(root)["sources"] if source["source_id"] == identity), None)
        if source_id and previous is None:
            raise ValueError("Unknown Zotero attachment source; register it before relocation")
        if previous and (previous.get("source_type"), previous.get("work_id"), previous.get("zotero_key")) != ("zotero_attachment", work_id, zotero_key):
            raise ValueError("Zotero attachment source belongs to a different work or parent key")
        previous = deepcopy(previous)

    # External file I/O is bounded and outside the Core mutation transaction.
    content = _hash_pdf(candidate, budget)
    current = before.get("local_document_id") or (before.get("last_document_parse_receipt") or {}).get("input_sha256")
    if current and str(current).removeprefix("sha256:").lower() != content:
        raise ValueError("Different document content requires explicit version binding, not attachment relocation")
    if previous and str(previous.get("file_id") or "").removeprefix("sha256:") != content:
        raise ValueError("Relocated Zotero attachment has different content")

    source = {**(previous or {}), "source_id": identity, "source_type": "zotero_attachment",
              "work_id": work_id, "zotero_key": zotero_key, "path": str(candidate.parent),
              "logical_locator": candidate.name, "file_id": content, "recursive": False,
              "copy_attachments": False, "retention_policy": (previous or {}).get("retention_policy", "user_curated_preserve")}
    with literature_transaction(root):
        items = project_registry_items(root)
        item = _select(items, work_id, zotero_key)
        registry = _read_registry(root)
        actual = next((record for record in registry["sources"] if record["source_id"] == identity), None)
        if item != before or actual != previous:
            raise ValueError("Zotero attachment inputs changed during verification; retry with the current work")
        records = [record for record in item.get("source_records") or []
                   if not isinstance(record, dict) or record.get("source_id") != identity]
        old_record = next((record for record in item.get("source_records") or []
                           if isinstance(record, dict) and record.get("source_id") == identity), {})
        records.append({**old_record, "source_type": "zotero", "source_id": identity,
                        "zotero_key": zotero_key, "file_id": content, "logical_locator": candidate.name})
        item.update(source_records=records, local_document_id=content, local_file_id=content,
                    local_source_id=identity, local_logical_path=candidate.name)
        sources = [record for record in registry["sources"] if record["source_id"] != identity]
        sources.append(source)
        registry.update(sources=sources, source_count=len(sources))
        _write_registry(root, registry)
        replace_literature_records(root, items)
    return {"status": "relocated" if previous and previous != source else "unchanged" if previous else "registered",
            "source_id": identity, "work_id": work_id, "zotero_key": zotero_key,
            "logical_locator": candidate.name, "content_sha256": content,
            "identity_status": "attachment_mapped_not_document_verified", "parsed": False,
            "scientific_confirmation_changed": False}
