"""Check the content of a review before it can replace a managed projection."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from .document_identity import ARXIV_VERSION_REVIEW_ISSUES


_TEXT_SECTIONS = ("content", "historical_notes.fields", "recovered_reading.fields")
_BODY_SLOTS = (*_TEXT_SECTIONS, "abstract", "admission_reason", "admission_assessment.reason",
               "recovered_reading.reason", "recovered_reading.reading_statement", "pdf_links")
_LABELS = {
    "methods": ("方法", "Methods"), "research_question": ("研究问题", "Research question"),
    "data_used": ("数据与研究对象", "Data and study population"),
    "scientific_results": ("发现与结果", "Findings"), "limitations": ("局限", "Limitations"),
    "relevance_to_study": ("项目用途", "Project relevance"), "one_sentence": ("核心概括", "Core contribution"),
    "abstract": ("原文摘要", "Abstract"), "pdf_links": ("PDF 入口", "PDF links"),
    "source_types": ("文献来源", "Sources"), "analysis": ("分析状态", "Analysis state"),
    "admission_reason": ("准入理由", "Admission reason"), "reason": ("理由", "Reason"),
    "reading_statement": ("阅读说明", "Reading note"), "citation_role": ("引用角色", "Citation role"),
    "citation_weight": ("引用权重", "Citation weight"), "relevance_score": ("相关性", "Relevance"),
    "journal_score": ("期刊权威性", "Journal authority"), "work": ("文献条目", "Literature entry"),
}
_REASONS = {
    "missing_saved_content": ("已有内容无依据地缺失或改写", "Saved content is missing or changed without evidence"),
    "source_projection_mismatch": ("待发布内容与当前已核验的来源投影不一致", "The candidate differs from the checked source projection"),
    "analysis_without_content": ("声称已有解读，但没有可读内容", "The claimed analysis has no readable content"),
    "source_value_updated": ("采用了当前来源中的更新", "An updated source value is reflected"),
    "work_removed": ("当前权威文献集合不再包含该条目", "The work is no longer in the authoritative collection"),
    "body_permission_changed": ("当前权限不允许展示旧材料", "Current permissions no longer allow the old material"),
    "material_no_longer_current": ("依赖材料失效或不再对应当前版本", "The dependent material is no longer current"),
    "analysis_dependency_changed": ("该字段的分析依赖需重新核验", "This analysis field's dependencies require review"),
    "translation_source_changed": ("原文已变更，旧译文不能沿用", "The source changed, so its old translation cannot be reused"),
    "attachment_verification_incomplete": ("本次无法核验该 PDF 入口", "This read could not verify the PDF link"),
    "summary_selection_updated": ("采用了新主解读；已留存的旧文继续保留在原记录中", "A new primary analysis was selected; the earlier text remains in its source record"),
    "retired_generated_excerpt": ("由已保存的解读取代自动摘句", "A saved interpretation supersedes an automatic extract"),
    "reading_work_unavailable": ("缺少当前可读记录，历史分析不能冒充本轮阅读", "No current readable record; earlier notes cannot count as this reading"),
    "fulltext_material_missing": ("没有通过核验且带可读段落的当前全文", "No verified current full text with readable passages"),
    "abstract_material_missing": ("没有可核验的摘要或全文", "No checkable abstract or full text"),
    "automatic_extract_only": ("目前是自动摘句，尚未提交实际解读", "This is an automatic extract, not submitted analysis"),
    "reading_analysis_not_bound": ("尚无与当前材料绑定的解读", "No analysis bound to current material"),
    "reading_language_missing": ("需要同一内容的中文与英文解读", "Chinese and English interpretations of the same field are needed"),
    "reading_material_not_bound": ("分析没有绑定到所要求的材料层级", "The analysis is not bound to the required material tier"),
    "scientific_decision_no_longer_current": ("旧准入理由不再对应当前有效回执", "The prior admission rationale no longer has a current receipt"),
}


def _part(row: Mapping[str, Any], path: str) -> Any:
    current: Any = row
    for name in path.split("."):
        current = current.get(name) if isinstance(current, Mapping) else None
    return current


def _slots(row: Mapping[str, Any]) -> dict[str, Any]:
    slots: dict[str, Any] = {}

    def localized(path: str, value: Any) -> None:
        if isinstance(value, Mapping):
            for lang in ("en", "zh-CN"):
                text = value.get(lang)
                if isinstance(text, str) and text.strip():
                    slots[f"{path}.{lang}"] = text

    for path in _TEXT_SECTIONS:
        fields = _part(row, path)
        if isinstance(fields, Mapping):
            for name, value in fields.items():
                localized(f"{path}.{name}", value)
    for path in ("abstract", "admission_reason", "admission_assessment.reason", "citation_role",
                 "recovered_reading.reason", "recovered_reading.reading_statement"):
        localized(path, _part(row, path))
    for name in ("pdf_links", "source_types", "citation_metric", "score_provenance"):
        if row.get(name):
            slots[name] = row[name]
    for name, value in (row.get("scores") or {}).items():
        if isinstance(value, Mapping) and value.get("value") is not None:
            slots[f"scores.{name}"] = value
    for name, value in (row.get("journal_metrics") or {}).items():
        if value is not None and value != "":
            slots[f"journal_metrics.{name}"] = value
    return slots


def _rows(model: Mapping[str, Any] | None) -> dict[str, Mapping[str, Any]]:
    rows = model.get("items") if model is not None else []
    if not isinstance(rows, list):
        raise ValueError("Review publication needs a list of works")
    result: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        work_id = row.get("work_id") if isinstance(row, Mapping) else None
        if not isinstance(work_id, str) or not work_id or work_id in result:
            raise ValueError("Review publication needs unique work identities")
        result[work_id] = row
    return result


def _entry(work: str, slot: str, reason: str) -> dict[str, Any]:
    field = next((name for name in reversed(slot.split(".")) if name in _LABELS), None)
    zh, en = _LABELS.get(field or "", (slot, slot))
    why = _REASONS[reason]
    return {"work_id": work, "slot": slot, "reason": reason,
            "zh-CN": f"{work} · {zh}：{why[0]}。", "en": f"{work} · {en}: {why[1]}."}


class ReviewPublicationError(ValueError):
    def __init__(self, report: dict[str, Any]):
        self.report = report
        first = report["issues"][0]
        super().__init__(f"Literature review publication blocked: {first['work_id']} / {first['slot']} ({first['reason']})")


def validate_review_content_continuity(
    previous_model: Mapping[str, Any] | None,
    candidate_model: Mapping[str, Any],
    *,
    allowed_changes: Iterable[Mapping[str, Any]] = (),
    expected_rows: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compare named slots, not snapshot hashes or record counts."""
    from .literature_review_model import review_row_excluded

    previous, candidate = _rows(previous_model), _rows(candidate_model)
    if previous_model is not None and previous_model.get("project_id") != candidate_model.get("project_id"):
        raise ValueError("Cannot replace a review belonging to another project")
    allowed = {(change["work_id"], change["slot"]): change["reason"] for change in allowed_changes}
    issues, changes = [], []
    for work_id, row in candidate.items():
        analysis = _part(row, "states.analysis")
        slots = _slots(row)
        main = any(slot.startswith("content.") for slot in slots)
        history = any(slot.startswith("historical_notes.fields.") for slot in slots)
        if (analysis in {"available", "historical_reading"} and not main
                or analysis == "verification_deferred" and not (main or history)):
            issues.append(_entry(work_id, "analysis", "analysis_without_content"))
    if expected_rows is not None:
        for work_id in sorted(set(expected_rows) | set(candidate)):
            if work_id not in expected_rows or work_id not in candidate:
                issues.append(_entry(work_id, "work", "source_projection_mismatch"))
                continue
            expected, actual = expected_rows[work_id], candidate[work_id]
            expected_slots, actual_slots = _slots(expected), _slots(actual)
            for slot in sorted(set(expected_slots) | set(actual_slots)):
                if expected_slots.get(slot) != actual_slots.get(slot):
                    issues.append(_entry(work_id, slot, "source_projection_mismatch"))
            for field in ("display_id", "title", "doi", "authors", "year", "venue", "states", "evidence", "url",
                          "admission_suggestion", "admission_assessment", "summary_basis"):
                if expected.get(field) != actual.get(field):
                    issues.append(_entry(work_id, field, "source_projection_mismatch"))
    for work_id, row in previous.items():
        current = candidate.get(work_id)
        old_slots = _slots(row)
        if current is None:
            old_slots, new_slots = {"work": True}, {}
        else:
            new_slots = _slots(current)
            if (expected_rows is None and not review_row_excluded(row) and review_row_excluded(current)
                    and any(slot.startswith("content.") for slot in old_slots)):
                issues.append(_entry(work_id, "admission_suggestion", "source_projection_mismatch"))
        for slot, value in old_slots.items():
            if new_slots.get(slot) == value:
                continue
            reason = allowed.get((work_id, slot))
            if reason in _REASONS and reason not in {"missing_saved_content", "source_projection_mismatch", "analysis_without_content"}:
                changes.append(_entry(work_id, slot, reason))
            else:
                issues.append(_entry(work_id, slot, "missing_saved_content"))
    return {"status": "content_regression_blocked" if issues else "passed",
            "mode": "update" if previous_model is not None else "initial",
            "issues": issues, "changes": changes}


