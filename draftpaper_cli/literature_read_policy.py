"""Recheck permission and evidence integrity for shared read-only projections."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .document_identity import arxiv_attachment_issue, expected_arxiv_attachment
from .literature_pdf_abstract import local_abstract_pending, without_unverified_pdf_abstract


BODY_FIELDS = (
    "abstract", "pdf_text_excerpt", "fulltext", "full_text", "text", "body", "markdown",
    "evidence_passages", "evidence_notes", "deep_summary", "screening_summary", "document_parses",
    "document_evidence_bundle", "last_document_parse_receipt",
    "teaching_enrichment", "legacy_review_notes", "screening_admission_reason", "screening_admission_suggestion", "admission_assessment",
)
RESTRICTED_POLICIES = {"retain_only", "metadata_only", "revoked", "prohibited", "disabled"}
MAX_SHARED_PASSAGE_BYTES = 2 * 1024 * 1024
MAX_SHARED_NORMALIZED_BYTES = 8 * 1024 * 1024
REVIEW_INPUT_CONTRACT = "dpl.literature_review_input.v1"


def _hide_body_fields(item: dict[str, Any], fields: tuple[str, ...] = BODY_FIELDS) -> None:
    # Notes can quote any body source, including an invalidated parse.
    for field in (*fields, "evidence_notes"):
        value = item.get(field)
        # A short decision code carries no source prose. Preserve metadata
        # without treating the suggestion as verified scientific admission.
        if (field == "screening_admission_suggestion" and isinstance(value, str)
                and len(value) <= 16 and value.strip().casefold() in {"accept", "exclude", "defer"}):
            continue
        item.pop(field, None)


class _PassageReadBudgetExceeded(ValueError):
    pass


class _NormalizedReadBudgetExceeded(ValueError):
    pass


def _restricted(value: Mapping[str, Any]) -> bool:
    restricted = False
    for key in ("current_project_use", "retention_policy", "evidence_access", "access_policy", "status"):
        policy = value.get(key)
        if policy is not None and not isinstance(policy, str):
            raise ValueError(f"Invalid literature permission policy: {key}")
        restricted = restricted or policy in RESTRICTED_POLICIES
    return restricted


def readable_literature_items(root: Path, items: list[dict[str, Any]], *, selected_work_ids: set[str] | None = None, membership: Mapping[str, Any] | None = None, attachment_read_budget: int | None = None, required_parse_capabilities: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    return literature_read_projections(
        root, items, selected_work_ids=selected_work_ids, membership=membership,
        attachment_read_budget=attachment_read_budget, required_parse_capabilities=required_parse_capabilities,
    )[0]


def literature_read_projections(
    root: Path, items: list[dict[str, Any]], *, selected_work_ids: set[str] | None = None,
    membership: Mapping[str, Any] | None = None, attachment_read_budget: int | None = None,
    required_parse_capabilities: frozenset[str] = frozenset(), include_review: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build strict and optional display-only records with a single attachment verification pass."""
    from .literature_sources import _read_registry
    from .literature_attachment_integrity import AttachmentVerifier

    sources = {source["source_id"]: source for source in _read_registry(root)["sources"]}
    verifier = AttachmentVerifier(attachment_read_budget)
    needed = set(selected_work_ids) if selected_work_ids is not None else {item["work_id"] for item in items}
    for item in items:
        bindings = item.get("analysis_bindings")
        if item["work_id"] not in needed or not isinstance(bindings, Mapping):
            continue
        for packets in bindings.values():
            for packet in packets if isinstance(packets, list) else []:
                fields = packet.get("fields") if isinstance(packet, Mapping) else None
                for field in fields.values() if isinstance(fields, Mapping) else []:
                    refs = field.get("dependencies") if isinstance(field, Mapping) else None
                    if isinstance(refs, list):
                        needed.update(str(ref["work_id"]) for ref in refs if isinstance(ref, Mapping) and isinstance(ref.get("work_id"), str))
    originals = {item["work_id"]: item for item in items}
    copied = deepcopy(items)
    deferred = {}
    for item in copied:
        item.pop("verified_pdf_links", None)
        item.pop("analysis_field_states", None)
        item.pop("analysis_target_hashes", None)
        item.pop("parse_requirement_state", None)
        item.pop("attachment_state", None)
        item.pop("review_verification_deferred", None)
        item.pop("recovered_reading", None)
        if item["work_id"] not in needed:
            _hide_body_fields(item)
            item["evidence_access"] = "not_requested"
            continue
        requirements = required_parse_capabilities if selected_work_ids is not None and item["work_id"] in selected_work_ids else frozenset()
        apply_shared_read_policy(root, item, sources, attachment_verifier=verifier, required_parse_capabilities=requirements)
        original = originals[item["work_id"]]
        if include_review and item.get("attachment_state") == "read_budget_exceeded":
            declared = _deferred_review_inputs(root, original, item, sources)
            if declared is not None:
                deferred[item["work_id"]] = declared
        if item.get("evidence_access") != "metadata_only":
            from .literature_analysis_dependencies import ANALYSIS_FIELDS, SUMMARY_FIELDS, analysis_target_hash

            item["analysis_target_hashes"] = {
                name: {field: analysis_target_hash(original[name], field) for field in ANALYSIS_FIELDS}
                for name in SUMMARY_FIELDS if isinstance(original.get(name), Mapping)
            }
    review = [dict(item) for item in copied] if deferred else copied
    if deferred:
        for item in review:
            declared = deferred.get(item["work_id"])
            if declared is not None:
                _restore_saved_review(item, declared)
    if any(item.get("analysis_bindings") for item in items):
        from .literature_analysis_dependencies import apply_analysis_dependency_policy
        from .literature_membership import literature_membership
        from .project_state import load_project

        project_id = str(load_project(root).metadata.get("project_id") or "")
        snapshot = {
            "schema_version": "dpl.shared_literature_snapshot.v1", "status": "available",
            "project_id": project_id, "scope": "candidates", "items": copied,
            "membership": membership if membership is not None else literature_membership(root, project_id=project_id, items=items),
        }
        apply_analysis_dependency_policy(snapshot, original_items=items, selected_work_ids=selected_work_ids)
        if deferred:
            apply_analysis_dependency_policy({**snapshot, "items": review}, original_items=items,
                                             selected_work_ids=selected_work_ids, deferred_review_inputs=deferred)
    if include_review and (root / "references/review/recovered_reading.json").exists():
        from .literature_analysis_recovery import attach_recovered_reading, read_recovered_reading
        from .project_state import load_project

        notes = read_recovered_reading(root, str(load_project(root).metadata.get("project_id") or ""))
        if notes:
            if review is copied:
                review = [dict(item) for item in copied]
            attach_recovered_reading(review, originals, sources, notes)
    return copied, review


