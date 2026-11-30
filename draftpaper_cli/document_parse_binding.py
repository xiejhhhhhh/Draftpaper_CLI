"""Bind parser receipts and evidence passages back to reference work identity."""

from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path
from typing import Any

from .project_scaffold import _write_json
from .document_identity import arxiv_attachment_issue, reference_work_id
from .literature_attachment_integrity import selected_pdf_content
from .literature_pdf_abstract import LOCAL_ABSTRACT_FIELDS, local_pdf_abstract_fields, without_unverified_pdf_abstract
from .literature_local_attachments import PendingLocalAttachment, attach_source_to_work
from .literature_transactions import literature_write
from .state_kernel import atomic_write_bytes, atomic_write_json


def parse_storage_key(receipt: dict[str, Any]) -> str:
    fingerprint = str(receipt.get("request_fingerprint") or "")
    if re.fullmatch(r"[a-fA-F0-9]{64}", fingerprint):
        return fingerprint[:20]
    identity = {key: receipt.get(key) for key in ("input_sha256", "parser", "parser_version", "route", "purpose", "parser_config")}
    return hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:20]


def _bind_local_abstract(item: dict[str, Any], receipt: dict[str, Any], normalized: dict[str, Any]) -> None:
    # Only a current registered attachment and a locally verified parse can supply this field.
    digest = str(receipt.get("input_sha256") or "").removeprefix("sha256:").casefold()
    selected = str(selected_pdf_content(item) or "").removeprefix("sha256:").casefold()
    if (not re.fullmatch(r"[a-f0-9]{64}", digest) or digest != selected
            or receipt.get("identity_status") != "bound" or receipt.get("parser") != "pypdf"
            or receipt.get("remote_upload") is not False or not receipt.get("source_bindings")
            or normalized.get("document_id") != f"sha256:{digest}"):
        return
    current = without_unverified_pdf_abstract(item)
    if current.get("abstract"):
        return
    pages = ["\n".join(str(block.get("text") or "") for block in page.get("blocks") or [] if isinstance(block, dict))
             for page in (normalized.get("pages") or [])[:2] if isinstance(page, dict)]
    fields = local_pdf_abstract_fields(
        "\f".join(pages), first_page=pages[0] if pages else "", file_sha256=digest,
        source_id=receipt["source_bindings"][0]["source_id"], metadata=item, known_works=[item],
    )
    item["abstract"] = ""
    item.pop("local_abstract_binding", None)
    if current is not item:
        item["pdf_text_excerpt"] = current.get("pdf_text_excerpt") or ""
        if not current.get("evidence_notes"):
            item.pop("evidence_notes", None)
    if fields.get("work_id") == reference_work_id(item) and fields.get("abstract"):
        item.update({key: value for key, value in fields.items() if key == "abstract" or key in LOCAL_ABSTRACT_FIELDS})
        item.pop("local_abstract_reason", None)
        item.setdefault("field_provenance", {})["abstract"] = "identity_bound_local_pdf_abstract"
    else:
        item.update(local_abstract_status="awaiting_material",
                    local_abstract_reason=fields.get("local_abstract_reason") or "pdf_reference_identity_conflict")