def _same_field_other_slot(slot: str, value: Any, current: Mapping[str, Any]) -> bool:
    return any(slot.startswith(section + ".") and any(
        other != section and current.get(other + slot[len(section):]) == value for other in _TEXT_SECTIONS
    ) for section in _TEXT_SECTIONS)


def _retained_analysis_went_stale(
    previous: Mapping[str, Any], assessed: Mapping[str, Any], stored: Mapping[str, Any],
    field: str, lang: str, old: str,
) -> bool:
    from .literature_review_model import _localized

    if previous.get("summary_basis") == "recovered_analysis":
        return False
    # The prior main analysis may now be a non-selected, stale summary.
    for summary in ("screening_summary", "deep_summary"):
        if _part(previous, f"analysis_fields.{summary}.{field}.status") not in {"current", "verification_deferred"}:
            continue
        status = _part(assessed, f"analysis_field_states.{summary}.{field}")
        if not isinstance(status, Mapping) or status.get("status") != "stale" or status.get("reason") not in {
            "input_field_changed", "parse_evidence_changed", "collection_membership_changed",
        }:
            continue
        if _localized(_part(stored, f"{summary}.{field}")).get(lang) == old:
            return True
    return False


def source_review_allowances(
    previous: Mapping[str, Any] | None,
    expected: Mapping[str, Mapping[str, Any]],
    source_items: Iterable[Mapping[str, Any]],
    translations: Mapping[str, Any] | None,
    *,
    stored_items: Iterable[Mapping[str, Any]] = (),
) -> list[dict[str, str]]:
    """Authorize differences only from checked inputs, never candidate flags."""
    from .literature_review_localization import _hash as translation_hash

    sources = {item["work_id"]: item for item in source_items}
    stored_records = {item["work_id"]: item for item in stored_items}
    translated = {(entry["work_id"], entry["slot"], entry["target_language"]): entry
                  for entry in (translations or {}).get("entries", [])}
    changes = []
    for work_id, previous_row in _rows(previous).items():
        current = expected.get(work_id)
        source = sources.get(work_id)
        if current is None and source is None:
            changes.append({"work_id": work_id, "slot": "work", "reason": "work_removed"})
            continue
        if current is None or source is None:
            continue
        old_slots, new_slots = _slots(previous_row), _slots(current)
        issues = set(source.get("evidence_issues") or [])
        protected = source.get("evidence_access") == "metadata_only" or bool(issues & {
            "source_permission_requires_rebinding", "source_permission_requires_analysis_rebinding",
        })
        outdated = source.get("attachment_state") in {"content_changed", "unsafe_locator"} or bool(issues & {
            "registered_attachment_parse_outdated", "parse_evidence_integrity_failed", *ARXIV_VERSION_REVIEW_ISSUES,
        })
        for slot, old in old_slots.items():
            new = new_slots.get(slot)
            if old == new:
                continue
            body = any(slot == path or slot.startswith(path + ".") for path in _BODY_SLOTS)
            reason = None
            if body and protected:
                reason = "body_permission_changed"
            elif body and outdated and not slot.startswith("abstract."):
                reason = "material_no_longer_current"
            elif slot == "pdf_links" and not new and source.get("attachment_state") in {"unavailable", "read_budget_exceeded"}:
                reason = "attachment_verification_incomplete"
            elif new is not None and (slot != "source_types" or set(old) <= set(new) or old == ["unknown"]):
                reason = "source_value_updated"
            elif _same_field_other_slot(slot, old, new_slots):
                reason = "summary_selection_updated"
            elif slot.startswith("admission_assessment.reason.") and not current.get("admission_assessment"):
                reason = "scientific_decision_no_longer_current"
            else:
                name, _, lang = slot.rpartition(".")
                field = name.removeprefix("content.")
                entry = translated.get((work_id, name, lang))
                if (entry and entry.get("text", "").strip() == old
                        and isinstance(old_slots.get(f"{name}.{entry['source_language']}"), str)
                        and translation_hash(old_slots[f"{name}.{entry['source_language']}"]) == entry.get("source_sha256")
                        and old_slots.get(f"{name}.{entry['source_language']}") != new_slots.get(f"{name}.{entry['source_language']}")):
                    reason = "translation_source_changed"
                if not reason and name.startswith("content."):
                    states = current.get("analysis_fields") or {}
                    previously_assessed = previous_row.get("analysis_fields") or {}
                    same_binding = previous_row.get("summary_basis") != "recovered_analysis" and any(
                        _part(group, f"{field}.status") == "stale"
                        and _part(previously_assessed, f"{summary}.{field}.status") in {"current", "verification_deferred"}
                        for summary, group in states.items()
                    )
                    if same_binding or _retained_analysis_went_stale(
                        previous_row, source, stored_records.get(work_id, {}), field, lang, old,
                    ):
                        reason = "analysis_dependency_changed"
                    elif _stored_or_generated_previous(source, old_slots, name, lang):
                        reason = "retired_generated_excerpt"
            if reason:
                changes.append({"work_id": work_id, "slot": slot, "reason": reason})
    return changes


def _stored_or_generated_previous(source: Mapping[str, Any], old_slots: Mapping[str, Any], name: str, lang: str) -> bool:
    from .references import analyze_reference_item

    if not source.get("screening_summary") and not source.get("recovered_reading"):
        return False
    field = name.removeprefix("content.")
    deep = source.get("deep_summary")
    if not isinstance(deep, Mapping):
        return False
    original = old_slots.get(f"{name}.{lang}")
    return bool(original and original == deep.get(field) == analyze_reference_item(dict(source)).get(field))
