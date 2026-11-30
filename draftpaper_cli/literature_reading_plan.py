"""Verify an explicitly selected reading set without claiming scientific approval."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .document_parse_binding import parse_storage_key
from .literature_analysis_dependencies import dependency_hash, preferred_summary
from .literature_review_model import CONTENT_FIELDS, _localized, review_row_excluded
from .literature_review_publication import _entry


MAX_PLAN_BYTES = 128 * 1024
MAX_BATCH_BYTES = 1024 * 1024
READING_BATCH_PATH = "references/review/reading_batch.json"
READING_BATCH_SCHEMA = "dpl.literature_reading_batch.v1"
READING_FIELDS = tuple(field for field in CONTENT_FIELDS if field != "one_sentence")
_PLACEHOLDERS = ("english interpretation pending", "chinese interpretation pending", "中文解读待补充", "英文解读待补充")
_FIELD_PLACEHOLDER = re.compile(
    r"^(?:(?:research question|data|methods?|findings|(?:scientific )?results|limitations?|(?:project )?relevance)"
    r"(?: (?:details?|analysis|interpretation))?(?: is| are)? (?:pending|to be (?:added|translated))\b"
    r"|(?:研究问题|数据(?:与研究对象)?|(?:研究)?方法|发现|(?:研究)?结果|局限|项目用途|研究用途)"
    r"(?:解读|分析|说明)?(?:待补充|待翻译|待填写|暂缺)(?:[；;:：。，,\s]|$))"
)


@dataclass(frozen=True)
class ReadingPlanRequest:
    works: dict[str, str]
    reason: str | None


def _read_bytes(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Reading plan or version history exceeds {limit // 1024} KiB")
    return data


def _parse_works(works: Any) -> dict[str, str]:
    if not isinstance(works, list) or not works:
        raise ValueError("Reading plan must contain a nonempty works list")
    plan: dict[str, str] = {}
    for entry in works:
        if not isinstance(entry, dict) or set(entry) != {"work_id", "required_material"}:
            raise ValueError("Reading plan entries require work_id and required_material")
        work_id, material = entry["work_id"], entry["required_material"]
        if (not isinstance(work_id, str) or not work_id or work_id.strip() != work_id or work_id in plan
                or material not in ("abstract", "fulltext")):
            raise ValueError("Reading plan requires unique work IDs and abstract or fulltext material")
        plan[work_id] = material
    return plan


def _reason(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > 1000:
        raise ValueError("Reading plan reason must be nonempty text of at most 1000 characters")
    return value.strip()


def load_reading_plan(root: Path, relative: str) -> ReadingPlanRequest:
    supplied = Path(relative)
    target = root / supplied
    if (supplied.is_absolute() or supplied.drive or ".." in supplied.parts
            or not target.resolve().is_relative_to(root.resolve())
            or any(path.is_symlink() for path in (target, *target.parents) if path.is_relative_to(root))
            or not target.is_file()):
        raise ValueError("Reading plan must be an existing project-relative JSON file")
    payload = json.loads(_read_bytes(target, MAX_PLAN_BYTES).decode("utf-8-sig"))
    if not isinstance(payload, dict) or not set(payload) <= {"works", "reason"}:
        raise ValueError("Reading plan requires works and optionally a reason")
    return ReadingPlanRequest(_parse_works(payload.get("works")), _reason(payload.get("reason")))


def _version_hash(project_id: str, entry: Mapping[str, Any]) -> str:
    return dependency_hash({
        "schema_version": READING_BATCH_SCHEMA, "project_id": project_id,
        "version": {key: value for key, value in entry.items() if key != "plan_sha256"},
    })


def _load_versions(root: Path, project_id: str) -> list[dict[str, Any]]:
    from .literature_transactions import committed_literature_artifact_hashes

    target = root / READING_BATCH_PATH
    expected = committed_literature_artifact_hashes(root).get(READING_BATCH_PATH)
    if not expected and not (target.exists() or target.is_symlink()):
        return []
    if (not target.resolve().is_relative_to(root.resolve())
            or any(path.is_symlink() for path in (target, *target.parents) if path.is_relative_to(root))):
        raise ValueError("Unsafe recorded reading batch path")
    if not expected or not target.is_file():
        raise ValueError("Recorded reading batch is missing or uncommitted; recover the committed version")
    raw = _read_bytes(target, MAX_BATCH_BYTES)
    if "sha256:" + hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("Recorded reading batch changed after commit; recover the committed version")
    state = json.loads(raw.decode("utf-8"))
    if (not isinstance(state, dict) or set(state) != {"schema_version", "project_id", "versions"}
            or state["schema_version"] != READING_BATCH_SCHEMA or not project_id or state["project_id"] != project_id
            or not isinstance(state["versions"], list) or not state["versions"]):
        raise ValueError("Invalid recorded reading batch contract")
    parent, prior_works = None, {}
    for revision, entry in enumerate(state["versions"], start=1):
        if (not isinstance(entry, dict) or set(entry) != {"version", "previous_plan_sha256", "works", "reason", "plan_sha256"}
                or type(entry["version"]) is not int or entry["version"] != revision or entry["previous_plan_sha256"] != parent
                or entry["plan_sha256"] != _version_hash(project_id, entry)):
            raise ValueError("Invalid recorded reading batch version binding")
        works = _parse_works(entry["works"])
        if works == prior_works or (revision > 1 and not _reason(entry["reason"])):
            raise ValueError("Invalid recorded reading batch revision")
        _reason(entry["reason"])
        parent, prior_works = entry["plan_sha256"], works
    return state["versions"]


def check_reading_batch(
    root: Path, project_id: str, requested: ReadingPlanRequest | None, *,
    record_incomplete: bool, rows: Mapping[str, Mapping[str, Any]] | None,
    source_items: Iterable[Mapping[str, Any]] | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Check current materials without adopting an unexplained change of scope."""
    versions = _load_versions(root, project_id)
    current = versions[-1] if versions else None
    if requested is None and current is None:
        return None, None
    if rows is None or source_items is None:
        raise ValueError("Planned reading requires the current checked source projection")
    prior_selection = _parse_works(current["works"]) if current else {}
    selection = requested.works if requested is not None else prior_selection
    reading = verify_planned_reading(selection, rows, source_items)
    if reading["issues"] and requested is not None and not record_incomplete:
        return reading, None
    batch = None
    if requested is not None and selection != prior_selection:
        if not project_id:
            raise ValueError("A project identity is required to record a reading batch")
        if current and not requested.reason:
            raise ValueError("Changing a recorded reading plan requires a reason")
        entry = {
            "version": len(versions) + 1,
            "previous_plan_sha256": current["plan_sha256"] if current else None,
            "works": [{"work_id": work_id, "required_material": material} for work_id, material in sorted(selection.items())],
            "reason": requested.reason,
        }
        entry["plan_sha256"] = _version_hash(project_id, entry)
        versions = [*versions, entry]
        batch = {"schema_version": READING_BATCH_SCHEMA, "project_id": project_id, "versions": versions}
        if len(json.dumps(batch, ensure_ascii=False, indent=2).encode("utf-8")) + 1 > MAX_BATCH_BYTES:
            raise ValueError("Recorded reading batch history exceeds 1024 KiB")
    selected = versions[-1]
    parent = _parse_works(versions[-2]["works"]) if len(versions) > 1 else {}
    reading.update(
        plan_sha256=selected["plan_sha256"], plan_version=selected["version"],
        previous_plan_sha256=selected["previous_plan_sha256"], plan_change_reason=selected["reason"],
        plan_changes={
            "added": sorted(selection.keys() - parent.keys()),
            "removed": sorted(parent.keys() - selection.keys()),
            "requirements_changed": [{"work_id": work, "before": parent[work], "after": selection[work]}
                                     for work in sorted(selection.keys() & parent.keys()) if selection[work] != parent[work]],
        },
    )
    return reading, batch


