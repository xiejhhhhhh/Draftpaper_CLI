"""Reviewed recovery of old reading notes, without promotion to evidence."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from functools import lru_cache
from importlib.resources import files
from pathlib import Path, PureWindowsPath
from typing import Any

from jsonschema import Draft202012Validator

from .literature_analysis_dependencies import MAX_PROPOSAL_BYTES, _read_object, _safe_proposal_path, dependency_hash, preferred_summary
from .literature_identity import _clean_identifier
from .literature_review_model import CONTENT_FIELDS, _localized
from .state_kernel import atomic_write_json


PURPOSE = "legacy_review_recovery"
SCHEMA = "dpl.literature_review_recovery.v1"
STORE = "references/review/recovered_reading.json"
MAX_SOURCE_BYTES = 8 * 1024 * 1024


@lru_cache(maxsize=1)
def _validator():
    path = files("draftpaper_cli").joinpath("resources/schemas/literature_review_recovery_v1.json")
    return Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))


def _safe_source(root: Path, relative: str) -> Path:
    detail = Path(relative)
    windows = PureWindowsPath(relative)
    if (detail.is_absolute() or windows.drive or windows.root or ".." in detail.parts or ".." in windows.parts
            or any(char in relative for char in ("\\", ":", "\x00")) or detail.as_posix() != relative):
        raise ValueError("Unsafe recovery source path; specify a project-relative file")
    path = root / detail
    if (not path.resolve().is_relative_to(root.resolve())
            or any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root))):
        raise ValueError("Unsafe recovery source path")
    return path


def _source_paths(sources: Any) -> list[str]:
    if (not isinstance(sources, list) or not 1 <= len(sources) <= 8
            or any(not isinstance(path, str) or not path or path != path.strip() for path in sources)
            or len({path.casefold() for path in sources}) != len(sources)):
        raise ValueError("Supply one to eight distinct, explicit recovery source paths")
    return sources


def _title(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _match(card: Mapping[str, Any], records: list[dict[str, Any]]) -> tuple[dict[str, Any] | None, str]:
    key, identity, doi = card.get("key"), card.get("work_id"), card.get("doi")
    if any(value is not None and not isinstance(value, str) for value in (key, identity, doi, card.get("title"))):
        return None, "invalid_identity"
    key = str(key or "").casefold().strip()
    doi = _clean_identifier(doi)
    if not (identity or key or doi) or not _title(card.get("title")):
        return None, "invalid_identity"
    if identity:
        candidates = [item for item in records if item["work_id"] == identity]
    elif key:
        candidates = [item for item in records if str(item.get("bibtex_key") or "").casefold() == key]
    else:
        candidates = [item for item in records if _clean_identifier(item.get("doi")) == doi]
    if len(candidates) != 1:
        return None, "ambiguous_identity" if candidates else "not_found"
    item = candidates[0]
    if (_title(item.get("title")) != _title(card["title"])
            or key and str(item.get("bibtex_key") or "").casefold() != key
            or doi and _clean_identifier(item.get("doi")) != doi
            or any(card.get(field) not in (None, "") and str(card[field]) != str(item.get(field) or "")
                   for field in ("year", "version"))):
        return None, "identity_conflict"
    return item, ""


def _fields(summary: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    values = {field: _localized(summary[field]) for field in CONTENT_FIELDS if field in summary}
    return {field: value for field, value in values.items() if any(value.values())}


def _identity_hash(item: Mapping[str, Any]) -> str:
    latest = item.get("last_document_parse_receipt")
    return dependency_hash({
        **{key: item.get(key) for key in ("work_id", "bibtex_key", "authors", "year", "version")},
        "title": _title(item.get("title")), "doi": _clean_identifier(item.get("doi")),
        "registered_content": item.get("local_document_id") or (
            latest.get("input_sha256") if isinstance(latest, Mapping) else None
        ) or item.get("local_file_id"),
    })


def _analysis_hash(item: Mapping[str, Any]) -> str:
    return dependency_hash({name: item.get(name) for name in ("screening_summary", "deep_summary", "analysis_bindings")})


def _primary_eligible(item: dict[str, Any]) -> bool:
    if item.get("screening_summary") or item.get("analysis_bindings"):
        return False
    summary = item.get("deep_summary")
    if not summary:
        return True
    if not isinstance(summary, Mapping):
        return False
    from .references import analyze_reference_item

    # Only replace the display of reproducible extractor text. An unknown
    # unbound summary can still be an author edit and keeps precedence.
    generated = analyze_reference_item(item)
    return any(summary.get(field) for field in CONTENT_FIELDS) and all(
        not summary.get(field) or summary[field] == generated.get(field) for field in CONTENT_FIELDS
    )


def _readable(original: Mapping[str, Any], item: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]]) -> bool:
    from .document_identity import ARXIV_VERSION_REVIEW_ISSUES
    from .literature_read_policy import body_read_restrictions

    if body_read_restrictions(original, sources) or item.get("evidence_access") in {"metadata_only", "not_requested"}:
        return False
    if item.get("attachment_state") in {"content_changed", "unsafe_locator"}:
        return False
    if item.get("attachment_state") == "read_budget_exceeded" and not item.get("review_verification_deferred"):
        return False
    return not set(item.get("evidence_issues") or ()).intersection({
        "registered_attachment_parse_outdated", "parse_evidence_integrity_failed", "parse_receipt_not_usable",
        "invalid_parse_receipt", *ARXIV_VERSION_REVIEW_ISSUES,
    })


def read_recovered_reading(root: Path, project_id: str) -> dict[str, dict[str, Any]]:
    path = root / STORE
    if not path.exists() and not path.is_symlink():
        return {}
    value = _read_object(_safe_source(root, STORE))
    if value.get("project_id") != project_id or not _validator().is_valid(value):
        raise ValueError("Invalid recovered reading store or project identity")
    return value["notes"]


def attach_recovered_reading(
    projected: list[dict[str, Any]], originals: Mapping[str, dict[str, Any]],
    sources: Mapping[str, Mapping[str, Any]], notes: Mapping[str, dict[str, Any]],
) -> None:
    for item in projected:
        item.pop("recovered_reading", None)
        work = item["work_id"]
        note = notes.get(work)
        original = originals[work]
        if not note or note["identity_hash"] != _identity_hash(original) or not _readable(original, item, sources):
            continue
        placement = note["placement"] if note["analysis_hash"] == _analysis_hash(original) else "historical"
        item["recovered_reading"] = {key: note[key] for key in ("source", "fields", "reading_statement", "reason")}
        item["recovered_reading"]["placement"] = placement


def _inspect_sources(
    root: Path, paths: list[str], records: list[dict[str, Any]], projected: list[dict[str, Any]],
    sources: Mapping[str, Mapping[str, Any]], work_id: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    from .literature_legacy_review import import_compact_review_bytes, read_structured_screening_markdown

    visible = {item["work_id"]: item for item in projected}
    descriptors = []
    entries: dict[str, dict[str, Any]] = {}
    unresolved = []
    seen = set()
    remaining = MAX_SOURCE_BYTES
    for relative in paths:
        path = _safe_source(root, relative)
        with path.open("rb") as handle:
            raw = handle.read(remaining + 1)
        remaining -= len(raw)
        if remaining < 0:
            raise ValueError("Recovery sources exceed the total 8 MiB read budget")
        descriptor = {"path": relative, "sha256": "sha256:" + hashlib.sha256(raw).hexdigest()}
        descriptors.append(descriptor)
        suffix = path.suffix.lower()
        if suffix in {".html", ".htm", ".bak"}:
            imported = import_compact_review_bytes(raw, records, matched_only=True)
            if imported is None:
                raise ValueError("Recovery source is not a supported legacy review table")
            cards = [
                {"work_id": item["work_id"], "title": item["title"],
                 "summary": {**item["legacy_review_notes"]["fields"], "read_status": item["legacy_review_notes"].get("reading_statement")}}
                for item in imported
            ]
        elif suffix == ".json":
            cards = json.loads(raw.decode("utf-8-sig"))
            if not isinstance(cards, list) or not cards or any(not isinstance(card, Mapping) for card in cards):
                raise ValueError("A recovery JSON source must be a nonempty array of structured screening records")
        elif suffix in {".md", ".markdown"}:
            cards = read_structured_screening_markdown(raw)
        else:
            raise ValueError("Unsupported recovery source; use structured JSON, structured screening Markdown or a legacy review table")
        for index, card in enumerate(cards):
            source = {**descriptor, "record": index + 1}
            if suffix in {".md", ".markdown"}:
                source["line"] = card["source_line"]
            item, reason = _match(card, records)
            if item is None:
                unresolved.append({"source": source, "reason": reason})
                continue
            subject = item["work_id"]
            if work_id is not None and work_id != subject:
                continue
            if subject in seen:
                entries.pop(subject, None)
                unresolved.append({"source": source, "work_id": subject, "reason": "ambiguous_source"})
                continue
            seen.add(subject)
            summary = card.get("summary")
            fields = _fields(summary) if isinstance(summary, Mapping) else {}
            selected = visible.get(subject)
            if not fields or selected is None or not _readable(item, selected, sources):
                unresolved.append({"source": source, "work_id": subject, "reason": "empty_analysis" if not fields else "restricted_or_unverified"})
                continue
            _, previous = preferred_summary(selected)
            previous = _fields(previous) if isinstance(previous, Mapping) else _fields({"one_sentence": previous})
            placement = "primary" if _primary_eligible(item) else "historical"
            note = {"source": source, "placement": placement, "identity_hash": _identity_hash(item),
                    "analysis_hash": _analysis_hash(item), "fields": fields,
                    "reading_statement": _localized(summary.get("read_status") if isinstance(summary, Mapping) else None),
                    "reason": _localized(card.get("admission_reason"))}
            entries[subject] = {"work_id": subject, "note": note,
                                "changes": {field: {"previous": previous.get(field), "proposed": value}
                                            for field, value in fields.items()}}
    return descriptors, list(entries.values()), unresolved


def _inputs(root: Path, attachment_read_budget: int | None) -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    from .literature_repository import project_registry_items, read_literature_review_snapshot
    from .literature_sources import _read_registry

    snapshot = read_literature_review_snapshot(root, attachment_read_budget=attachment_read_budget)
    if snapshot["status"] != "available" or not snapshot["project_id"]:
        raise ValueError("Recovery requires a committed project literature view")
    originals = {item["work_id"]: item for item in project_registry_items(root)}
    sources = {source["source_id"]: source for source in _read_registry(root)["sources"]}
    return snapshot, originals, sources


def prepare_analysis_recovery(root: Path, *, sources: Any, work_id: str | None = None, attachment_read_budget: int | None = None) -> dict[str, Any]:
    paths = _source_paths(sources)
    snapshot, originals, registered = _inputs(root, attachment_read_budget)
    if work_id is not None and work_id not in originals:
        raise ValueError("Unknown recovery work ID")
    descriptors, entries, unresolved = _inspect_sources(root, paths, list(originals.values()), snapshot["items"], registered, work_id)
    if not entries:
        return {"status": "no_recoverable_analysis", "purpose": PURPOSE, "preview": [], "unresolved": unresolved}
    previous = read_recovered_reading(root, snapshot["project_id"])
    envelope = {"purpose": PURPOSE, "schema_version": SCHEMA, "project_id": snapshot["project_id"], "work_id": work_id,
                "sources": descriptors, "entries": entries, "unresolved": unresolved,
                "replaces": {entry["work_id"]: dependency_hash(previous.get(entry["work_id"])) for entry in entries}}
    binding = dependency_hash(envelope)
    envelope["binding_hash"] = binding
    _check_size(envelope)
    path = _safe_proposal_path(root, root / "references/analysis_proposals" / (binding[7:] + ".json"))
    if path.exists() and _read_object(path) != envelope:
        raise ValueError("Immutable reading recovery proposal conflict")
    atomic_write_json(path, envelope)
    return {"status": "prepared", "purpose": PURPOSE, "proposal_file": path.relative_to(root).as_posix(), "binding_hash": binding,
            "preview": [{"work_id": entry["work_id"], "changes": entry["changes"], **entry["note"]} for entry in entries],
            "unresolved": unresolved, "scientific_confirmation": "unchanged"}


def _check_size(value: Mapping[str, Any]) -> None:
    if len(json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8")) + 1 > MAX_PROPOSAL_BYTES:
        raise ValueError("Reading recovery exceeds the 2 MiB publication budget")


def apply_analysis_recovery(root: Path, *, envelope: Mapping[str, Any], binding_hash: str, attachment_read_budget: int | None = None) -> dict[str, Any]:
    if (envelope.get("schema_version") != SCHEMA or envelope.get("binding_hash") != binding_hash
            or dependency_hash({key: value for key, value in envelope.items() if key != "binding_hash"}) != binding_hash):
        raise ValueError("Reviewed recovery proposal hash does not match")
    sources = envelope.get("sources")
    work_id = envelope.get("work_id")
    if (not isinstance(sources, list) or any(not isinstance(source, Mapping) for source in sources)
            or work_id is not None and not isinstance(work_id, str)):
        raise ValueError("Invalid reading recovery proposal")
    paths = _source_paths([source.get("path") for source in sources])
    snapshot, originals, registered = _inputs(root, attachment_read_budget)
    if snapshot["project_id"] != envelope.get("project_id"):
        raise ValueError("Recovery proposal project identity changed")
    descriptors, entries, unresolved = _inspect_sources(root, paths, list(originals.values()), snapshot["items"], registered, work_id)
    if descriptors != sources:
        raise ValueError("Recovery source changed after preview")
    if not entries or entries != envelope.get("entries") or unresolved != envelope.get("unresolved"):
        raise ValueError("Recovery target changed or is restricted; prepare a fresh preview")
    previous = read_recovered_reading(root, snapshot["project_id"])
    replaces = envelope.get("replaces")
    notes = {entry["work_id"]: entry["note"] for entry in entries}
    if not isinstance(replaces, Mapping) or set(replaces) != set(notes):
        raise ValueError("Invalid recovery target binding")
    if any(previous.get(work) != note and dependency_hash(previous.get(work)) != replaces[work] for work, note in notes.items()):
        raise ValueError("Recovery target changed after preview; keep the newer accepted notes")
    result = {"status": "recovered", "purpose": PURPOSE, "recovered_count": len(notes), "scientific_confirmation": "unchanged"}
    if all(previous.get(work) == note for work, note in notes.items()):
        return {**result, "idempotent": True, "outputs": []}

    from .literature_review_html import render_literature_review
    from .literature_review_localization import apply_display_translations, read_display_translations
    from .literature_review_model import build_review_model_from_snapshot
    from .references import _render_literature_html_summaries

    merged = {**previous, **notes}
    store = {"schema_version": SCHEMA, "project_id": snapshot["project_id"], "notes": merged}
    _check_size(store)
    if not _validator().is_valid(store):
        raise ValueError("Invalid recovered reading record")
    attach_recovered_reading(snapshot["items"], originals, registered, merged)
    model = build_review_model_from_snapshot(snapshot)
    translations = read_display_translations(root)
    if translations:
        model = apply_display_translations(model, translations)
    atomic_write_json(_safe_source(root, STORE), store)
    publication: dict[str, Any] = {}
    outputs = render_literature_review(root / "references", model, source_items=snapshot["items"], translations=translations,
                                       publication_report=publication)
    outputs += _render_literature_html_summaries(
        root / "references", snapshot["items"], display_only=True, reading=publication["reading"], review_model=model,
    )
    return {**result, "outputs": [STORE, *outputs]}


def resolve_review_content(item: Mapping[str, Any]) -> tuple[str, Mapping[str, Any], Mapping[str, Any]]:
    """Select the same main analysis in both Core views, never in evidence."""
    name, summary = preferred_summary(item)
    recovered = item.get("recovered_reading")
    recovered = recovered if isinstance(recovered, Mapping) else {}
    if recovered.get("placement") == "primary" and isinstance(recovered.get("fields"), Mapping):
        summary = recovered["fields"]
    return name, summary if isinstance(summary, Mapping) else {"one_sentence": summary}, recovered