def _deferred_review_inputs(root: Path, original: Mapping[str, Any], item: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]]) -> dict[str, Any] | None:
    # A budget miss cannot override a known permission, identity or version failure.
    if body_read_restrictions(original, sources) or item.get("evidence_access") in {"metadata_only", "not_requested"}:
        return None
    content = _content_id(item.get("current_document_content"))
    receipts = original.get("document_parses") or []
    matching = [receipt for receipt in receipts if isinstance(receipt, Mapping)
                and _content_id(receipt.get("input_sha256")) == content
                and not arxiv_attachment_issue(original, receipt.get("arxiv_attachment_identity"))]
    if not content or receipts and not matching:
        return None
    for receipt in matching:
        if (receipt.get("work_id") != item["work_id"] or receipt.get("status") not in (None, "parsed", "fallback")
                or any(not re.fullmatch(r"sha256:[a-f0-9]{64}", str(receipt.get(field) or ""))
                       for field in ("normalized_file_sha256", "passages_file_sha256"))):
            return None
        try:
            if not all(_evidence_file(root, receipt.get(key)).is_file() for key in ("normalized_output", "passages_output")):
                return None
        except (OSError, ValueError):
            return None
    # Declared inputs may explain an old binding; they are not evidence and
    # never leave this function's callers as parse receipts or raw passages.
    return {**original, "current_document_content": item["current_document_content"], "document_parses": matching}


