"""Derive a bounded literature scope without treating it as scientific approval."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .literature_language import cjk_title_focus, distinctive_terms, language_codes
from .literature_research_queries import METHOD, PRIMARY, validate_research_queries

_BLUEPRINT = "research_plan/research_blueprint.json"
_MAX_BLUEPRINT_BYTES = 512 * 1024
_TASKS = {
    "early warning": ("early warning", "warning lead time"),
    "mapping": ("mapping", "mapped"),
    "monitoring": ("monitoring", "monitored"),
    "classification": ("classification performance", "classify", "classified", "classifying"),
    "detection": ("detected", "detect", "detecting"),
    "prediction": ("prediction", "predicted", "forecasting"),
    "forecasting": ("forecasting", "forecast"),
    "measurement": ("measurement", "measured", "measurements", "measure", "measures"),
    "estimation": ("estimation", "estimated"),
    "assessment": ("assessment", "assessed"),
    "benchmark": ("benchmark", "benchmarked", "benchmarking"),
    "audit": ("audit", "audited", "auditing"),
}
_TASK_PATTERN = r"(?P<task>" + "|".join(_TASKS) + r")"
_SUBJECT_PATTERN = r"(?P<subject>[^.,;:!?]+?)"
_FRAME_END = r"(?=\s+(?:using|via|with|under|based on)\b|[.,;:!?]|$)"
_FRAME = re.compile(
    r"\b" + _TASK_PATTERN + r"\s+(?:of\s+)?" + _SUBJECT_PATTERN + _FRAME_END,
    re.IGNORECASE,
)
_SUBJECT_FIRST = re.compile(r"^" + _SUBJECT_PATTERN + r"\s+" + _TASK_PATTERN + _FRAME_END, re.IGNORECASE)
_CJK_METHOD_FIRST = re.compile(r"^基于([^的。；\r\n]+)的([^的。；\r\n]+)$")
_CJK_BARE_SCOPE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]{4,32}")
_WORKFLOW = re.compile(r"\bworkflow for (?:heterogeneous )?(.+?) (?:evidence|data|assets)\b", re.IGNORECASE)
_NAMED_PAIR = re.compile(r"\b([A-Za-z][A-Za-z0-9-]{1,30})\u00d7([A-Za-z][A-Za-z0-9-]{1,30})\b")
_RESOURCE_PREFIX = re.compile(r"([A-Z][A-Z0-9]{1,8}/[A-Z][A-Z0-9]{1,8}) (.+)")
_EARTH_OBSERVATION = ("earth observation", "earth observations", "remote sensing", "satellite imagery")
_MODALITIES = (("X-ray", "xray", "x ray"), ("spectroscopy",), ("time series",), ("satellite imagery",))
_METHODS = (
    "remote sensing", "earth observation", "time series", "spectroscopy",
    "source held out", "cross validation", "spatially grouped", "multimodal",
    "transformer", "regression", "difference in differences", "case study",
    "interviews", "google earth engine",
)
_VAGUE_SUBJECT = frozenset({
    "this", "new", "general", "it", "science", "subject", "evidence", "dataset",
    "approach", "method", "data", "model", "results", "study", "system", "image", "images", "text",
})


def _matching_blueprint(root: Path, metadata: Mapping[str, Any]) -> dict[str, Any]:
    path = root / _BLUEPRINT
    try:
        if (path.is_symlink() or path.parent.is_symlink() or not path.is_file()
                or not path.resolve().is_relative_to(root.resolve())):
            return {}
        with path.open("rb") as handle:
            raw = handle.read(_MAX_BLUEPRINT_BYTES + 1)
        value = json.loads(raw.decode("utf-8-sig")) if len(raw) <= _MAX_BLUEPRINT_BYTES else None
    except (OSError, RuntimeError, ValueError):
        return {}
    objective = metadata.get("research_objective")
    if (not isinstance(value, dict) or value.get("status") != "written"
            or not metadata.get("project_id") or value.get("project_id") != metadata.get("project_id")
            or value.get("idea") != metadata.get("idea")
            or (objective and value.get("research_objective") != objective)):
        return {}
    return value


def _subject_groups(text: str) -> list[list[str]]:
    groups = []
    for part in re.split(r"\s+and\s+|\u00d7", text, flags=re.IGNORECASE):
        part = re.sub(r"^(?:the|an?)\s+", "", part.strip(), flags=re.IGNORECASE)
        words = re.findall(r"[A-Za-z][A-Za-z0-9-]*", part)
        if (not 1 <= len(words) <= 8 or len(part) > 72
                or re.search(r"\b(?:or|using|via|with|under|based on)\b", part, re.IGNORECASE)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 /-]*", part)
                or any("/" in word and not re.fullmatch(r"[A-Z]{1,8}/[A-Z]{1,8}", word) for word in part.split())
                or not (distinctive_terms(part) - _VAGUE_SUBJECT)):
            return []
        if resource := _RESOURCE_PREFIX.fullmatch(part):
            code, part = resource.groups()
            groups.append([code, code.replace("/", " ")])
        group = [part]
        if re.search(r"(?:^| )[A-Z][A-Z0-9]{1,10}s$", part):
            group.append(part[:-1])
        elif re.search(r" [A-Z][A-Z0-9]{1,10}$", part):
            group.append(part + "s")
        groups.append(group)
    return groups if 1 <= len(groups) <= 4 else []


def _searchable_text(text: str) -> str:
    return " ".join(re.sub(r"[-_\u2010-\u2013]", " ", text.casefold()).split())


def _declares(text: str, term: str) -> bool:
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(_searchable_text(term)) + r"(?![a-z0-9])", text))


def _english_focus(title: str, current_scope: str, *, structured: bool) -> tuple[list[list[str]], list[str]]:
    if language_codes(title) != ["en"]:
        return [], []
    for frame in (_FRAME, _SUBJECT_FIRST):
        if match := frame.search(title):
            subject = _subject_groups(match["subject"])
            if subject:
                return subject, list(_TASKS[match["task"].casefold()])
    if not structured:
        return [], []
    # Named paired resources and explicitly scoped workflow titles can derive a
    # task from the current objective without publishing the objective text.
    pair = _NAMED_PAIR.search(title.split(":", 1)[0])
    workflow = _WORKFLOW.search(title)
    subject = _subject_groups("\u00d7".join(pair.groups())) if pair else (
        _subject_groups(workflow[1]) if workflow else []
    )
    if subject:
        if workflow and re.search(r"\baudit(?:able|s|ing|ed)?\b", current_scope, re.IGNORECASE):
            if any(_declares(_searchable_text(current_scope), term) for term in _EARTH_OBSERVATION):
                subject.append(list(_EARTH_OBSERVATION))
            return subject, list(_TASKS["audit"])
        for cue in ("measurement", "estimation", "assessment", "benchmark", "mapping", "monitoring"):
            if re.search(r"\b" + cue + r"(?:s|ed|ing)?\b", current_scope, re.IGNORECASE):
                return subject, list(_TASKS[cue])
    return [], []


def _method_facets(text: str, field: str, task: list[str]) -> list[list[list[str]]]:
    normalized = _searchable_text(text)
    method_facets: list[list[list[str]]] = []
    used: set[str] = set()
    if (_declares(normalized, "google earth engine")
            and any(_declares(normalized, term) for term in _EARTH_OBSERVATION)):
        method_facets.append([["google earth engine"], list(_EARTH_OBSERVATION)])
        used.update(("google earth engine", "earth observation", "remote sensing"))
    for term in ("source held out", "spatially grouped", "multimodal"):
        if not _declares(normalized, term):
            continue
        if term == "source held out":
            groups = [[term, "source isolated"], ["validation", "cross validation", "test partition", "test partitions"]]
        elif term == "spatially grouped":
            groups = [["spatial", "spatially"], ["cross validation", "blocked validation", "spatial validation", "held out"]]
        else:
            groups = [[term, "multi modal", "cross modal"], [
                "representation learning", "multimodal learning", "contrastive alignment", "feature fusion",
                "modality fusion", "machine learning", "multimodal benchmark", "multimodal benchmarks",
            ]]
        method_facets.append(groups)
        used.add(term)
    # Find transferable application methods without equating instruments.
    declared = _searchable_text(" ".join([text, field]))
    if "classify" in task and _declares(declared, "machine learning"):
        for names in _MODALITIES:
            if any(_declares(declared, name) for name in names):
                algorithm = ["machine learning classifier", "machine learning classifiers", "supervised machine learning",
                             "machine learning methods", "machine learning algorithms"]
                method_facets.append([algorithm, list(names), [*task, "classifier", "classifiers"]])
                break
    if len(method_facets) < 2:
        method_facets.extend([[term], task] for term in _METHODS if term not in used and _declares(normalized, term))
        return method_facets[:2]
    return method_facets[:3]


def _alias_group(terms: list[str], used: set[str]) -> list[str]:
    result = []
    for term in terms:
        key = term.casefold()
        if (key not in used and 2 <= len(term) <= 100 and term.strip() == term
                and not any(ord(char) < 32 for char in term) and distinctive_terms(term)):
            result.append(term)
            used.add(key)
    return result[:8]


def _query_rows(
    subject: list[list[str]], task: list[str], methods: list[list[list[str]]], languages: list[str],
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(purpose: str, groups: list[list[str]], language: str) -> None:
        used: set[str] = set()
        anchors = [_alias_group(group, used) for group in groups]
        if any(not group for group in anchors):
            return
        in_language = [next((term for term in group if language_codes(term) == [language]), "") for group in anchors]
        if not all(in_language):
            return
        query = " ".join(in_language)
        if len(query) > 220 or query.casefold() in seen:
            return
        group = "auto-primary" if purpose == PRIMARY else "auto-method"
        row = {"group": group, "purpose": purpose, "query": query, "anchors": anchors,
               **({"evidence_anchor_groups": [len(anchors)]} if purpose == PRIMARY else {})}
        digest = hashlib.sha256(json.dumps(row, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        result.append({**row, "query_id": f"{group}-{digest[:12]}"})
        seen.add(query.casefold())

    for language in languages:
        add(PRIMARY, [*subject, task], language)
    if not result:
        return []
    for language in languages:
        for facet in methods:
            add(METHOD, facet, language)
    return validate_research_queries(result)


def derive_literature_plan(root: Path, metadata: Mapping[str, Any]) -> dict[str, Any]:
    """Use only bounded title and objective scope, with no model or provider calls."""
    idea = str(metadata.get("idea") or "").strip()[:1200].strip()
    blueprint = _matching_blueprint(root, metadata)
    raw_objective = metadata.get("research_objective") or blueprint.get("research_objective")
    objective = raw_objective if isinstance(raw_objective, Mapping) else {}
    title = str(objective.get("working_title") or blueprint.get("title") or "")[:300]
    title_zh = str(objective.get("working_title_zh_cn") or "")[:300]
    scope = str(objective.get("scientific_objective") or "")[:1200]
    hypothesis = str(objective.get("methodological_hypothesis") or "")[:1000]
    source = "research_blueprint" if blueprint else "research_objective" if objective else "idea"
    rows: list[dict[str, Any]] = []
    for text, scope_source in ((title, source), (title_zh, source), (idea, "idea")):
        focus = cjk_title_focus(text)
        if focus is None and (method_first := _CJK_METHOD_FIRST.fullmatch(text.strip())):
            method_text, target = method_first.groups()
            focus = cjk_title_focus(f"面向{target}的{method_text}")
        if focus is None and _CJK_BARE_SCOPE.fullmatch(text):
            target = text.removeprefix("面向")
            if not target.startswith(("基于", "利用", "采用", "开展", "进行")):
                focus = cjk_title_focus(f"面向{target}的研究")
        if focus:
            languages = ["zh-CN", "en"] if len(focus["subject"]) > 1 else ["zh-CN"]
            methods = [[method, focus["task"]] for method in focus["method_groups"][:2]]
            rows = _query_rows([focus["subject"]], focus["task"], methods, languages)
        else:
            subject, task = _english_focus(text, " ".join([scope, title]), structured=scope_source != "idea")
            if subject and task:
                method_context = " ".join([hypothesis, scope, title, idea])
                methods = _method_facets(method_context, str(metadata.get("field") or "")[:300], task)
                rows = _query_rows(subject, task, methods, ["en"])
        if rows:
            source = scope_source
            break
    purposes = {row["purpose"] for row in rows}
    if PRIMARY not in purposes:
        status, missing = "scope_review_required", ["primary_evidence"]
        clarification = "要找的是哪类研究对象？论文必须实际测量、比较或验证什么，才算实证？"
        clarification_en = "What is the study subject, and what must a paper actually measure, compare, or test?"
    elif METHOD not in purposes:
        status, missing = "partial", [METHOD]
        clarification = "实证范围已明确；还需检索哪种方法或验证设计作为背景？"
        clarification_en = "The primary scope is clear. Which method or validation design should inform it?"
    else:
        status, missing, clarification, clarification_en = "ready", [], "", ""
    return {"status": status, "source": source, "queries": rows, "missing": missing,
            **({"clarification_zh": clarification, "clarification_en": clarification_en} if clarification else {})}