@literature_write
def bind_document_parse(
    project: str | Path, *, receipt: dict[str, Any], normalized: dict[str, Any], passages: list[dict[str, Any]],
    pending_material: tuple[PendingLocalAttachment, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    root = Path(project)
    status = receipt.get("status")
    if status is not None and status not in ("parsed", "fallback"):
        return {"status": "skipped", "reason": "parse_receipt_not_usable", "work_id": str(normalized.get("work_id") or receipt.get("work_id") or ""), "passage_count": 0}
    from .references import _load_existing_literature_items, normalize_reference_items

    items = _load_existing_literature_items(root / "references")
    work_id = str(normalized.get("work_id") or receipt.get("work_id") or "")
    if receipt.get("work_id") and normalized.get("work_id") and receipt["work_id"] != normalized["work_id"] or receipt.get("identity_status") == "identity_conflict":
        return {"status": "identity_conflict", "work_id": work_id, "passage_count": 0, "reason": "receipt_and_document_identity_conflict"}
    storage_key = parse_storage_key(receipt)
    input_token = re.sub(r"[^A-Za-z0-9_-]", "_", str(receipt.get("input_sha256") or "unknown").removeprefix("sha256:"))[:16] or "unknown"
    normalized_path = root / "references" / "document_parses" / input_token / storage_key / "normalized_document.json"
    receipt = {**receipt, "normalized_output": normalized_path.relative_to(root).as_posix()}
    quality = normalized.get("quality") or receipt.get("quality") or {}
    low_quality = quality.get("status") in {"failed", "low_quality", "upgrade_recommended", "rejected"}
    if low_quality:
        passages = []
    passage_path = normalized_path.with_name("evidence_passages.jsonl")
    passage_text = "\n".join(json.dumps(item, ensure_ascii=False, sort_keys=True) for item in passages) + ("\n" if passages else "")
    normalized_text = json.dumps(normalized, ensure_ascii=False, indent=2) + "\n"
    receipt.update({
        "normalized_file_sha256": "sha256:" + hashlib.sha256(normalized_text.encode("utf-8")).hexdigest(),
        "passages_output": passage_path.relative_to(root).as_posix(),
        "passages_file_sha256": "sha256:" + hashlib.sha256(passage_text.encode("utf-8")).hexdigest(),
    })
    if normalized_path.is_file():
        try:
            existing = json.loads(normalized_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError("Immutable parse evidence is corrupt; use a new parse version") from exc
        if existing != normalized or not passage_path.is_file() or passage_path.read_text(encoding="utf-8") != passage_text:
            raise ValueError("Immutable parse evidence conflict: one parse key cannot contain different evidence")
    if pending_material is not None:
        from .literature_read_policy import _restricted
        from .literature_sources import _read_registry, _write_registry

        attachment, candidate = pending_material
        selected = attachment.source
        if (quality.get("status") != "passed" or not passages or receipt.get("identity_status") != "bound"
                or receipt.get("parser") != "pypdf" or receipt.get("remote_upload") is not False
                or selected.get("file_id") != receipt.get("input_sha256")
                or selected.get("work_id") != work_id or candidate.get("work_id") != work_id
                or candidate.get("postfetch_state") not in {"accepted_active", "accepted_context_only"}
                or arxiv_attachment_issue(candidate, receipt.get("arxiv_attachment_identity"))
                or any(reference_work_id(row) == work_id for row in items)):
            raise ValueError("Pending local document cannot be adopted without current verified evidence")
        registry = _read_registry(root)
        index = next((i for i, row in enumerate(registry["sources"]) if row["source_id"] == selected["source_id"]), None)
        if index is None or registry["sources"][index] != selected or _restricted(selected):
            raise ValueError("Pending local attachment changed or was restricted before adoption")
        source = {key: value for key, value in selected.items()
                  if key not in {"pending_candidate_sha256", "pending_attachment_read_budget"}}
        registry["sources"][index] = source
        _write_registry(root, registry)
        item, = normalize_reference_items([candidate])
        attach_source_to_work(item, source)
        items.append(item)
    bound = False
    for item in items:
        item_work_id = str(item.get("work_id") or item.get("canonical_work_id") or reference_work_id(item))
        if item_work_id and item_work_id == work_id:
            if item.get("current_project_use") == "retain_only":
                return {"status": "skipped", "reason": "retain_only", "work_id": work_id, "passage_count": 0}
            version_issue = arxiv_attachment_issue(item, receipt.get("arxiv_attachment_identity"))
            if version_issue:
                return {"status": "identity_conflict" if version_issue == "preprint_version_conflict" else "identity_pending",
                        "reason": version_issue, "work_id": work_id, "passage_count": 0}
            if receipt.get("identity_status") not in {None, "bound"}:
                break
            from .literature_read_policy import allowed_source_bindings
            from .literature_sources import _read_registry

            sources = {source["source_id"]: source for source in _read_registry(root)["sources"]}
            receipt["source_bindings"] = allowed_source_bindings(item, sources, receipt.get("input_sha256"))
            if not low_quality:
                _bind_local_abstract(item, receipt, normalized)
            parses = list(item.get("document_parses") or [])
            existing_parse = next((value for value in parses if isinstance(value, dict) and parse_storage_key(value) == storage_key), None)
            if existing_parse is None:
                parses.append(receipt)
                item["basic_analysis_state"] = "stale" if item.get("deep_summary") or item.get("screening_summary") else "pending"
            else:
                recorded = existing_parse.get("source_bindings")
                recorded = recorded if isinstance(recorded, list) else []
                provenance = {
                    (binding["source_id"], binding["file_id"])
                    for binding in [*recorded, *receipt["source_bindings"]]
                    if isinstance(binding, dict) and isinstance(binding.get("source_id"), str)
                    and binding["source_id"] and binding.get("file_id") == "sha256:" + str(receipt.get("input_sha256") or "").removeprefix("sha256:").lower()
                }
                existing_parse.update(receipt)
                existing_parse["source_bindings"] = [{"source_id": source, "file_id": content} for source, content in sorted(provenance)]
            item["document_parses"] = parses
            item["evidence_passages"] = passages
            item["candidate_state"] = "evidence_ready" if passages else "document_parsed"
            item["parser_state"] = "low_quality" if low_quality else "evidence_passages_ready" if passages else "parsed"
            item["binding_status"] = "bound_to_work"
            item["last_document_parse_receipt"] = {
                "input_sha256": receipt.get("input_sha256"),
                "parser": receipt.get("parser"),
                "route": receipt.get("route"),
                "status": receipt.get("status"),
                "work_id": work_id,
            }
            item["document_evidence_bundle"] = {
                "document_id": receipt.get("document_id"),
                "work_id": work_id,
                "parser": receipt.get("parser"),
                "status": "bound_low_quality" if low_quality else "bound_to_work",
                "passage_count": len(passages),
            }
            item["work_id"] = work_id
            bound = True
            break
    if not bound:
        queue_path = root / "references" / "unresolved_document_bindings.json"
        try:
            queue = json.loads(queue_path.read_text(encoding="utf-8")) if queue_path.is_file() else {"schema_version": "dpl.unresolved_document_bindings.v1", "items": []}
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("Cannot read unresolved document bindings; repair before updating") from exc
        if not isinstance(queue, dict) or not isinstance(queue.get("items"), list):
            raise ValueError("Invalid unresolved document bindings; refusing an empty queue fallback")
        queue.setdefault("items", [])
        marker = storage_key
        queue["items"] = [
            value
            for value in queue["items"]
            if not isinstance(value, dict)
            or parse_storage_key(value.get("receipt") or {}) != marker
        ]
        queue["items"].append({"receipt": receipt, "normalized_document": normalized, "evidence_passages": passages, "binding_status": "identity_pending"})
        _write_json(queue_path, queue)
    normalized_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(normalized_path, normalized)
    atomic_write_bytes(passage_path, passage_text.encode("utf-8"))
    refresh = None
    if bound:
        from .literature_repository import replace_literature_records

        refresh = replace_literature_records(root, items)
    return {
        "status": "bound" if bound else "unresolved",
        "work_id": work_id,
        "normalized_output": normalized_path.relative_to(root).as_posix(),
        "passage_count": len(passages),
        "refresh": refresh,
        **({"pending_material_adopted": True} if bound and pending_material is not None else {}),
    }