def _restore_saved_review(item: dict[str, Any], declared: Mapping[str, Any]) -> None:
    from .literature_analysis_dependencies import ANALYSIS_FIELDS, SUMMARY_FIELDS

    fields = ANALYSIS_FIELDS - {"read_status", "pdf_excerpt"}
    for name in SUMMARY_FIELDS:
        summary = declared.get(name)
        if isinstance(summary, Mapping):
            if name == "deep_summary" and summary.get("read_status") == "metadata_abstract_only" and not declared.get("abstract"):
                continue  # A title-derived template is not a saved interpretation.
            item[name] = {key: deepcopy(value) for key, value in summary.items() if key in fields}
        elif isinstance(summary, str) and summary.strip():
            item[name] = {"one_sentence": summary}
    legacy = declared.get("legacy_review_notes")
    if isinstance(legacy, Mapping) and _content_id(legacy.get("source_sha256")) and isinstance(legacy.get("fields"), Mapping):
        item["legacy_review_notes"] = {"source_sha256": legacy["source_sha256"],
                                       "fields": {key: deepcopy(value) for key, value in legacy["fields"].items() if key in fields}}
    item["review_verification_deferred"] = True


def body_read_restrictions(item: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]]) -> list[str]:
    state = item.get("candidate_state")
    if state is not None and not isinstance(state, str):
        raise ValueError("Invalid literature permission policy: candidate_state")
    issues = []
    if _restricted(item) or state in {"quarantined", "identity_conflict", "rejected", "excluded"}:
        issues.append("body_access_restricted")
    records = [source for source in item.get("source_records") or [] if isinstance(source, Mapping)]
    if any(_restricted(source) or _restricted(sources.get(str(source.get("source_id") or ""), {})) for source in records):
        issues.append("source_permission_requires_rebinding")
    return issues


def _content_id(value: Any) -> str:
    token = str(value or "").removeprefix("sha256:").lower()
    return "sha256:" + token if re.fullmatch(r"[a-f0-9]{64}", token) else ""


def allowed_source_bindings(item: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]], input_hash: Any) -> list[dict[str, str]]:
    """Resolve current registered permissions for exactly one attachment."""
    content = _content_id(input_hash)
    if not content:
        return []
    matches = set()
    for record in item.get("source_records") or []:
        if not isinstance(record, Mapping):
            continue
        source_id = str(record.get("source_id") or "")
        source = sources.get(source_id)
        if source and not _restricted(record) and not _restricted(source) and _content_id(record.get("file_id")) == content:
            matches.add(source_id)
    return [{"source_id": source_id, "file_id": content} for source_id in sorted(matches)]


def _proven_remaining_source(item: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]], receipt: Mapping[str, Any]) -> bool:
    recorded = receipt.get("source_bindings")
    if not isinstance(recorded, list):
        return False
    allowed = allowed_source_bindings(item, sources, receipt.get("input_sha256"))
    return any(binding in allowed for binding in recorded if isinstance(binding, dict))