def reading_status_labels(reading: Mapping[str, Any] | None) -> tuple[str, str, str]:
    if not reading or reading.get("status") == "browse_preview":
        return ("browse_preview", "文献草览：本次没有核验指定阅读清单。",
                "Literature preview: no selected reading plan was checked in this build.")
    version, total, checked = reading["plan_version"], reading["planned_count"], reading["checked_count"]
    if reading["status"] == "reading_plan_complete":
        return ("reading_plan_complete", f"阅读清单第 {version} 版：已核验 {checked}/{total} 篇双语解读和材料，不代表作者确认。",
                f"Reading plan v{version}: verified bilingual analysis and material for {checked}/{total} works. Not author approval.")
    return ("reading_coverage_blocked", f"阅读清单第 {version} 版仍待核验：本轮通过 {checked}/{total} 篇，未标记为读完。",
            f"Reading plan v{version} needs review: {checked}/{total} passed this check. Reading is not complete.")


def _verified_fulltext_keys(item: Mapping[str, Any]) -> set[str]:
    if item.get("attachment_state") in {"content_changed", "unsafe_locator", "unavailable", "read_budget_exceeded"}:
        return set()
    if item.get("parser_state") in {"low_quality", "integrity_failed", "verification_required", "read_budget_exceeded"}:
        return set()
    passages = {dependency_hash(row) for row in item.get("evidence_passages") or []
                if isinstance(row, Mapping) and isinstance(row.get("text"), str) and row["text"].strip()
                and (type(row.get("page")) is int and row["page"] > 0 or isinstance(row.get("block_id"), str) and row["block_id"])}
    return {
        parse_storage_key(dict(receipt)) for receipt in item.get("document_parses") or []
        if isinstance(receipt, Mapping) and receipt.get("work_id") == item["work_id"]
        and receipt.get("status") in {"parsed", "fallback"}
        and bool(passages.intersection(receipt.get("verified_passage_hashes") or []))
    }


