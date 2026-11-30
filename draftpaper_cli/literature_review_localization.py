"""Source-bound display translations, supplied explicitly by the current Agent.

No translator, network call or scientific-state writer is invoked here.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

SCHEMA = "dpl.literature_display_translations.v1"
STORE = "references/review/translations.json"
MAX_BYTES = 2 * 1024 * 1024


def _hash(value: str) -> str:
    return "sha256:" + hashlib.sha256(value.encode("utf-8")).hexdigest()


def _target_key(entry: Mapping[str, Any]) -> str:
    return json.dumps([entry["work_id"], entry["slot"], entry["target_language"]], ensure_ascii=False)


def _slots(row: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    values = {"content." + name: value for name, value in row.get("content", {}).items()}
    values["citation_role"] = row.get("citation_role", {})
    values["admission_reason"] = row.get("admission_reason", {})
    values["admission_assessment.reason"] = row.get("admission_assessment", {}).get("reason", {})
    return {key: value for key, value in values.items() if isinstance(value, dict)}


def prepare_display_translations(model: Mapping[str, Any]) -> dict[str, Any]:
    entries = []
    for row in model["items"]:
        if row["states"]["analysis"] == "blocked":
            continue
        for slot, value in _slots(row).items():
            for source, target in (("en", "zh-CN"), ("zh-CN", "en")):
                text = value.get(source, "")
                if text and not value.get(target):
                    entries.append({"work_id": row["work_id"], "slot": slot,
                        "source_language": source, "target_language": target,
                        "source_sha256": _hash(text), "source_text": text, "text": ""})
    return {"schema_version": SCHEMA, "project_id": model["project_id"], "entries": entries}


def apply_display_translations(model: Mapping[str, Any], packet: Mapping[str, Any]) -> dict[str, Any]:
    from .literature_review_model import model_fingerprint

    if packet.get("schema_version") != SCHEMA or packet.get("project_id") != model.get("project_id") or not isinstance(packet.get("entries"), list):
        raise ValueError("Invalid display translation contract or project identity")
    result = deepcopy(dict(model))
    rows = {row["work_id"]: row for row in result["items"]}
    seen = set()
    applied = stale = 0
    for entry in packet["entries"]:
        if not isinstance(entry, Mapping):
            raise ValueError("Invalid translation entry")
        key = (entry.get("work_id"), entry.get("slot"), entry.get("target_language"))
        if any(not isinstance(part, str) for part in key) or key in seen:
            raise ValueError("Duplicate or invalid translation target")
        seen.add(key)
        source, target, text = entry.get("source_language"), entry.get("target_language"), entry.get("text")
        if (not isinstance(source, str) or not isinstance(target, str)
                or (source, target) not in {("en", "zh-CN"), ("zh-CN", "en")}
                or not isinstance(text, str) or not text.strip()):
            raise ValueError("Translation text and language pair are required")
        if target == "zh-CN" and not re.search(r"[\u3400-\u9fff]", text) or target == "en" and re.search(r"[\u3400-\u9fff]", text):
            raise ValueError("Translation language does not match target")
        row = rows.get(entry["work_id"])
        value = _slots(row).get(entry["slot"]) if row and row["states"]["analysis"] != "blocked" else None
        if (not value or not value.get(source) or _hash(value[source]) != entry.get("source_sha256")
                or "source_text" in entry and entry["source_text"] != value[source]):
            stale += 1
            continue
        if text.strip() == value[source].strip():
            raise ValueError("Translation must not be a copy of its source")
        if value.get(target):
            # A canonical locale always wins; an overlay never overwrites it.
            continue
        value[target] = text.strip()
        applied += 1
    result["localization"] = {"schema_version": SCHEMA, "applied_count": applied, "stale_count": stale,
        "provenance": "agent_supplied_display_translation", "scientific_confirmation": "unchanged"}
    result["generation"] = model_fingerprint(result)
    return result


def read_display_translations(root: Path) -> dict[str, Any] | None:
    path = root / STORE
    if not path.exists():
        return None
    if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise ValueError("Unsafe display translation path")
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Display translations exceed read budget")
    value = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Invalid display translations")
    return value


def localize_review_model(root: Path, model: dict[str, Any]) -> dict[str, Any]:
    packet = read_display_translations(root)
    return apply_display_translations(model, packet) if packet else model


def prepare_translation_proposal(root: Path, *, work_id: str, request: Mapping[str, Any], attachment_read_budget: int | None = None) -> dict[str, Any]:
    from .literature_analysis_dependencies import dependency_hash, _safe_proposal_path
    from .literature_repository import read_literature_review_snapshot
    from .literature_review_model import build_review_model_from_snapshot
    from .state_kernel import atomic_write_json

    model = build_review_model_from_snapshot(read_literature_review_snapshot(root,
        work_ids={work_id}, attachment_read_budget=attachment_read_budget))
    entries = request.get("entries")
    if not isinstance(entries, list) or not entries or any(not isinstance(entry, Mapping) or entry.get("work_id") != work_id for entry in entries):
        raise ValueError("Display translation entries must match the selected work")
    packet = {"schema_version": SCHEMA, "project_id": model["project_id"], "entries": entries}
    result = apply_display_translations(model, packet)
    if result["localization"]["stale_count"] or result["localization"]["applied_count"] != len(entries):
        raise ValueError("Translation source changed, is restricted or already has the target locale")
    previous = read_display_translations(root)
    if previous:
        apply_display_translations(model, previous)
    targets = {_target_key(entry): entry for entry in (previous or {}).get("entries", [])}
    envelope = {"purpose": "display_translation", "packet": packet,
        "target_hashes": {_target_key(entry): dependency_hash(targets.get(_target_key(entry))) for entry in entries}}
    envelope["binding_hash"] = dependency_hash(envelope)
    if len(json.dumps(envelope, ensure_ascii=False, indent=2).encode("utf-8")) + 1 > MAX_BYTES:
        raise ValueError("Display translation proposal exceeds budget")
    path = _safe_proposal_path(root, root / "references/analysis_proposals" / (envelope["binding_hash"][7:] + ".json"))
    if path.exists() and json.loads(path.read_text(encoding="utf-8")) != envelope:
        raise ValueError("Immutable translation proposal conflict")
    atomic_write_json(path, envelope)
    return {"status": "prepared", "purpose": "display_translation", "proposal_file": path.relative_to(root).as_posix(),
        "binding_hash": envelope["binding_hash"], "preview": entries, "scientific_confirmation": "unchanged"}


def apply_translation_proposal(root: Path, *, envelope: Mapping[str, Any], binding_hash: str, attachment_read_budget: int | None = None) -> dict[str, Any]:
    from .literature_analysis_dependencies import dependency_hash
    from .literature_repository import read_literature_review_snapshot
    from .literature_review_model import build_review_model_from_snapshot
    from .literature_review_html import render_literature_review
    from .state_kernel import atomic_write_json

    if envelope.get("binding_hash") != binding_hash or binding_hash != dependency_hash({key: value for key, value in envelope.items() if key != "binding_hash"}):
        raise ValueError("Reviewed translation binding hash does not match proposal")
    packet = envelope.get("packet")
    if not isinstance(packet, Mapping):
        raise ValueError("Invalid display translation proposal")
    snapshot = read_literature_review_snapshot(root, attachment_read_budget=attachment_read_budget)
    model = build_review_model_from_snapshot(snapshot)
    applied = apply_display_translations(model, packet)
    if applied["localization"]["stale_count"] or applied["localization"]["applied_count"] != len(packet["entries"]):
        raise ValueError("Translation source changed or no longer permits this display translation")
    previous = read_display_translations(root)
    if previous:
        apply_display_translations(model, previous)  # Validate stored contract before preserving it.
    merged = {_target_key(row): row for row in (previous or {}).get("entries", [])}
    expected = envelope.get("target_hashes")
    if not isinstance(expected, Mapping) or set(expected) != {_target_key(row) for row in packet["entries"]}:
        raise ValueError("Translation target binding missing; prepare a fresh proposal")
    for row in packet["entries"]:
        key = _target_key(row)
        if expected[key] != dependency_hash(merged.get(key)) and merged.get(key) != dict(row):
            raise ValueError("Translation target changed after preparation; preserve the newer correction")
        merged[key] = dict(row)
    stored = {"schema_version": SCHEMA, "project_id": model["project_id"], "entries": list(merged.values())}
    if len(json.dumps(stored, ensure_ascii=False, indent=2).encode("utf-8")) + 1 > MAX_BYTES:
        raise ValueError("Display translation store exceeds budget")
    model = apply_display_translations(model, stored)
    # The enclosing literature transaction restores the store and both views on failure.
    atomic_write_json(root / STORE, stored)
    publication: dict[str, Any] = {}
    outputs = render_literature_review(root / "references", model, source_items=snapshot["items"], translations=stored,
                                       publication_report=publication)
    from .references import _render_literature_html_summaries, _write_literature_output_manifest

    outputs += _render_literature_html_summaries(
        root / "references", snapshot["items"], display_only=True, reading=publication["reading"], review_model=model,
    )

    _write_literature_output_manifest(root / "references", model["input_binding"]["snapshot_hash"])
    return {"status": "bound", "purpose": "display_translation", "scientific_confirmation": "unchanged",
        "translated_fields": len(packet["entries"]), "outputs": [STORE, *outputs]}