def document_body_read_issue(root: Path, *, work_id: str | None, input_hash: str) -> dict[str, Any] | None:
    from .literature_sources import _read_registry
    from .literature_transactions import literature_read_lock
    from .references import _load_existing_literature_items

    with literature_read_lock(root):
        sources = {source["source_id"]: source for source in _read_registry(root)["sources"]}
        for item in _load_existing_literature_items(root / "references"):
            selected = work_id and work_id in {item.get("work_id"), item.get("canonical_work_id")}
            attached = str(item.get("local_file_id") or "").removeprefix("sha256:") == input_hash
            restrictions = body_read_restrictions(item, sources) if selected or attached else []
            if restrictions == ["source_permission_requires_rebinding"] and allowed_source_bindings(item, sources, input_hash):
                continue
            if restrictions:
                reason = "retain_only" if item.get("current_project_use") == "retain_only" else "body_access_restricted"
                return {"status": "skipped", "reason": reason, "receipt": {"input_sha256": input_hash, "work_id": item.get("work_id") or item.get("canonical_work_id"), "remote_upload": False, "status": "skipped"}}
    return None


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def _evidence_file(root: Path, relative: Any) -> Path:
    detail = Path(str(relative or ""))
    path = root / detail
    boundary = root / "references/document_parses"
    if detail.is_absolute() or ".." in detail.parts or not path.resolve().is_relative_to(boundary.resolve()) or not boundary.resolve().is_relative_to(root) or any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise ValueError("Unsafe shared evidence path")
    return path