def _is_placeholder(text: str) -> bool:
    normalized = text.casefold().strip(" .。[]()")
    return (normalized in {"pending", "tbd", "n/a", "待补充", "待翻译", "暂无"}
            or normalized.startswith(_PLACEHOLDERS) or bool(_FIELD_PLACEHOLDER.match(normalized)))


def verify_planned_reading(
    plan: Mapping[str, str],
    rows: Mapping[str, Mapping[str, Any]],
    source_items: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    from .references import analyze_reference_item

    sources = {item["work_id"]: item for item in source_items}
    checked = []
    issues = []
    for work_id, required in plan.items():
        row, item = rows.get(work_id), sources.get(work_id)
        if row is None or item is None or row["states"]["analysis"] in {"blocked", "historical_reading"} or review_row_excluded(row):
            issues.append(_entry(work_id, "analysis", "reading_work_unavailable"))
            continue
        summary_name, summary = preferred_summary(item)
        fulltext = _verified_fulltext_keys(item)
        abstract = any(_localized(item.get("abstract")).values())
        if required == "fulltext" and not fulltext:
            issues.append(_entry(work_id, "analysis", "fulltext_material_missing"))
            continue
        if required == "abstract" and not (abstract or fulltext):
            issues.append(_entry(work_id, "analysis", "abstract_material_missing"))
            continue

        states = (item.get("analysis_field_states") or {}).get(summary_name, {})
        bindings = item.get("analysis_bindings")
        packets = bindings.get(summary_name) if isinstance(bindings, Mapping) else None
        bound = {field: contract for packet in packets if isinstance(packet, Mapping) and isinstance(packet.get("fields"), Mapping)
                 for field, contract in packet["fields"].items() if isinstance(contract, Mapping)} if isinstance(packets, list) else {}
        auto = analyze_reference_item(dict(item)) if summary_name == "deep_summary" else {}
        field_materials = []
        before = len(issues)
        for field in READING_FIELDS:
            slot = f"content.{field}"
            value = row["content"].get(field, {})
            original = summary.get(field) if isinstance(summary, Mapping) else None
            field_binding = bound.get(field, {})
            if auto and original == auto.get(field):
                issues.append(_entry(work_id, slot, "automatic_extract_only"))
                continue
            if (states.get(field, {}).get("status") != "current" or original is None
                    or field_binding.get("output_hash") != dependency_hash(original)):
                issues.append(_entry(work_id, slot, "reading_analysis_not_bound"))
                continue
            en, zh = value.get("en", ""), value.get("zh-CN", "")
            if (not re.search(r"[A-Za-z]", en) or not re.search(r"[\u3400-\u9fff]", zh)
                    or en.strip() == zh.strip() or _is_placeholder(en) or _is_placeholder(zh)):
                issues.append(_entry(work_id, slot, "reading_language_missing"))
                continue
            refs = [ref for ref in field_binding.get("dependencies", []) if ref.get("work_id") == work_id]
            if any(ref.get("kind") in {"parse", "passage"} and ref.get("parse_key") in fulltext for ref in refs):
                field_materials.append("fulltext")
            elif required == "abstract" and abstract and any(ref.get("kind") == "field" and ref.get("field") == "abstract" for ref in refs):
                field_materials.append("abstract")
            else:
                issues.append(_entry(work_id, slot, "reading_material_not_bound"))
        if before == len(issues):
            checked.append({"work_id": work_id, "required_material": required,
                            "checked_material": "fulltext" if all(value == "fulltext" for value in field_materials) else "abstract"})
    return {"status": "reading_coverage_blocked" if issues else "reading_plan_complete",
            "planned_count": len(plan), "checked_count": len(checked), "works": checked, "issues": issues}
