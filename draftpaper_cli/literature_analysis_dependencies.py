"""Field-scoped analysis bindings over committed, permission-filtered Core reads."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from copy import deepcopy
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .document_parse_binding import parse_storage_key
from .literature_transactions import literature_write

SCHEMA = "dpl.literature_analysis_binding.v1"
SUMMARY_FIELDS = {"screening_summary", "deep_summary"}
ANALYSIS_FIELDS = {
    "one_sentence", "research_question", "data_used", "methods", "scientific_results",
    "limitations", "relevance_to_study", "read_status", "pdf_excerpt",
}
INPUT_FIELDS = {
    "title", "authors", "year", "doi", "abstract", "publication", "venue", "keywords",
    "current_project_use", "citation_weight", "relevance_score", "journal_score",
    "score_status", "pdf_text_excerpt", "pdf_read_status", "evidence_notes",
}


def dependency_hash(value: Any) -> str:
    material = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def _binding_hash(packet: Mapping[str, Any]) -> str:
    return dependency_hash({key: value for key, value in packet.items() if key != "binding_hash"})


def analysis_target_hash(summary: Mapping[str, Any], name: str) -> str:
    return dependency_hash({"present": name in summary, "value": summary.get(name)})


@lru_cache(maxsize=1)
def _validator():
    path = files("draftpaper_cli").joinpath("resources/schemas/literature_analysis_binding_v1.json")
    return Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))


def _records(snapshot: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    if snapshot.get("schema_version") != "dpl.shared_literature_snapshot.v1" or snapshot.get("status") != "available" or not snapshot.get("project_id"):
        raise ValueError("Analysis requires an available project-scoped Core snapshot")
    items = snapshot.get("items")
    if not isinstance(items, list) or any(not isinstance(item, Mapping) for item in items):
        raise ValueError("Invalid analysis input records")
    records = {str(item.get("work_id") or ""): item for item in items}
    if "" in records or len(records) != len(items):
        raise ValueError("Analysis input identities must be unique")
    return records


def _collection(snapshot: Mapping[str, Any], records: Mapping[str, Any], scope: str) -> list[str]:
    if scope not in {"candidates", "active", "confirmed"}:
        raise ValueError("Unknown analysis collection scope")
    if snapshot.get("scope") == scope:
        return sorted(records)
    if snapshot.get("scope") != "candidates" or scope == "candidates":
        raise ValueError("Collection scope is not available in this snapshot")
    membership = snapshot.get("membership") or {}
    contract = membership.get("admission" if scope == "active" else "confirmation") or {}
    if contract.get("status") != ("valid" if scope == "active" else "confirmed"):
        raise ValueError("Collection is not admitted or confirmed")
    members = membership.get("active_work_ids" if scope == "active" else "confirmed_work_ids")
    if not isinstance(members, list) or any(not isinstance(value, str) or value not in records for value in members) or len(set(members)) != len(members):
        raise ValueError("Invalid collection members")
    return sorted(members)


def _capture(snapshot: Mapping[str, Any], records: Mapping[str, Mapping[str, Any]], ref: Mapping[str, Any]) -> dict[str, Any]:
    kind = ref.get("kind")
    if kind == "collection":
        scope = str(ref.get("scope") or "")
        return {"kind": kind, "scope": scope, "members_hash": dependency_hash(_collection(snapshot, records, scope))}
    work_id = str(ref.get("work_id") or "")
    item = records.get(work_id)
    if item is None:
        raise ValueError("Dependency work is not available")
    if kind == "field":
        field = str(ref.get("field") or "")
        if field not in INPUT_FIELDS:
            raise ValueError("Unsupported analysis input field")
        return {"kind": kind, "work_id": work_id, "field": field, "value_hash": dependency_hash({"present": field in item, "value": item.get(field)})}
    if kind not in {"parse", "passage"}:
        raise ValueError("Unsupported analysis dependency kind")
    key = str(ref.get("parse_key") or "")
    matches = [receipt for receipt in item.get("document_parses") or [] if isinstance(receipt, Mapping) and parse_storage_key(dict(receipt)) == key]
    if len(matches) != 1 or matches[0].get("work_id") != work_id:
        raise ValueError("Dependency parse is not uniquely available")
    receipt = matches[0]
    for name in ("normalized_file_sha256", "passages_file_sha256"):
        if not re.fullmatch(r"sha256:[a-f0-9]{64}", str(receipt.get(name) or "")):
            raise ValueError("Dependency parse has not passed byte verification")
    evidence = {name: receipt.get(name) for name in ("input_sha256", "parser", "parser_version", "normalized_file_sha256", "passages_file_sha256")}
    latest = item.get("last_document_parse_receipt") or {}
    evidence["current_content"] = item.get("current_document_content") or latest.get("input_sha256") or item.get("local_document_id") or item.get("local_file_id") or receipt.get("input_sha256")
    captured = {"kind": kind, "work_id": work_id, "parse_key": key, "evidence_hash": dependency_hash(evidence)}
    if kind == "passage":
        index = ref.get("passage_index")
        hashes = receipt.get("verified_passage_hashes")
        if type(index) is not int or index < 0 or not isinstance(hashes, list) or index >= len(hashes) or not re.fullmatch(r"sha256:[a-f0-9]{64}", str(hashes[index])):
            raise ValueError("Dependency passage has not been verified")
        captured.update(passage_index=index, passage_hash=hashes[index])
    return captured


def prepare_analysis_binding(snapshot: Mapping[str, Any], *, work_id: str, summary_field: str, analysis: Mapping[str, Any], dependencies: Mapping[str, Any]) -> dict[str, Any]:
    """Prepare a read-only proposal; hashes record dependencies, not scientific approval."""
    records = _records(snapshot)
    if work_id not in records or summary_field not in SUMMARY_FIELDS or not analysis or set(analysis) != set(dependencies) or not set(analysis) <= ANALYSIS_FIELDS:
        raise ValueError("Invalid analysis subject, output fields or dependencies")
    if records[work_id].get("evidence_access") in {"metadata_only", "not_requested"}:
        raise ValueError("Restricted work cannot receive a body analysis binding")
    fields = {}
    for name, value in analysis.items():
        refs = dependencies[name]
        if not isinstance(refs, list) or not 1 <= len(refs) <= 64 or any(not isinstance(ref, Mapping) for ref in refs):
            raise ValueError("Every analysis field needs explicit dependencies")
        item = records[work_id]
        summary = item.get(summary_field)
        stored_hashes = item.get("analysis_target_hashes") or {}
        targets = stored_hashes.get(summary_field) or {}
        target_hash = targets.get(name) or analysis_target_hash(summary if isinstance(summary, Mapping) else {}, name)
        fields[name] = {"output_hash": dependency_hash(value), "replaces_hash": target_hash, "dependencies": [_capture(snapshot, records, ref) for ref in refs]}
    packet = {"schema_version": SCHEMA, "project_id": snapshot["project_id"], "work_id": work_id, "summary_field": summary_field, "fields": fields}
    return {**packet, "binding_hash": _binding_hash(packet)}


def _deferred_dependency_matches(snapshot: Mapping[str, Any], ref: Mapping[str, Any], declared: Mapping[str, Mapping[str, Any]]) -> bool:
    if ref.get("work_id") not in declared or ref.get("kind") not in {"field", "parse", "passage"}:
        return False
    expected = dict(ref)
    if expected["kind"] == "passage":
        # The bound passage is unverified. Match only its registered parse
        # version; the result can be deferred, never current.
        expected["kind"] = "parse"
        expected.pop("passage_index")
        expected.pop("passage_hash")
    try:
        return _capture(snapshot, declared, expected) == expected
    except ValueError:
        return False


def assess_analysis_binding(snapshot: Mapping[str, Any], packet: Mapping[str, Any], *, analysis: Mapping[str, Any]) -> dict[str, Any]:
    """Evaluate each field independently, without changing records or authorizing use."""
    return _assess_analysis_binding(snapshot, packet, analysis=analysis, deferred_review_inputs={})


def _assess_analysis_binding(snapshot: Mapping[str, Any], packet: Mapping[str, Any], *, analysis: Mapping[str, Any], deferred_review_inputs: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    try:
        records = _records(snapshot)
        fields = packet.get("fields")
        if not _validator().is_valid(packet) or packet.get("schema_version") != SCHEMA or packet.get("binding_hash") != _binding_hash(packet) or packet.get("project_id") != snapshot["project_id"] or packet.get("work_id") not in records or packet.get("summary_field") not in SUMMARY_FIELDS or not isinstance(fields, Mapping) or not fields or not set(fields) <= ANALYSIS_FIELDS:
            raise ValueError("Invalid analysis binding contract")
        if records[packet["work_id"]].get("evidence_access") in {"metadata_only", "not_requested"}:
            raise ValueError("Analysis target is restricted or was not read")
        result = {}
        for name, field in fields.items():
            if not isinstance(field, Mapping) or not isinstance(field.get("dependencies"), list) or not field["dependencies"]:
                raise ValueError("Invalid analysis field binding")
            reason = "unchanged_dependencies"
            deferred = False
            if name not in analysis or dependency_hash(analysis[name]) != field.get("output_hash"):
                reason = "analysis_output_changed"
            else:
                for ref in field["dependencies"]:
                    if not isinstance(ref, Mapping):
                        raise ValueError("Invalid analysis dependency")
                    try:
                        captured = _capture(snapshot, records, ref)
                    except ValueError:
                        captured = None
                    if captured != ref:
                        if name not in {"read_status", "pdf_excerpt"} and _deferred_dependency_matches(snapshot, ref, deferred_review_inputs):
                            deferred = True
                            continue
                        reason = "input_field_changed" if ref.get("kind") == "field" else "collection_membership_changed" if ref.get("kind") == "collection" else "parse_evidence_changed"
                        break
            if reason == "unchanged_dependencies" and deferred:
                result[name] = {"status": "verification_deferred", "reason": "registered_attachment_read_budget_exceeded"}
            else:
                result[name] = {"status": "current" if reason == "unchanged_dependencies" else "stale", "reason": reason}
        statuses = {value["status"] for value in result.values()}
        return {"status": "stale" if "stale" in statuses else "verification_deferred" if "verification_deferred" in statuses else "current", "fields": result}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {"status": "invalid", "reason": "invalid_analysis_binding", "fields": {}}


def apply_analysis_dependency_policy(snapshot: Mapping[str, Any], *, original_items: list[dict[str, Any]], selected_work_ids: set[str] | None = None, deferred_review_inputs: Mapping[str, Mapping[str, Any]] | None = None) -> None:
    """Update copied projections only; retain canonical analysis and all user notes."""
    originals = {item["work_id"]: item for item in original_items}
    for item in snapshot["items"]:
        if selected_work_ids is not None and item["work_id"] not in selected_work_ids:
            continue
        original = originals[item["work_id"]]
        item.pop("analysis_field_states", None)
        bindings = original.get("analysis_bindings")
        if bindings is None:
            continue
        if not isinstance(bindings, Mapping):
            bindings = {name: None for name in SUMMARY_FIELDS if name in original}
        states = {}
        for summary_field, packets in bindings.items():
            if summary_field not in SUMMARY_FIELDS:
                continue
            raw_summary = original.get(summary_field)
            if not isinstance(raw_summary, Mapping):
                continue
            visible = dict(item.get(summary_field) or {})
            if not isinstance(packets, list):
                packets = [None]
            for packet in packets:
                valid_subject = isinstance(packet, Mapping) and packet.get("work_id") == item["work_id"] and packet.get("summary_field") == summary_field
                assessment = _assess_analysis_binding(snapshot, packet, analysis=raw_summary, deferred_review_inputs=deferred_review_inputs or {}) if valid_subject and isinstance(packet, Mapping) else {"status": "invalid", "fields": {}}
                fields = packet.get("fields") if isinstance(packet, Mapping) else None
                if not isinstance(fields, Mapping) or not fields:
                    fields = raw_summary
                for field in fields:
                    if field not in ANALYSIS_FIELDS:
                        continue
                    status = assessment["fields"].get(field, {"status": "stale", "reason": "invalid_analysis_binding"})
                    if item.get("evidence_access") == "metadata_only":
                        status = {"status": "stale", "reason": "analysis_access_restricted"}
                    states.setdefault(summary_field, {})[field] = status
                    if status["status"] in {"current", "verification_deferred"}:
                        visible[field] = deepcopy(raw_summary[field])
                    else:
                        visible.pop(field, None)
            if visible:
                item[summary_field] = visible
            else:
                item.pop(summary_field, None)
        item["analysis_field_states"] = states
        selected_states = states.get(preferred_summary(item)[0])
        if selected_states:
            if any(state["status"] == "verification_deferred" for state in selected_states.values()):
                item["review_verification_deferred"] = True
            item["basic_analysis_state"] = "current" if all(state["status"] == "current" for state in selected_states.values()) else "stale"


def preferred_summary(item: Mapping[str, Any]) -> tuple[str, Any]:
    """Do not fall back to an older summary after its replacement becomes stale."""
    bindings = item.get("analysis_bindings")
    bound_screening = isinstance(bindings, Mapping) and bool(bindings.get("screening_summary"))
    name = "screening_summary" if bound_screening or item.get("screening_summary") else "deep_summary"
    return name, item.get(name) or {}


def describe_basic_analysis_handoff(
    snapshot: Mapping[str, Any], *, work_id: str, fields: list[str] | tuple[str, ...] | set[str] | frozenset[str],
) -> dict[str, Any]:
    """Route requested missing fields to Core without booking or dispatching work."""
    if (not isinstance(fields, (list, tuple, set, frozenset)) or not fields or len(fields) > len(ANALYSIS_FIELDS)
            or any(not isinstance(name, str) or name not in ANALYSIS_FIELDS for name in fields)):
        raise ValueError("Select supported Core basic-analysis fields")
    record = _records(snapshot).get(work_id)
    if record is None or record.get("evidence_access") in {"metadata_only", "not_requested"}:
        raise ValueError("Core analysis body access denied or identity unavailable")
    name, summary = preferred_summary(record)
    summary = summary if isinstance(summary, Mapping) else {}
    states = (record.get("analysis_field_states") or {}).get(name) or {}
    target = name if summary or states else "screening_summary"
    pending = []
    for field in sorted(set(fields)):
        fallback = "unverified" if field in summary else "pending"
        state = (states.get(field) or {}).get("status") or fallback
        if state == "current":
            continue
        slot = {
            "project_id": snapshot["project_id"], "work_id": work_id,
            "summary_field": target, "field": field,
        }
        pending.append({
            **slot, "work_key": dependency_hash(slot), "field_state": state,
            "next_action": "prepare_in_core" if state == "pending" else "review_in_core",
        })
    return {
        "status": "awaiting_core" if pending else "current",
        "execution_owner": "Draftpaper-loop",
        "pending_fields": pending,
        "dispatch_performed": False,
    }


@literature_write
def bind_literature_analysis(project: str | Path, *, packet: Mapping[str, Any], analysis: Mapping[str, Any], attachment_read_budget: int | None = None) -> dict[str, Any]:
    """Apply an unchanged proposal through Core; do not set scientific confirmation."""
    from .literature_repository import project_registry_items, read_shared_literature_snapshot, replace_literature_records

    fields = packet.get("fields")
    dependencies = {name: field.get("dependencies") for name, field in fields.items() if isinstance(field, Mapping)} if isinstance(fields, Mapping) else {}
    snapshot = read_shared_literature_snapshot(project, evidence_work_ids=_dependency_work_ids(str(packet.get("work_id") or ""), dependencies), attachment_read_budget=attachment_read_budget)
    assessment = assess_analysis_binding(snapshot, packet, analysis=analysis)
    if assessment["status"] != "current" or set(analysis) != set(packet.get("fields") or {}):
        raise ValueError("Stale or invalid literature analysis proposal; review current dependencies")
    rows = project_registry_items(project)
    item = next(row for row in rows if row["work_id"] == packet["work_id"])
    summary_field = packet["summary_field"]
    existing = item.get(summary_field) or {}
    bindings = item.get("analysis_bindings") or {}
    if not isinstance(existing, Mapping) or not isinstance(bindings, Mapping):
        raise ValueError("Invalid existing analysis; repair before applying a proposal")
    previous = bindings.get(summary_field) or []
    if not isinstance(previous, list):
        raise ValueError("Invalid existing analysis binding list")
    if any(not isinstance(old, Mapping) or not _validator().is_valid(old) or old.get("binding_hash") != _binding_hash(old) or old.get("project_id") != packet["project_id"] or old.get("work_id") != packet["work_id"] or old.get("summary_field") != summary_field for old in previous):
        raise ValueError("Invalid existing analysis binding; explicit repair required")
    if packet in previous and all(name in existing and dependency_hash(existing[name]) == packet["fields"][name]["output_hash"] for name in analysis):
        return {"status": "bound", "work_id": packet["work_id"], "summary_field": summary_field, "fields": sorted(analysis), "binding_hash": packet["binding_hash"], "scientific_confirmation": "unchanged", "idempotent": True}
    if any(packet["fields"][name]["replaces_hash"] != analysis_target_hash(existing, name) for name in analysis):
        raise ValueError("Analysis target changed after preparation; review the author edit before applying")
    retained = []
    for old in previous:
        remaining = {name: value for name, value in old["fields"].items() if name not in analysis}
        if remaining:
            retained_packet = {**old, "fields": remaining}
            retained.append({**retained_packet, "binding_hash": _binding_hash(retained_packet)})
    item[summary_field] = {**existing, **deepcopy(dict(analysis))}
    item["analysis_bindings"] = {**bindings, summary_field: [*retained, deepcopy(dict(packet))]}
    refreshed = replace_literature_records(project, rows)
    return {"status": "bound", "work_id": packet["work_id"], "summary_field": summary_field, "fields": sorted(analysis), "binding_hash": packet["binding_hash"], "scientific_confirmation": "unchanged", "refresh": refreshed}


MAX_PROPOSAL_BYTES = 2 * 1024 * 1024


def _dependency_work_ids(work_id: str, dependencies: Mapping[str, Any]) -> set[str]:
    needed = {work_id}
    for refs in dependencies.values():
        for ref in refs if isinstance(refs, list) else []:
            if isinstance(ref, Mapping) and isinstance(ref.get("work_id"), str):
                needed.add(ref["work_id"])
    return needed


def _safe_proposal_path(root: Path, path: Path) -> Path:
    boundary = root / "references/analysis_proposals"
    if not path.resolve().is_relative_to(boundary.resolve()) or not boundary.resolve().is_relative_to(root.resolve()) or any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise ValueError("Unsafe analysis proposal path")
    return path


def _read_object(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        content = handle.read(MAX_PROPOSAL_BYTES + 1)
    if len(content) > MAX_PROPOSAL_BYTES:
        raise ValueError("Analysis request exceeds its read budget")
    value = json.loads(content.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Analysis request must be a JSON object")
    return value


@literature_write
def prepare_literature_analysis(project: str | Path, *, work_id: str | None = None, request_file: str, summary_field: str = "screening_summary", attachment_read_budget: int | None = None) -> dict[str, Any]:
    from .literature_repository import read_shared_literature_snapshot
    from .project_state import load_project
    from .state_kernel import atomic_write_json

    root = load_project(project).path
    path = Path(request_file)
    request = _read_object(path if path.is_absolute() else root / path)
    if request.get("purpose") == "legacy_review_recovery":
        from .literature_analysis_recovery import prepare_analysis_recovery

        return prepare_analysis_recovery(root, sources=request.get("sources"), work_id=work_id, attachment_read_budget=attachment_read_budget)
    if not work_id:
        raise ValueError("A work ID is required for analysis or translation")
    if request.get("purpose") == "display_translation":
        from .literature_review_localization import prepare_translation_proposal

        return prepare_translation_proposal(root, work_id=work_id, request=request, attachment_read_budget=attachment_read_budget)
    analysis, dependencies = request.get("analysis"), request.get("dependencies")
    if not isinstance(analysis, Mapping) or not isinstance(dependencies, Mapping):
        raise ValueError("Analysis and dependencies are required objects")
    snapshot = read_shared_literature_snapshot(root, evidence_work_ids=_dependency_work_ids(work_id, dependencies), attachment_read_budget=attachment_read_budget)
    packet = prepare_analysis_binding(snapshot, work_id=work_id, summary_field=summary_field, analysis=analysis, dependencies=dependencies)
    envelope = {"packet": packet, "analysis": analysis}
    if len(json.dumps(envelope, ensure_ascii=False, indent=2).encode("utf-8")) + 1 > MAX_PROPOSAL_BYTES:
        raise ValueError("Prepared analysis exceeds its publication budget")
    output = _safe_proposal_path(root, root / "references/analysis_proposals" / (packet["binding_hash"].removeprefix("sha256:") + ".json"))
    if output.exists() and _read_object(output) != envelope:
        raise ValueError("Immutable analysis proposal conflict")
    atomic_write_json(output, envelope)
    return {"status": "prepared", "proposal_file": output.relative_to(root).as_posix(), "binding_hash": packet["binding_hash"], "preview": analysis, "scientific_confirmation": "unchanged"}


@literature_write
def apply_literature_analysis(project: str | Path, *, proposal_file: str, binding_hash: str, attachment_read_budget: int | None = None) -> dict[str, Any]:
    from .project_state import load_project

    root = load_project(project).path
    supplied = Path(proposal_file)
    path = _safe_proposal_path(root, supplied if supplied.is_absolute() else root / supplied)
    envelope = _read_object(path)
    if envelope.get("purpose") == "legacy_review_recovery":
        from .literature_analysis_recovery import apply_analysis_recovery

        return apply_analysis_recovery(root, envelope=envelope, binding_hash=binding_hash, attachment_read_budget=attachment_read_budget)
    if envelope.get("purpose") == "display_translation":
        from .literature_review_localization import apply_translation_proposal

        return apply_translation_proposal(root, envelope=envelope, binding_hash=binding_hash, attachment_read_budget=attachment_read_budget)
    packet, analysis = envelope.get("packet"), envelope.get("analysis")
    if not isinstance(packet, Mapping) or not isinstance(analysis, Mapping) or packet.get("binding_hash") != binding_hash:
        raise ValueError("Reviewed analysis binding hash does not match the proposal")
    return bind_literature_analysis(root, packet=packet, analysis=analysis, attachment_read_budget=attachment_read_budget)