def _verified_passages(path: Path, expected_hash: str) -> list[dict[str, Any]]:
    with path.open("rb") as handle:
        content = handle.read(MAX_SHARED_PASSAGE_BYTES + 1)
    if len(content) > MAX_SHARED_PASSAGE_BYTES:
        raise _PassageReadBudgetExceeded("Shared passage bytes exceed the read budget; integrity is not yet verified")
    if "sha256:" + hashlib.sha256(content).hexdigest() != expected_hash:
        raise ValueError("Shared passage bytes fail integrity")
    rows = [json.loads(line) for line in content.decode("utf-8").splitlines() if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("Invalid shared passage record")
    return rows


def _verified_normalized_capabilities(path: Path, expected_hash: str, work_id: str) -> set[str]:
    from .document_parse_quality import normalized_parse_capabilities

    with path.open("rb") as handle:
        content = handle.read(MAX_SHARED_NORMALIZED_BYTES + 1)
    if len(content) > MAX_SHARED_NORMALIZED_BYTES:
        raise _NormalizedReadBudgetExceeded("Normalized evidence exceeds the capability read budget")
    if "sha256:" + hashlib.sha256(content).hexdigest() != expected_hash:
        raise ValueError("Normalized evidence bytes fail integrity")
    document = json.loads(content)
    if not isinstance(document, Mapping) or document.get("work_id") != work_id:
        raise ValueError("Normalized evidence work identity mismatch")
    return normalized_parse_capabilities(document)


def apply_shared_read_policy(root: Path, item: dict[str, Any], sources: Mapping[str, Mapping[str, Any]], *, attachment_verifier=None, required_parse_capabilities: frozenset[str] = frozenset()) -> None:
    """Mutate a copied projection only, never the canonical record or evidence."""
    from .literature_attachment_integrity import AttachmentVerifier, selected_pdf_content

    sanitized = without_unverified_pdf_abstract(item)
    if sanitized is not item:
        item.clear()
        item.update(sanitized)
    if local_abstract_pending(item):
        _hide_body_fields(item, ("deep_summary", "screening_summary", "teaching_enrichment"))
    requirements = required_parse_capabilities
    if requirements:
        item["parse_requirement_state"] = {"required": sorted(requirements), "status": "unavailable", "reason": "no_verified_parse"}
    restrictions = body_read_restrictions(item, sources)
    item["current_document_content"] = selected_pdf_content(item) or item.get("local_file_id")
    receipts = item.get("document_parses") or []
    if restrictions:
        proven = [] if "body_access_restricted" in restrictions else [
            receipt for receipt in receipts
            if isinstance(receipt, Mapping) and _proven_remaining_source(item, sources, receipt)
        ]
        # Unattributed summaries remain blocked even when a different source
        # proves that particular parse bytes are still legally readable.
        _hide_body_fields(item)
        if "source_permission_requires_rebinding" in restrictions:
            item["evidence_issues"] = ["source_permission_requires_rebinding"]
        if not proven:
            item["evidence_access"] = "metadata_only"
            if requirements:
                item["parse_requirement_state"]["reason"] = restrictions[0]
            return
        receipts = proven
        item["basic_analysis_state"] = "stale"
        item["evidence_issues"] = ["source_permission_requires_analysis_rebinding"]
    verifier = attachment_verifier if attachment_verifier is not None else AttachmentVerifier()
    attachment = verifier.verify(root, item, sources)
    item["attachment_state"] = attachment
    binding = item.get("local_abstract_binding")
    if isinstance(binding, Mapping) and (
        attachment != "content_verified"
        or not any(row["source_id"] == binding["source_id"]
                   for row in allowed_source_bindings(item, sources, binding["file_sha256"]))
    ):
        _hide_body_fields(item, ("abstract", "deep_summary", "screening_summary", "teaching_enrichment"))
        item.pop("local_abstract_binding", None)
        item.update(local_abstract_status="awaiting_material", local_abstract_reason="local_abstract_attachment_unverified")
    pdf_links = ([{"kind": "local", "href": path.resolve().as_uri()}
                  for path in verifier.verified_paths(item.get("current_document_content"))]
                 if attachment == "content_verified" else [])
    versioned_attachment = expected_arxiv_attachment(item) is not None
    if pdf_links and not versioned_attachment:
        item["verified_pdf_links"] = pdf_links
    if attachment in {"content_changed", "unsafe_locator", "read_budget_exceeded"}:
        _hide_body_fields(item, ("document_parses", "evidence_passages", "deep_summary", "screening_summary", "document_evidence_bundle", "pdf_text_excerpt", "last_document_parse_receipt", "teaching_enrichment", "legacy_review_notes", "screening_admission_reason", "screening_admission_suggestion", "admission_assessment"))
        item["basic_analysis_state"] = "stale"
        item["parser_state"] = "read_budget_exceeded" if attachment == "read_budget_exceeded" else "verification_required"
        item["evidence_issues"] = [*(item.get("evidence_issues") or []), "registered_attachment_" + attachment]
        if requirements:
            item["parse_requirement_state"]["reason"] = "registered_attachment_" + attachment
        return
    if attachment == "unavailable":
        item["evidence_issues"] = [*(item.get("evidence_issues") or []), "registered_attachment_unavailable"]
    current = _content_id(item.get("current_document_content"))
    if current and receipts:
        current_receipts = [receipt for receipt in receipts if isinstance(receipt, Mapping) and _content_id(receipt.get("input_sha256")) == current]
        if not current_receipts:
            _hide_body_fields(item, ("document_parses", "evidence_passages", "deep_summary", "screening_summary", "document_evidence_bundle", "pdf_text_excerpt", "last_document_parse_receipt", "teaching_enrichment", "legacy_review_notes", "screening_admission_reason", "screening_admission_suggestion", "admission_assessment"))
            item["basic_analysis_state"] = "stale"
            item["parser_state"] = "verification_required"
            item["evidence_issues"] = [*(item.get("evidence_issues") or []), "registered_attachment_parse_outdated"]
            if requirements:
                item["parse_requirement_state"]["reason"] = "registered_attachment_parse_outdated"
            return
        receipts = current_receipts
    if not receipts:
        if versioned_attachment and pdf_links:
            item["parser_state"] = "verification_required"
            item["evidence_issues"] = [*(item.get("evidence_issues") or []), "preprint_version_unverified"]
        if requirements:
            _hide_body_fields(item, ("evidence_passages", "deep_summary", "screening_summary", "document_evidence_bundle", "pdf_text_excerpt", "last_document_parse_receipt", "teaching_enrichment", "legacy_review_notes", "screening_admission_reason", "screening_admission_suggestion", "admission_assessment"))
            item["basic_analysis_state"] = "stale"
            item["parser_state"] = "capability_required"
        return
    valid = []
    issues = []
    historical_version_issues: list[str] = []
    verified_passages = []
    capability_missing = False
    for receipt in receipts:
        if not isinstance(receipt, Mapping):
            issues.append("invalid_parse_receipt")
            continue
        version_issue = arxiv_attachment_issue(item, receipt.get("arxiv_attachment_identity"))
        if version_issue:
            historical_version_issues.append(version_issue)
            continue
        status = receipt.get("status")
        if status not in ("parsed", "fallback") and (requirements or versioned_attachment or status is not None):
            issues.append("parse_receipt_not_usable")
            continue
        if not receipt.get("normalized_file_sha256") or not receipt.get("passages_file_sha256"):
            issues.append("legacy_parse_verification_required")
            continue
        try:
            document = _evidence_file(root, receipt.get("normalized_output"))
            passages = _evidence_file(root, receipt.get("passages_output"))
            if receipt.get("work_id") != item.get("work_id"):
                raise ValueError("Shared evidence integrity changed")
            capabilities = _verified_normalized_capabilities(document, receipt["normalized_file_sha256"], item["work_id"]) if requirements else set()
            if not requirements and _sha(document) != receipt["normalized_file_sha256"]:
                raise ValueError("Shared evidence integrity changed")
            candidate_passages = _verified_passages(passages, receipt["passages_file_sha256"])
            if requirements and not requirements <= capabilities:
                capability_missing = True
                continue
        except _NormalizedReadBudgetExceeded:
            issues.append("normalized_evidence_read_budget_exceeded")
            continue
        except _PassageReadBudgetExceeded:
            issues.append("parse_evidence_read_budget_exceeded")
            continue
        except (OSError, ValueError):
            issues.append("parse_evidence_integrity_failed")
            continue
        from .literature_analysis_dependencies import dependency_hash

        verified = {**receipt, "verified_passage_hashes": [dependency_hash(row) for row in candidate_passages]}
        verified.pop("verified_capabilities", None)
        if requirements:
            verified["verified_capabilities"] = sorted(capabilities)
        valid.append(verified)
        verified_passages = candidate_passages
    if not valid and not capability_missing:
        issues.extend(dict.fromkeys(historical_version_issues))
    item["document_parses"] = valid
    if valid and not issues:
        item["evidence_passages"] = verified_passages
        if pdf_links and versioned_attachment:
            item["verified_pdf_links"] = pdf_links
        if requirements:
            item["parse_requirement_state"].update(status="satisfied", reason="verified_structure_available")
    if requirements and not valid and not issues:
        _hide_body_fields(item, ("evidence_passages", "deep_summary", "screening_summary", "document_evidence_bundle", "pdf_text_excerpt", "last_document_parse_receipt", "teaching_enrichment", "legacy_review_notes", "screening_admission_reason", "screening_admission_suggestion", "admission_assessment"))
        item["basic_analysis_state"] = "stale"
        item["parser_state"] = "capability_required"
        reason = "requested_parse_capability_unavailable" if capability_missing else "no_verified_parse"
        item["parse_requirement_state"]["reason"] = reason
        item["evidence_issues"] = [*(item.get("evidence_issues") or []), reason]
    if issues:
        # Embedded passages/analyses may derive from the invalid latest parse.
        _hide_body_fields(item, ("evidence_passages", "deep_summary", "screening_summary", "document_evidence_bundle", "pdf_text_excerpt", "last_document_parse_receipt", "teaching_enrichment", "legacy_review_notes", "screening_admission_reason", "screening_admission_suggestion", "admission_assessment"))
        item["basic_analysis_state"] = "stale"
        if "parse_evidence_integrity_failed" in issues:
            item["parser_state"] = "integrity_failed"
        elif "parse_evidence_read_budget_exceeded" in issues or "normalized_evidence_read_budget_exceeded" in issues:
            item["parser_state"] = "read_budget_exceeded"
        else:
            item["parser_state"] = "verification_required"
        item["evidence_issues"] = issues
        if requirements:
            item["parse_requirement_state"]["reason"] = issues[0]
