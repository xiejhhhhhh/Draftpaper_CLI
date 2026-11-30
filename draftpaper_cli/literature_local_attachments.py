"""Reviewed exact-file registration for canonical works and pending material."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Iterator, cast

from .literature_attachment_integrity import attachment_read_budget as validate_budget
from .literature_attachment_integrity import exact_attachment_pdf, hash_attachment_pdf, selected_pdf_content
from .literature_transactions import literature_read_lock, literature_transaction
from .project_state import load_project


def _work(root: Path, items: list[dict[str, Any]], work_id: str) -> tuple[dict[str, Any], str | None]:
    matches = [item for item in items if item.get("work_id") == work_id]
    if len(matches) == 1:
        return matches[0], None
    if not matches:
        from .literature_fetch_requests import material_merge_context, pending_material_candidate

        contract, _, _ = material_merge_context(root)
        pending = pending_material_candidate(root, work_id, contract)
        if pending is not None:
            return pending
    raise ValueError("Select one canonical work or an exact pending discovery work before mapping a local attachment")


def _require_attachment_access(
    root: Path, item: dict[str, Any], source: dict[str, Any], sources: list[dict[str, Any]], digest: str,
    *, label: str = "Pending local attachment",
) -> None:
    from .literature_read_policy import _restricted, body_read_restrictions, document_body_read_issue

    if (_restricted(source) or body_read_restrictions(item, {value["source_id"]: value for value in sources})
            or document_body_read_issue(root, work_id=item["work_id"], input_hash=digest) is not None):
        raise ValueError(f"{label} access is restricted")


def attach_source_to_work(item: dict[str, Any], source: dict[str, Any]) -> None:
    identity, content, name = (source[key] for key in ("source_id", "file_id", "logical_locator"))
    old = item.get("source_records") or []
    records = [entry for entry in old if not isinstance(entry, dict) or entry.get("source_id") != identity]
    previous = next((entry for entry in old if isinstance(entry, dict) and entry.get("source_id") == identity), {})
    records.append({**previous, "source_type": "local_import", "source_id": identity,
                    "file_id": content, "logical_locator": name})
    item.update(source_records=records, local_document_id=content, local_file_id=content,
                local_source_id=identity, local_logical_path=name)


@dataclass(frozen=True)
class PendingLocalAttachment:
    item: dict[str, Any]
    source: dict[str, Any]
    query_contract: dict[str, Any]

    def verify_bytes(self, *, snapshot: BinaryIO | None = None) -> str:
        path = exact_attachment_pdf(self.source)
        budget = validate_budget(self.source.get("pending_attachment_read_budget"))
        digest = hash_attachment_pdf(path, budget, snapshot=snapshot)
        if digest != self.source["file_id"]:
            raise ValueError("Pending local attachment bytes changed; review the exact PDF again")
        return digest

    @contextmanager
    def reviewed_pdf(self) -> Iterator[BinaryIO]:
        # Parse the same bytes that were verified, even if the external path changes.
        with tempfile.SpooledTemporaryFile(max_size=4 * 1024 * 1024, mode="w+b") as storage:
            snapshot = cast(BinaryIO, storage)
            self.verify_bytes(snapshot=snapshot)
            snapshot.seek(0)
            yield snapshot


def select_pending_local_attachment(root: Path, path: Path, work_id: str | None) -> PendingLocalAttachment | None:
    from .document_identity import reference_work_id
    from .literature_fetch_requests import material_merge_context, pending_material_candidate
    from .literature_sources import _read_registry
    from .postfetch_relevance import QUARANTINED_CANDIDATES
    from .references import _load_existing_literature_items

    with literature_read_lock(root):
        sources = _read_registry(root)["sources"]
        selected = None
        for source in sources:
            if source.get("source_type") != "local_attachment" or not source.get("pending_candidate_sha256"):
                continue
            locator = Path(str(source.get("path") or "")) / str(source.get("logical_locator") or "")
            if locator != path and locator != path.resolve():
                continue
            if not work_id or work_id != source.get("work_id") or path != exact_attachment_pdf(source) or selected is not None:
                raise ValueError("Select one reviewed exact PDF and work with register-local-attachment before parsing")
            selected = source
        if selected is None:
            if not work_id or not (root / QUARANTINED_CANDIDATES).is_file():
                return None
            if any(reference_work_id(item) == work_id for item in _load_existing_literature_items(root / "references")):
                return None
        if not work_id:
            return None
        contract, _, _ = material_merge_context(root)
        pending = pending_material_candidate(root, work_id, contract)
        if selected is None:
            if pending is not None:
                raise ValueError("Use register-local-attachment to review this work and exact PDF before parsing")
            return None
        if pending is None or pending[1] != selected["pending_candidate_sha256"]:
            raise ValueError("Pending local attachment discovery changed; review with register-local-attachment")
        if not re.fullmatch(r"[a-f0-9]{64}", str(selected.get("file_id") or "")):
            raise ValueError("Pending local attachment has no reviewed SHA-256")
        _require_attachment_access(root, pending[0], selected, sources, selected["file_id"])
        return PendingLocalAttachment(pending[0], selected, contract)


def register_local_attachment(
    project: str | Path, *, work_id: str, path: str | Path,
    expected_content_sha256: str, source_id: str | None = None,
    attachment_read_budget: int | None = None,
    previous_content_sha256: str | None = None,
) -> dict[str, Any]:
    """Map one reviewed PDF or select a new version, without parsing or confirming it."""
    from .literature_repository import project_registry_items, replace_literature_records
    from .literature_sources import _read_registry, _write_registry

    budget = validate_budget(attachment_read_budget)
    expected = str(expected_content_sha256).removeprefix("sha256:").lower()
    if not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("Reviewed local attachment content SHA-256 is required")
    prior = str(previous_content_sha256 or "").removeprefix("sha256:").lower()
    if previous_content_sha256 is not None and (not re.fullmatch(r"[a-f0-9]{64}", prior) or prior == expected or source_id):
        raise ValueError("Version registration requires different prior and new content SHA-256 values, without --source-id")
    root = load_project(project).path
    candidate = Path(path).expanduser()
    if ".." in candidate.parts:
        raise ValueError("Unsafe local attachment path")
    candidate = candidate.absolute()
    candidate = exact_attachment_pdf({"path": str(candidate.parent), "logical_locator": candidate.name})
    identity_parts = ["local_attachment", work_id, str(candidate), *([prior, expected] if prior else [])]
    identity = source_id or hashlib.sha256(json.dumps(identity_parts).encode()).hexdigest()
    with literature_read_lock(root):
        before, pending_hash = deepcopy(_work(root, project_registry_items(root), work_id))
        sources = _read_registry(root)["sources"]
        current = (selected_pdf_content(before) or "").removeprefix("sha256:").lower()
        if not (source_id or prior) and current == expected:
            mapped = next((entry for entry in sources if entry["source_id"] == before.get("local_source_id")), None)
            if (mapped and mapped.get("source_type") == "local_attachment" and mapped.get("work_id") == work_id
                    and mapped.get("path") == str(candidate.parent) and mapped.get("logical_locator") == candidate.name
                    and mapped.get("file_id") == expected):
                identity = mapped["source_id"]
        previous = next((entry for entry in sources if entry["source_id"] == identity), None)
        if source_id and previous is None:
            raise ValueError("Unknown local attachment source; register it before relocation")
        if previous and (previous.get("source_type"), previous.get("work_id")) != ("local_attachment", work_id):
            raise ValueError("Local attachment source belongs to another work or source type")
        if prior:
            already_selected = (current == expected and previous and before.get("local_source_id") == identity
                                and previous.get("previous_content_sha256") == prior)
            if pending_hash or (current != prior and not already_selected):
                raise ValueError("Previous attachment content does not match the current registered work version")
            _require_attachment_access(root, before, previous or {}, sources, expected, label="Local attachment version")
        if pending_hash:
            _require_attachment_access(root, before, previous or {}, sources, expected)
        previous = deepcopy(previous)

    content = hash_attachment_pdf(candidate, budget)
    if content != expected:
        raise ValueError("Local attachment changed since review; prepare a new migration preview")
    if not prior and current and current != content:
        raise ValueError("Different document content requires explicit version binding, not attachment relocation")
    if previous and str(previous.get("file_id") or "").removeprefix("sha256:") != content:
        raise ValueError("Relocated local attachment has different content")
    source = {
        **(previous or {}), "source_id": identity, "source_type": "local_attachment", "work_id": work_id,
        "path": str(candidate.parent), "logical_locator": candidate.name, "file_id": content,
        "recursive": False, "copy_attachments": False,
        "retention_policy": (previous or {}).get("retention_policy", "user_curated_preserve"),
    }
    if pending_hash:
        source.update(pending_candidate_sha256=pending_hash, pending_attachment_read_budget=budget)
    else:
        source.pop("pending_candidate_sha256", None)
        source.pop("pending_attachment_read_budget", None)
    if prior:
        source["previous_content_sha256"] = prior
    version_changed = bool(prior and current != content)
    with literature_transaction(root):
        items = project_registry_items(root)
        item, current_pending_hash = _work(root, items, work_id)
        registry = _read_registry(root)
        actual = next((entry for entry in registry["sources"] if entry["source_id"] == identity), None)
        if item != before or actual != previous or current_pending_hash != pending_hash:
            raise ValueError("Local attachment inputs changed during verification; review the current work")
        if prior:
            _require_attachment_access(root, item, source, registry["sources"], content, label="Local attachment version")
        if pending_hash:
            _require_attachment_access(root, item, source, registry["sources"], content)
        if source != actual:
            sources = [entry for entry in registry["sources"] if entry["source_id"] != identity]
            sources.append(source)
            registry.update(sources=sources, source_count=len(sources))
            _write_registry(root, registry)
        if not pending_hash and not (source == actual and item.get("local_source_id") == identity
                                     and item.get("local_document_id") == content):
            attach_source_to_work(item, source)
            if version_changed:
                # Invalidate only the current projection; immutable parses and author text remain.
                for field in ("evidence_passages", "document_evidence_bundle", "last_document_parse_receipt",
                              "pdf_text_excerpt", "binding_status", "local_attachment_path", "pdf_path"):
                    item.pop(field, None)
                if item.get("candidate_state") in {"evidence_ready", "document_parsed"}:
                    item.pop("candidate_state", None)
                item["parser_state"] = "verification_required"
                item["basic_analysis_state"] = "stale" if item.get("deep_summary") or item.get("screening_summary") else "pending"
            replace_literature_records(root, items)
    return {
        "status": "version_registered" if version_changed else "relocated" if previous and previous != source else "unchanged" if previous else "registered",
        "source_id": identity, "work_id": work_id, "logical_locator": candidate.name,
        "content_sha256": content, "identity_status": "attachment_mapped_not_document_verified",
        "parsed": False, "scientific_confirmation_changed": False,
        **({"previous_content_sha256": prior} if prior else {}),
        **({"binding_state": "awaiting_document_verification"} if pending_hash else {}),
    }
