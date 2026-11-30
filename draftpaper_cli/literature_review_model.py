"""Read-only models for the independent Core literature workbench."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Mapping
from typing import Any
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from .literature_metrics import citation_count_origin
from .literature_research_queries import METHOD


REVIEW_SCHEMA = "dpl.literature_review_model.v1"
CONTENT_FIELDS = ("one_sentence", "research_question", "data_used", "methods", "scientific_results", "limitations", "relevance_to_study")
_PLACEHOLDERS = (
    "the paper appears to address a topic related to",
    "the available metadata does not state",
    "the method family is not explicit",
    "no explicit limitation statement was identified",
    "relevance should be judged from",
)


def public_literature_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or any(ord(char) < 32 for char in value):
        return ""
    query = unquote(unquote(parsed.query + "&" + parsed.fragment))
    if re.search(r"(?:token|signature|credential|api[_-]?key|password|secret|x-amz-)", query, re.I):
        return ""
    if any(key.casefold() in {"sig", "sas", "key", "authorization"} for key, _ in parse_qsl(query, keep_blank_values=True)):
        return ""
    return value


def _public_provenance(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): "[redacted]" if re.search(r"token|secret|password|authorization|cookie|api[_-]?key|credential|signature", str(key), re.I) else _public_provenance(part) for key, part in value.items()}
    if isinstance(value, list):
        return [_public_provenance(part) for part in value]
    if isinstance(value, str) and value.startswith(("http://", "https://")):
        return public_literature_url(value)
    return value


def model_fingerprint(model: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in model.items() if key != "generation"}
    body = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(body.encode("utf-8")).hexdigest()


def _localized(value: Any) -> dict[str, str]:
    if isinstance(value, Mapping):
        zh = str(value.get("zh-CN") or value.get("zh") or "").strip()
        en = str(value.get("en") or "").strip()
        return {"zh-CN": zh, "en": en}
    if isinstance(value, list):
        parts = [_localized(part) for part in value]
        return {lang: "\n".join(part[lang] for part in parts if part[lang]) for lang in ("zh-CN", "en")}
    text = str(value or "").strip()
    if text.casefold().startswith(_PLACEHOLDERS):
        text = ""
    # Untagged legacy prose is source text, not a translation. Explicit locale
    # mappings take precedence; never duplicate missing translations.
    return {"zh-CN": text if re.search(r"[\u3400-\u9fff]", text) else "",
            "en": "" if re.search(r"[\u3400-\u9fff]", text) else text}


def _journal_metrics(item: Mapping[str, Any]) -> dict[str, Any]:
    metrics = item.get("journal_metrics")
    if not isinstance(metrics, Mapping):
        return {}
    factor = _number(metrics.get("impact_factor"))
    year = metrics.get("year")
    quartile = metrics.get("jcr_quartile")
    return {
        "jcr_quartile": quartile if isinstance(quartile, str) and quartile in {"Q1", "Q2", "Q3", "Q4"} else None,
        "impact_factor": factor if factor is not None and factor >= 0 else None,
        "year": year if type(year) is int and 1900 <= year <= 2200 else None,
        "provider": str(metrics.get("provider") or ""),
        "source_sha256": str(metrics.get("source_sha256") or ""),
        "status": str(metrics.get("status") or "recorded"),
        "applicability": str(metrics.get("applicability") or "not_established"),
    }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def review_row_excluded(row: Mapping[str, Any]) -> bool:
    decision = row["states"].get("admission")
    if decision in {"accepted", "excluded", "deferred"}:
        return decision == "excluded"
    return str(row.get("admission_suggestion") or "").strip().casefold() == "exclude"


def _sources(item: Mapping[str, Any]) -> list[str]:
    raw = [item.get("source_type")]
    raw.extend(record.get("source_type") for record in item.get("source_records") or [] if isinstance(record, Mapping))
    aliases = {"local_folder": "local_import", "zotero_collection": "zotero", "existing_zotero": "zotero", "supplemental_external": "online_search"}
    return sorted({aliases.get(part.strip(), part.strip()) for value in raw for part in str(value or "").split("|") if part.strip()}) or ["unknown"]


def _analysis_restricted(item: Mapping[str, Any]) -> bool:
    return (item.get("current_project_use") == "retain_only" or item.get("evidence_access") == "metadata_only"
            or item.get("candidate_state") in {"quarantined", "identity_conflict", "rejected", "excluded"})


def historical_notes_for_display(item: Mapping[str, Any]) -> dict[str, Any]:
    legacy = item.get("legacy_review_notes")
    if _analysis_restricted(item) or not isinstance(legacy, Mapping) or not isinstance(legacy.get("fields"), Mapping):
        return {}
    return {"status": "pending_dependency_review", "source_sha256": str(legacy.get("source_sha256") or ""),
            "fields": {field: _localized(legacy["fields"][field]) for field in CONTENT_FIELDS if field in legacy["fields"]}}


def distinct_history_fields(fields: Mapping[str, Any], *others: Mapping[str, Any]) -> dict[str, Any]:
    differences = {}
    for field, versions in fields.items():
        if isinstance(versions, Mapping):
            shown = {str(value).strip() for group in others for visible in [group.get(field)]
                     if isinstance(visible, Mapping) for value in visible.values() if value}
            differences[field] = {language: value for language, value in versions.items()
                                  if value and str(value).strip() not in shown}
    return differences


def _row(item: Mapping[str, Any]) -> dict[str, Any]:
    work_id = str(item.get("work_id") or item.get("canonical_work_id") or "")
    if not work_id:
        raise ValueError("Literature review requires canonical work identity")
    blocked = _analysis_restricted(item)
    from .literature_analysis_recovery import resolve_review_content

    summary_name, summary, recovered = resolve_review_content(item)
    recovery_primary = not blocked and recovered.get("placement") == "primary"
    content = {field: _localized(summary.get(field)) for field in CONTENT_FIELDS} if not blocked else {}
    abstract = _localized(item.get("abstract")) if not blocked else _localized("")
    if content and not any(value["en"] or value["zh-CN"] for value in content.values()):
        content = {}
    if not blocked and not item.get("abstract") and not item.get("pdf_text_excerpt") and not item.get("screening_summary") and summary.get("read_status") == "metadata_abstract_only":
        content = {}  # Legacy title-derived templates are not paper analyses.
    all_field_states = item.get("analysis_field_states") or {}
    field_states = {summary_name: all_field_states.get(summary_name) or {}}
    field_stale = any(isinstance(state, Mapping) and state.get("status") not in {"current", "verification_deferred"} for group in field_states.values() if isinstance(group, Mapping) for state in group.values())
    # Current field assessments supersede the coarse parse-time legacy flag.
    assessed = any(isinstance(group, Mapping) and bool(group) for group in field_states.values())
    stale = item.get("basic_analysis_state") == "stale" and not assessed
    has_abstract = any(abstract.values())
    historical = historical_notes_for_display(item)
    saved = item.get("review_verification_deferred") is True and bool(content or historical.get("fields"))
    if blocked:
        analysis = "blocked"
    elif recovery_primary:
        analysis = "historical_reading"
    elif field_stale or stale and content and not saved:
        analysis = "stale"
    elif saved:
        analysis = "verification_deferred"
    else:
        analysis = "available" if content else "abstract_only" if has_abstract else "pending"
    evidence = []
    if not blocked:
        for receipt in item.get("document_parses") or []:
            if isinstance(receipt, Mapping):
                evidence.append({"kind": "parse", "path": str(receipt.get("normalized_output") or ""), "content_hash": receipt.get("input_sha256"), "parser": receipt.get("parser"), "parser_version": receipt.get("parser_version"), "status": receipt.get("status"), "quality": receipt.get("quality"), "work_id": receipt.get("work_id"), "remote_operation_status": receipt.get("remote_operation_status")})
        for passage in item.get("evidence_passages") or []:
            if isinstance(passage, Mapping):
                evidence.append({"kind": "passage", "text": str(passage.get("text") or ""), "page": passage.get("page"), "block_id": passage.get("block_id"), "path": str(passage.get("source_path") or "")})
    statuses = item.get("score_status")
    if not isinstance(statuses, Mapping):
        statuses = {}
    scores = {field: {"value": _number(item.get(field)), "status": statuses.get(field) or ("recorded" if _number(item.get(field)) is not None else "not_evaluated")} for field in ("citation_weight", "relevance_score", "journal_score")}
    scientific = item.get("core_review_state")
    scientific = scientific if isinstance(scientific, Mapping) else {}
    assessment = item.get("admission_assessment")
    if (not blocked and isinstance(assessment, Mapping) and assessment.get("source") == "verified_core_receipt"
            and assessment.get("decision") in {"accepted", "excluded", "deferred"}
            and assessment.get("decision") == scientific.get("admission")
            and re.fullmatch(r"sha256:[a-f0-9]{64}", str(assessment.get("receipt_hash") or ""))):
        assessment = {"decision": assessment["decision"], "reason": _localized(assessment.get("reason")),
                      "source": assessment["source"], "receipt_hash": assessment["receipt_hash"]}
    else:
        assessment = {}
    pending = []
    if item.get("local_abstract_status") == "awaiting_material" and not item.get("abstract"):
        pending.append({
            "zh-CN": "摘要待补材料：尚无身份可核验的摘要。PDF 首页和题名不作为证据。",
            "en": "Abstract material pending: no identity-bound abstract is available. The first page and title are not evidence.",
        })
    if any(entry.get("remote_operation_status") in {"outcome_unknown", "submitted"} for entry in evidence):
        pending.append({"zh-CN": "本地回退解析可按质量和权限使用，但远端结果未知或仍待完成；不能据此认定未上传或远端成功。请先核查服务结果，显式恢复前不要重复外发。", "en": "The local fallback remains subject to quality and permission checks, but the remote outcome is unknown or still pending. Do not infer no upload or remote success. Inspect service results before explicitly recovering; do not automatically resend."})
    if blocked:
        pending.append({"zh-CN": "仅保留元数据；当前用途或隔离规则不允许正文分析。", "en": "Metadata only; current use or quarantine rules prohibit body analysis."})
    elif recovery_primary:
        pending.append({"zh-CN": "已恢复旧初筛供阅读，尚未按当前证据复核；不代表准入、全文精读或科研确认。", "en": "Earlier screening was recovered for reading, not reverified against current evidence. It does not establish admission, full-text review or scientific confirmation."})
    elif saved:
        pending.append({"zh-CN": "保留已存解读供阅读；本轮未完成相关材料核验，不作为当前已核验证据。", "en": "Saved analysis is retained for reading. Related material was not verified in this read and is not current verified evidence."})
    elif analysis in {"pending", "abstract_only", "stale"}:
        pending.append({"zh-CN": "已有解析需补基础分析。" if evidence and analysis == "pending" else "核查现有材料并补充或更新基础分析。", "en": "Add basic analysis from the existing parse." if evidence and analysis == "pending" else "Check existing material and add or update basic analysis."})
    over_budget = item.get("parser_state") == "read_budget_exceeded"
    attachment = str(item.get("attachment_state") or "")
    attachment_messages = {
        "content_changed": ("登记的本地 PDF 内容已变化；旧解析不能作为当前证据。请通过 Core 登记并核验新版，再仅更新依赖该材料的分析；历史记录保留。", "The registered local PDF content changed. Its old parse is not current evidence. Register and verify the new version through Core, then update only dependent analysis; history is retained."),
        "unavailable": ("登记的 PDF 暂不可用；下方仅保留经过字节核验且权限允许的历史解析，未证明外部原文件仍是当前版本。请通过 Core 恢复定位，不必因此重新下载。", "The registered PDF is unavailable. Only byte-verified, permitted historical parses are retained; freshness of the external file is not established. Restore its locator through Core rather than automatically redownloading."),
        "unsafe_locator": ("登记的 PDF 定位越界或不安全，未读取该文件。请通过 Core 修复来源定位；不会扫描相邻目录或删除历史记录。", "The registered PDF locator is unsafe and was not read. Repair the source locator through Core; neighboring folders are not scanned and history is retained."),
        "read_budget_exceeded": ("本地 PDF 核验超过本次总读取预算，不表示文件损坏。请缩小所选文献范围，或显式调整 --attachment-read-budget（字节，默认 64 MiB，最多 1 GiB）；不增加模型上下文或自动重解析。", "Local PDF verification exceeded this read's total byte budget; corruption is not established. Select fewer works or explicitly adjust --attachment-read-budget (bytes, default 64 MiB, maximum 1 GiB). This does not expand model context or automatically reparse."),
    }
    if not blocked and attachment in attachment_messages:
        message = attachment_messages[attachment]
        pending.append({"zh-CN": message[0], "en": message[1]})
    if not blocked and (item.get("pdf_path") or item.get("local_attachment_path")) and not item.get("verified_pdf_links") and attachment not in attachment_messages:
        pending.append({"zh-CN": "已有 PDF 路径尚未通过当前登记与内容核验，因此未生成本地入口。请通过 Core 精确映射附件；不会扫描目录或自动下载。", "en": "An existing PDF path has not passed current registration and content verification, so no local link is exposed. Map the exact attachment through Core; no directory scan or automatic download is performed."})
    if not blocked and "registered_attachment_parse_outdated" in (item.get("evidence_issues") or []):
        pending.append({"zh-CN": "已登记当前 PDF，但已有解析仅对应旧版；请解析当前附件并局部复核，不将旧结果混作新版证据。", "en": "The current PDF is registered, but existing parses belong to an older version. Parse the current attachment and review dependent fields; do not mix old results into current evidence."})
    from .document_identity import ARXIV_VERSION_REVIEW_ISSUES

    if not blocked and ARXIV_VERSION_REVIEW_ISSUES.intersection(item.get("evidence_issues") or []):
        pending.append({"zh-CN": "本地 PDF 未证明与当前选定的预印本版本一致；旧解析和本地入口不作为当前证据。请核对并登记确切版本，原文件和历史回执保留。",
                        "en": "The local PDF has not been verified against the selected preprint version. The earlier parse and local link are not current evidence. Register the exact version; originals and receipts are retained."})
    labels = {"one_sentence": ("内容概括", "Summary"), "research_question": ("研究问题", "Research question"), "data_used": ("数据", "Data"), "methods": ("方法", "Methods"), "scientific_results": ("研究结果", "Results"), "limitations": ("限制", "Limitations"), "relevance_to_study": ("研究用途", "Project relevance"), "read_status": ("材料阅读状态", "Material reading status"), "pdf_excerpt": ("全文摘录", "Full-text excerpt")}
    reasons = {"input_field_changed": ("依赖的文献字段已变化或不可读", "a dependent input field changed or is unavailable"), "parse_evidence_changed": ("依赖的解析、段落或内容版本已变化或不可读", "dependent parse, passage or content evidence changed or is unavailable"), "collection_membership_changed": ("依赖的文献集合已变化", "the dependent collection changed"), "analysis_output_changed": ("分析文字与原绑定不一致", "the analysis text no longer matches its binding"), "invalid_analysis_binding": ("分析绑定无效", "the analysis binding is invalid"), "analysis_access_restricted": ("当前权限不允许该分析", "current permissions prohibit this analysis")}
    for group in field_states.values():
        if not isinstance(group, Mapping):
            continue
        for field, state in group.items():
            if field not in labels or not isinstance(state, Mapping) or state.get("status") in {"current", "verification_deferred"}:
                continue
            label = labels[field]
            why = reasons.get(str(state.get("reason")), reasons["invalid_analysis_binding"])
            pending.append({"zh-CN": f"{label[0]}待复核：{why[0]}；已隐藏该项旧分析，其他仍有效的字段及原始记录保留。", "en": f"{label[1]} needs review: {why[1]}. This stale analysis field is hidden; other current fields and canonical records remain."})
    if "source_permission_requires_analysis_rebinding" in (item.get("evidence_issues") or []):
        pending.append({"zh-CN": "部分来源已撤回；仅显示经另一合法来源及内容哈希核验的解析证据。旧摘要来源尚未证明，请通过 Core 重新绑定分析；文献与笔记保留。", "en": "A source has been withdrawn. Only parse evidence verified against another permitted source and its content hash is shown. Rebind unattributed summaries through Core; records and notes are retained."})
    if scientific.get("admission") == "unverified":
        pending.append({"zh-CN": "现有活动清单尚未通过准入回执、项目身份或科研角色核验；保留文献记录，请通过 Core 检查准入，不将旧标记当作已准入。", "en": "The active list has not passed admission receipt, project identity or scientific-role checks. Records are retained; review admission through Core rather than treating legacy flags as verified admission."})
    if scientific.get("confirmation") == "stale":
        pending.append({"zh-CN": "既有确认不再匹配当前语料或科研用途，请复核变化后再确认；文献和笔记仍保留。", "en": "The prior confirmation no longer matches the current corpus or scientific use. Review the changes before confirming again; records and notes are retained."})
    requirement = item.get("parse_requirement_state")
    capability_gap = isinstance(requirement, Mapping) and requirement.get("status") == "unavailable" and requirement.get("reason") == "requested_parse_capability_unavailable"
    if not blocked and capability_gap and isinstance(requirement, Mapping):
        names = {"text": ("正文", "text"), "tables": ("表格", "tables"), "formulas": ("公式", "formulas")}
        requested = requirement.get("required")
        labels = [names[name] for name in requested if isinstance(name, str) and name in names] if isinstance(requested, list) else []
        zh = "、".join(label[0] for label in labels)
        en = ", ".join(label[1] for label in labels)
        pending.append({"zh-CN": f"已有解析不满足本次所需结构（{zh}）；请通过 Core 仅补该篇必要的解析。保留现有材料，不因此重新下载，也不表示原文或科学结论已损坏。", "en": f"Existing parses do not supply the requested structures ({en}). Request only the needed parse upgrade through Core; keep the material rather than redownloading. This does not establish corruption or scientific validity."})
    unusable_receipt = "parse_receipt_not_usable" in (item.get("evidence_issues") or [])
    if not blocked and unusable_receipt:
        pending.append({"zh-CN": "解析回执尚未证明可用：可能失败、仍在处理中或缺少所需终态。请通过 Core 核查或显式恢复对应请求；保留材料与历史记录，不自动重试或重新下载，也不表示文件损坏。", "en": "The parse receipt does not establish a usable result: it may be failed, still running or missing the required terminal status. Review or explicitly recover the request through Core. Keep the material and history; do not automatically retry or redownload. This does not establish file corruption."})
    if not blocked and over_budget and attachment != "read_budget_exceeded":
        if "normalized_evidence_read_budget_exceeded" in (item.get("evidence_issues") or []):
            pending.append({"zh-CN": "规范化解析文件超过单文件 8 MiB 能力核验上限，本次尚未核验；不表示损坏，也不应重新下载。请通过 Core 审阅并准备有绑定的较小证据产物；附件读取预算不能提高此上限。", "en": "The normalized parse exceeds the per-file 8 MiB capability verification limit and is unverified in this read, not proven corrupt. Review and prepare smaller bound evidence through Core instead of redownloading. The attachment read budget does not raise this limit."})
        else:
            pending.append({"zh-CN": "段落文件超过读取预算，尚未完成本次完整性核验；这不表示证据损坏，不应因此重新下载。请通过 Core 按需选择较小证据片段，或在受控审阅后调整读取预算。", "en": "The passage file exceeds the read budget, so integrity has not been verified in this read. This does not establish corruption and is not a reason to redownload. Select smaller evidence segments through Core, or adjust the read budget after controlled review."})
    if not blocked and not over_budget and not capability_gap and not unusable_receipt and not (item.get("pdf_path") or item.get("local_attachment_path") or evidence):
        pending.append({"zh-CN": "尚无登记全文；需要全文时通过 Core 合法获取或补入。", "en": "No full text is registered; request lawful acquisition or import through Core when needed."})
    return {
        "work_id": work_id,
        "anchor": "work-" + hashlib.sha256(work_id.encode("utf-8")).hexdigest()[:24],
        "aliases": sorted({str(value) for value in (item.get("bibtex_key"), item.get("doi"), *(item.get("identity_aliases") or [])) if value}),
        "title": str(item.get("title") or ""),
        "display_id": str(item.get("bibtex_key") or item.get("citation_key") or work_id),
        "authors": [str(author) for author in item.get("authors") or []],
        "year": str(item.get("year") or ""),
        "venue": str(item.get("publication") or item.get("venue") or ""),
        "doi": str(item.get("doi") or ""),
        "url": public_literature_url(str(item.get("url") or "")),
        "pdf_links": [] if blocked else [
            *[dict(link) for link in item.get("verified_pdf_links") or [] if isinstance(link, Mapping)
              and link.get("kind") == "local" and str(link.get("href") or "").startswith("file:///")],
            *([{"kind": "online", "href": public_literature_url(str(item["pdf_url"]))}]
              if public_literature_url(str(item.get("pdf_url") or "")) else []),
        ],
        "source_types": _sources(item),
        "priority": _number(item.get("reading_priority")) if _number(item.get("reading_priority")) is not None else _number(item.get("screening_reading_order")),
        "citation_role": (
            {"zh-CN": "方法背景，不作为项目实证", "en": "Method background, not empirical evidence for this project"}
            if item.get("research_evidence_scope") == METHOD
            else _localized(item.get("screening_citation_role") or item.get("current_project_use"))
        ),
        "admission_suggestion": "" if blocked else str(item.get("screening_admission_suggestion") or ""),
        "admission_reason": _localized(item.get("screening_admission_reason")) if not blocked else _localized(None),
        "admission_assessment": assessment,
        "journal_metrics": _journal_metrics(item),
        "scores": scores,
        "citation_metric": _public_provenance(citation_count_origin(item)),
        "score_provenance": _public_provenance(item.get("score_provenance") or {}),
        "project_use": str(item.get("current_project_use") or ""),
        "content": content,
        "historical_notes": historical,
        "recovered_reading": {**recovered, "fields": {} if recovery_primary else recovered.get("fields") or {}} if recovered and not blocked else {},
        "abstract": abstract,
        "summary_basis": "restricted" if blocked else "recovered_analysis" if recovery_primary else "saved_analysis" if saved else "existing_summary" if content else "abstract" if has_abstract else "metadata_only",
        "states": {"analysis": analysis, "parse": "restricted" if blocked else str(item.get("parser_state") or ("recorded" if evidence else "not_recorded")), "admission": str(scientific.get("admission") or "not_established"), "confirmation": str(scientific.get("confirmation") or "not_established"), "deep_reading": "not_established"},
        "evidence": evidence,
        "pending_actions": pending,
        "analysis_fields": _public_provenance(field_states),
    }


def build_review_model_from_snapshot(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """Pure projection used with fixed staged inputs or a committed snapshot."""
    from .literature_read_policy import REVIEW_INPUT_CONTRACT

    if snapshot.get("schema_version") not in {REVIEW_INPUT_CONTRACT, "dpl.shared_literature_snapshot.v1"} or snapshot.get("status") != "available":
        raise ValueError("Literature review requires a complete compatible snapshot; migrate or recover first")
    items = snapshot.get("items")
    if not isinstance(items, list) or any(not isinstance(item, Mapping) for item in items):
        raise ValueError("Invalid literature review snapshot items")
    rows = [_row(item) for item in items]
    if len({row["work_id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate work identity in literature review")
    rows.sort(key=lambda row: (row["priority"] is None, row["priority"] or 0, row["scores"]["citation_weight"]["value"] is None, -(row["scores"]["citation_weight"]["value"] or 0), row["work_id"]))
    states = Counter(row["states"]["analysis"] for row in rows)
    sources = Counter(source for row in rows for source in row["source_types"])
    count = len(rows)
    available = states["available"]
    restricted = states["blocked"]
    deferred = states["verification_deferred"]
    recovered = states["historical_reading"]
    pending = count - available - restricted - deferred - recovered
    membership = snapshot.get("membership")
    membership = membership if isinstance(membership, Mapping) else {}
    admission = membership.get("admission")
    confirmation = membership.get("confirmation")
    model = {
        "schema_version": REVIEW_SCHEMA,
        "producer": "Draftpaper-loop",
        "project_id": snapshot.get("project_id"),
        "scope": snapshot.get("scope"),
        "input_binding": {"registry_hash": snapshot.get("registry_hash"), "snapshot_hash": snapshot.get("snapshot_hash"), "admission_receipt_hash": admission.get("receipt_hash") if isinstance(admission, Mapping) else None, "confirmation_receipt_hash": confirmation.get("receipt_hash") if isinstance(confirmation, Mapping) else None},
        "summary": {"zh-CN": f"本轮整理了 {count} 篇文献，保留各自来源、科研评分和项目用途。其中 {available} 篇已有基础概括，{recovered} 篇优先展示恢复的旧初筛，{deferred} 篇保留已存解读但暂缓材料核验，{pending} 篇仍需补充或复核分析，{restricted} 篇仅显示受限元数据。AI 先完成初筛判断、理由和限定用途，人工仅纠正有异议的条目，无需逐篇重复判断；未完成或依据变化的判断由 Agent 补齐或复核。已有历史意见保留，不冒充本轮 AI 核验。页面生成不代表科学确认或完成教学深读。", "en": f"This review organizes {count} papers with their sources, scientific scores and project uses. Basic summaries are available for {available}; {recovered} lead with recovered historical screening; {deferred} retain saved analysis with verification deferred; {pending} need additional analysis or review; {restricted} are metadata-only. AI performs screening, explains its reasons and limits the intended use; humans only correct disagreements, without repeating each decision. The Agent completes missing assessments and rechecks changed evidence. Historical opinions are preserved, not presented as fresh AI verification. Page generation is not scientific confirmation or completed teaching analysis."},
        "counts": {"total": count, "analysis_available": available, "analysis_historical_reading": recovered, "analysis_verification_deferred": deferred, "analysis_pending": pending, "restricted": restricted, "sources": dict(sorted(sources.items()))},
        "items": rows,
    }
    model["generation"] = model_fingerprint(model)
    return model


def build_literature_review_model(project: str | Path, *, scope: str = "candidates", attachment_read_budget: int | None = None) -> dict[str, Any]:
    from .literature_repository import read_literature_review_snapshot

    from .literature_review_localization import localize_review_model
    from .project_state import load_project

    return localize_review_model(load_project(project).path, build_review_model_from_snapshot(read_literature_review_snapshot(
        project, scope=scope, attachment_read_budget=attachment_read_budget)))
