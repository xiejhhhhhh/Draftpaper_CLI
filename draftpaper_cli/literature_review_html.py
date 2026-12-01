"""Independent, bilingual, offline Core literature review page."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .literature_reading_plan import ReadingPlanRequest
from urllib.parse import quote

from .literature_review_model import REVIEW_SCHEMA, _row, distinct_history_fields, model_fingerprint, public_literature_url, review_row_excluded
from .literature_review_publication import (
    ReviewPublicationError,
    source_review_allowances,
    validate_review_content_continuity,
)
from .state_kernel import atomic_write_bytes, atomic_write_json


_LABELS = {
    "one_sentence": ("核心概括", "Core contribution"), "research_question": ("研究问题", "Research question"),
    "data_used": ("数据与研究对象", "Data and study population"), "methods": ("方法", "Methods"),
    "scientific_results": ("发现与结果", "Findings and results"), "limitations": ("局限与适用边界", "Limitations and transfer boundaries"),
    "relevance_to_study": ("与当前项目的关系", "Relation to this project"),
    "citation_weight": ("引用权重", "Citation weight"), "relevance_score": ("相关性", "Relevance"),
    "journal_score": ("期刊权威性", "Journal authority"),
    "available": ("已有基础概括", "Basic summary available"), "pending": ("待分析", "Analysis pending"),
    "verification_deferred": ("已存解读；核验暂缓", "Saved analysis; verification deferred"),
    "historical_reading": ("已恢复的旧初筛", "Recovered historical screening"),
    "abstract_only": ("仅摘要材料", "Abstract-level material"), "stale": ("分析待复核", "Analysis needs review"),
    "blocked": ("仅元数据", "Metadata only"), "online_search": ("在线检索", "Online search"),
    "zotero": ("Zotero 导入", "Zotero import"), "local_import": ("本地导入", "Local import"),
    "manual": ("人工登记", "Manual registration"), "unknown": ("来源未记录", "Source not recorded"),
}

_SCIENTIFIC_LABELS = {
    "admission": {"accepted": ("已准入", "Admitted"), "excluded": ("不准入", "Not admitted"), "deferred": ("暂缓准入", "Admission deferred"), "not_established": ("尚未准入", "Admission not established"), "unverified": ("准入待核验", "Admission needs verification")},
    "confirmation": {"confirmed": ("已确认", "Confirmed"), "stale": ("确认待复核", "Confirmation needs review"), "not_established": ("尚未确认", "Confirmation not established")},
    "deep_reading": {"not_established": ("深读尚未核验", "Deep reading not verified")},
}


def _pair(zh: str, en: str, *, tag_languages: bool = False) -> str:
    zh_language = ' lang="zh-CN"' if tag_languages else ""
    en_language = ' lang="en"' if tag_languages else ""
    return f'<span data-lang="zh-CN"{zh_language}>{escape(zh)}</span><span data-lang="en"{en_language}>{escape(en)}</span>'


def _label(key: str) -> str:
    return _pair(*_LABELS.get(key, (key, key)))


def _text(value: Mapping[str, Any]) -> str:
    zh = str(value.get("zh-CN") or "")
    en = str(value.get("en") or "")
    if zh and en or not (zh or en):
        return _pair(zh, en, tag_languages=True)
    # Preserve a clearly labelled source in either view, never fake a translation.
    language = "zh-CN" if zh else "en"
    return f'<span class="original-text" data-original-language="{language}" lang="{language}"><small>{_pair("原文", "Original")} ({language})</small><br>{escape(zh or en)}</span>'


def _score_value(score: Mapping[str, Any]) -> str:
    if score["value"] is None:
        return _pair("未评估", "Not evaluated")
    value = escape(str(score["value"]))
    if score.get("status") == "computed_partial":
        value += " · " + _pair("部分依据", "Partial inputs")
    return value


def _url(value: str, *, evidence: bool = False) -> str:
    if evidence:
        value = value.replace("\\", "/")
        path = PurePosixPath(value)
        if not value.startswith("references/") or ".." in path.parts or ":" in value or "?" in value or "#" in value:
            return ""
        return "../../" + quote(value, safe="/")
    return public_literature_url(value)


def _content_sections(content: Mapping[str, Any]) -> str:
    fields = {key: value for key, value in content.items() if isinstance(value, Mapping) and any(value.values())}
    sections = []
    for key, value in fields.items():
        sections.append(f'<section class="paper-section"><h4>{_label(key)}</h4><p>{_text(value)}</p></section>')
    return "".join(sections)


def _history_html(current: Mapping[str, Any], historical: Mapping[str, Any]) -> str:
    fields = historical.get("fields")
    if not isinstance(fields, Mapping) or not fields:
        return ""
    differences = distinct_history_fields(fields, current)
    contents = _content_sections(differences) or '<p>' + _pair(
        "旧笔记的文字已在主解读中显示，原记录和来源仍保留。",
        "Identical wording is already shown in the main analysis. The original notes and provenance are retained.",
    ) + '</p>'
    return ('<details class="historical-notes"><summary>' + _pair("历史初筛与差异", "Historical screening and differences")
            + '</summary><p class="pending">' + _pair(
                "仅展示与主解读不同的文字；旧笔记未按当前证据依赖复核。",
                "Only wording distinct from the main analysis is shown. The old notes have not been reviewed against current evidence dependencies.",
            ) + '</p>' + contents + '</details>')


def _recovered_reading_html(row: Mapping[str, Any], *, include_fields: bool = True) -> str:
    recovery = row.get("recovered_reading") or {}
    if not recovery:
        return ""
    source = recovery["source"]
    reason = recovery["reason"]
    statement = recovery["reading_statement"]
    details = _content_sections(distinct_history_fields(recovery["fields"], row["content"],
                                (row.get("historical_notes") or {}).get("fields") or {})) if include_fields else ""
    if any(statement.values()) and include_fields:
        details += '<p>' + _pair("原阅读说明：", "Original reading statement: ") + _text(statement) + '</p>'
    if any(reason.values()):
        details += '<p>' + _pair("旧初筛理由：", "Historical screening rationale: ") + _text(reason) + '</p>'
    if not include_fields and not details:
        return ""
    location = f":{source['line']}" if "line" in source else ""
    provenance = f"{source['path']}{location} · #{source['record']} · {source['sha256']}"
    return ('<details class="historical-notes recovered-reading"><summary>' + _label("historical_reading")
            + '</summary><p class="pending">' + _pair("仅供阅读，未按当前证据复核；不是当前准入决定。",
                "For reading only; not reverified against current evidence and not a current admission decision.")
            + '</p>' + details + '<p><small>' + escape(provenance) + '</small></p></details>')


def _pdf_links(row: Mapping[str, Any]) -> str:
    links = []
    for link in row.get("pdf_links") or []:
        href = str(link.get("href") or "")
        local = link.get("kind") == "local"
        # Local URIs are produced only by the exact-attachment read projection.
        if local:
            if not href.startswith("file:///") or re.search(r'[\x00-\x20<>"?\x23]', href):
                continue
        else:
            href = _url(href)
        if href:
            links.append(f'<a class="pdf-link" href="{escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">{_pair("本地 PDF", "Local PDF") if local else _pair("在线 PDF", "Online PDF")}</a>')
    return " · ".join(links)


def _journal(row: Mapping[str, Any]) -> str:
    metrics = row.get("journal_metrics") or {}
    parts = [f'<strong>{escape(str(row.get("venue") or "")) or _pair("期刊/来源未核实", "Venue not verified")}</strong>']
    values = []
    if metrics.get("jcr_quartile"):
        values.append("JCR " + escape(str(metrics["jcr_quartile"])))
    if metrics.get("impact_factor") is not None:
        values.append("IF " + escape(str(metrics["impact_factor"])))
    if values:
        parts.append(" · ".join(values))
    else:
        parts.append(_pair("JCR/IF 不适用", "JCR/IF not applicable") if metrics.get("applicability") == "not_applicable" else _pair("JCR/IF 未获取，未估算", "JCR/IF unavailable; not estimated"))
    if metrics:
        parts.append(escape(str(metrics["provider"])) if metrics.get("provider") else _pair("指标来源未提供", "Metric source not supplied"))
        parts.append(escape(str(metrics["year"])) if metrics.get("year") else _pair("指标年份未提供", "Metric year not supplied"))
        if metrics.get("status") == "legacy_observation_unverified":
            parts.append(_pair("历史观测，待复核", "Historical observation; review pending"))
    parts.append(_pair("框架期刊评分", "Framework journal score") + ": " + _score_value(row["scores"]["journal_score"]))
    return "<br>".join(parts)


def _admission_html(row: Mapping[str, Any]) -> str:
    state = row["states"]["analysis"]
    assessment = row.get("admission_assessment") or {}
    admission = row["states"].get("admission")
    if admission in {"accepted", "excluded", "deferred"}:
        decision = _pair(*_SCIENTIFIC_LABELS["admission"][admission])
        reason = _text(assessment["reason"]) if assessment else _pair("本次仅展示已核验状态，未展示理由。", "Verified status only; rationale is not available in this read.")
        return (
            '<strong>' + decision + '</strong><p class="admission-reason">' + reason
            + '</p><small>' + _pair("已记录的准入决定", "Recorded admission decision")
            + '</small>'
        )
    if state == "blocked":
        return _pair("受限材料：待 Agent 在允许范围内评估，不据此准入。", "Restricted material: Agent assessment must stay within permitted scope; admission is not established.")
    suggestion = str(row.get("admission_suggestion") or "").strip()
    labels = {"accept": ("建议准入", "Suggested admission"), "exclude": ("建议排除", "Suggested exclusion"), "defer": ("建议暂缓", "Suggested deferral")}
    if suggestion.casefold() in labels:
        judgment = _pair(*labels[suggestion.casefold()])
    elif suggestion:
        # Preserve old free-text judgments without inventing their author or translation.
        zh = bool(re.search(r"[\u3400-\u9fff]", suggestion))
        judgment = _text({"zh-CN": suggestion if zh else "", "en": "" if zh else suggestion})
    else:
        return _pair("待 Agent 完成初筛判断与理由；人工仅纠正。", "Agent screening and rationale pending; humans only correct disagreements.")
    reason = row.get("admission_reason") or {}
    rationale = '<p class="admission-reason">' + _text(reason) + "</p>" if any(reason.values()) else '<p class="pending">' + _pair("待 Agent 补充判断依据。", "Agent rationale pending.") + "</p>"
    if state == "stale":
        rationale += '<p class="pending">' + _pair("分析依据已变化：保留原意见，待 Agent 复核。", "Analysis inputs changed: the prior opinion is retained pending Agent reassessment.") + "</p>"
    return "<strong>" + judgment + "</strong>" + rationale


def _row_html(row: Mapping[str, Any]) -> str:
    state = row["states"]["analysis"]
    sources = " · ".join(_label(source) for source in row["source_types"])
    content = _content_sections(row["content"])
    if any(row["abstract"].values()):
        content += f'<section class="paper-section"><h4>{_pair("摘要级材料", "Abstract-level material")}</h4><p>{_text(row["abstract"])}</p></section>'
    if not content:
        content = f'<p class="pending">{_pair("目前没有可展示的基础分析；材料状态与下一步见下方。", "No basic analysis is currently available; see material status and next actions below.")}</p>'
    historical = row.get("historical_notes") or {}
    content += _history_html(row["content"], historical)
    content += _recovered_reading_html(row)
    if row.get("summary_basis") == "saved_analysis":
        content = '<p class="pending">' + _pair("以下为已存解读，供阅读参考；本轮尚未核验相关材料。", "Saved analysis for reading only; the related material was not verified in this read.") + '</p>' + content
    elif row.get("summary_basis") == "recovered_analysis":
        content = '<p class="pending">' + _pair("以下为恢复的旧初筛，不是本轮科研核验。", "Recovered historical screening, not a new scientific verification.") + '</p>' + content
    metric = row.get("citation_metric") or {}
    metric_text = ""
    if metric and (metric.get("value") is not None or metric.get("retrieved_at")):
        count = escape(str(metric["value"])) if metric.get("value") is not None else _pair("未提供", "Not supplied")
        provider = escape(str(metric.get("provider") or "unknown"))
        retrieved = escape(str(metric["retrieved_at"])) if metric.get("retrieved_at") else _pair("未记录", "Not recorded")
        metric_text = f'<details class="citation-metric"><summary>{_pair("被引", "Citations")}: {count}</summary><p>{_pair("来源", "Source")}: {provider}<br>{_pair("获取时间", "Retrieved")}: {retrieved}</p></details>'
    scientific = "".join(
        f'<div><dt>{_pair(*title)}</dt><dd>{_pair(*_SCIENTIFIC_LABELS[field].get(str(row["states"].get(field)), ("待核验", "Needs verification")))}</dd></div>'
        for field, title in (("admission", ("科研准入", "Scientific admission")), ("confirmation", ("语料确认", "Corpus confirmation")), ("deep_reading", ("教学深读", "Teaching analysis")))
    )
    admission = _admission_html(row) if row.get("admission_assessment") else ""
    evidence = []
    for entry in row["evidence"]:
        href = _url(str(entry.get("path") or ""), evidence=True)
        link = f'<a href="{escape(href, quote=True)}">{_pair("打开证据", "Open evidence")}</a>' if href else ""
        if entry.get("kind") == "passage":
            page = escape(str(entry.get("page") or "—"))
            evidence.append(f'<li><p>{escape(str(entry.get("text") or ""))}</p><small>{_pair("页码", "Page")} {page}</small> {link}</li>')
        else:
            evidence.append(f'<li>{_pair("已登记解析回执", "Registered parse receipt")} · {escape(str(entry.get("parser") or "unknown"))} · {escape(str(entry.get("status") or "unknown"))} {link}</li>')
    actions = "".join(f'<li>{_text(action)}</li>' for action in row["pending_actions"])
    href = _url(str(row.get("url") or ""))
    doi = str(row.get("doi") or "")
    if not href and re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        href = "https://doi.org/" + quote(doi, safe="/")
    external = f'<a href="{escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">{_pair("论文落地页", "Paper landing page")}</a>' if href else ""
    role = row.get("citation_role") or {}
    use = _text(role) if any(role.values()) else _pair("用途待安排", "Project use pending")
    technical = escape(json.dumps({"work_id": row["work_id"], "aliases": row["aliases"], "states": row["states"], "score_provenance": row["score_provenance"], "citation_metric": metric, "journal_metrics": row.get("journal_metrics"), "historical_notes_source": historical.get("source_sha256")}, ensure_ascii=False, indent=2))
    priority = row.get("priority")
    priority_text = escape(f"{priority:g}") if isinstance(priority, (int, float)) else _pair("未安排", "Unassigned")
    no_evidence = (_pair("本轮材料核验暂缓；不代表没有登记解析。", "Material verification was deferred; this does not mean no parse was registered.")
                   if row["states"]["parse"] == "read_budget_exceeded" else
                   _pair("没有登记可展示的证据；不据此推断已完成全文阅读。", "No displayable evidence is registered; full-text reading is not established."))
    return f'''<tr id="{escape(row['anchor'])}" class="paper" data-search="{escape(' '.join(row['aliases']), quote=True)}" data-sources="{escape('|'.join(row['source_types']), quote=True)}" data-status="{escape(state)}">
<td class="priority">{priority_text}</td><td class="paper-main"><strong class="citation-key">{escape(str(row.get('display_id') or row['work_id']))}</strong><h3><a href="#{escape(row['anchor'])}">{escape(row['title'])}</a></h3><p class="paper-meta">{escape(', '.join(row['authors']))} · {escape(row['year'])}<br>{sources}</p>{external} {_pdf_links(row)}
<details class="reading"><summary>{_pair("展开数据、方法与结论初筛", "Expand data, methods and findings")}</summary>{content}</details>
<details><summary>{_pair("原文证据与材料状态", "Source evidence and material status")} ({len(evidence)})</summary><ul>{''.join(evidence) or '<li>' + no_evidence + '</li>'}</ul></details>
</td>
<td>{use}</td><td>{_label(state)}<details><summary>{_pair("状态与待办", "States and next actions")}</summary><dl class="scientific-states">{scientific}</dl>{admission}<ul class="next-actions">{actions}</ul></details><details><summary>{_pair("技术核查", "Technical audit")}</summary><pre>{technical}</pre></details></td>
<td>{_score_value(row['scores']['citation_weight'])}{metric_text}</td><td>{_score_value(row['scores']['relevance_score'])}</td><td class="journal">{_journal(row)}</td></tr>'''


_CSS = '''
:root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#17231e;background:#fff;line-height:1.65;letter-spacing:0}
*{box-sizing:border-box}body{margin:0}main{max-width:1664px;margin:auto;padding:32px}a{color:#166742;overflow-wrap:anywhere}p{margin:8px 0;white-space:pre-line;overflow-wrap:anywhere}h1{font-size:26px;line-height:1.25;margin:8px 0 16px}h2{font-size:20px}h3{font-size:16px;line-height:1.45;margin:6px 0}h4{font-size:15px;margin:8px 0}.paper-meta{font-size:13px;color:#506158}.citation-key{font-size:15px;color:#174b36}
.topline{display:flex;justify-content:space-between;gap:16px;align-items:center;flex-wrap:wrap}.languages{display:flex;gap:5px}button,input,select{font:inherit;border:1px solid #bbc9c1;border-radius:4px;background:white;color:inherit;padding:8px;min-height:40px}button{cursor:pointer}button[aria-pressed="true"]{background:#1c6e49;color:white}button:focus-visible,input:focus-visible,select:focus-visible,a:focus-visible{outline:3px solid #db9a31;outline-offset:2px}
.overview{border-top:3px solid #267553;border-bottom:1px solid #c8d4cd;padding:18px 0;margin:18px 0}.toolbar{display:grid;grid-template-columns:minmax(180px,1fr) 190px 190px;gap:12px;margin:20px 0}.toolbar label{display:grid;gap:4px;font-size:14px}.table-scroll{max-width:100%;overflow-x:auto;margin:16px 0}.table-scroll:focus-visible{outline:3px solid #db9a31}table{border-collapse:collapse;width:100%;min-width:1440px;table-layout:fixed;font-size:14px}th,td{border-bottom:1px solid #d9dfdc;padding:12px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#edf3ef}th:nth-child(1){width:70px}th:nth-child(2){width:36%}th:nth-child(3){width:150px}th:nth-child(4){width:130px}th:nth-child(5){width:130px}th:nth-child(6),th:nth-child(7){width:100px}th:nth-child(8){width:230px}.priority{font-variant-numeric:tabular-nums}.journal{line-height:1.8}.paper-section{padding:8px 0;border-bottom:1px solid #edf0ee}details{padding:8px 0}summary{font-weight:600;cursor:pointer;color:#14674b}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px;background:#f2f5f3;padding:12px}.pending,.next-actions{color:#775515}.next-actions{padding-left:18px}.next-actions:empty{display:none}.historical-notes{border-top:2px solid #bdad78;margin-top:16px}body[data-language="zh-CN"] [data-lang="en"],body[data-language="en"] [data-lang="zh-CN"],[hidden]{display:none!important}.empty{padding:30px 0;color:#516159}footer{border-top:1px solid #ccd7d0;padding:18px 0;font-size:14px}.citation-metric{font-size:12px;color:#52645a}
.scientific-states{margin:12px 0}.scientific-states div{min-width:0;margin:8px 0}.scientific-states dt{font-size:13px;color:#52645a}.scientific-states dd{margin:0}
th:nth-child(2){width:39%}th:nth-child(5),th:nth-child(6){width:100px}th:nth-child(7){width:230px}
.excluded-paper{border-bottom:1px solid #d9dfdc;padding:12px 0}.original-text small{color:#52645a}
@media(max-width:768px){main{padding:16px}.toolbar{grid-template-columns:1fr 1fr}.toolbar label:first-child{grid-column:1/-1}h1{font-size:24px}}
@media(max-width:420px){.toolbar{grid-template-columns:1fr}.toolbar label:first-child{grid-column:auto}.scores{gap:12px}.scores div{min-width:90px}.topline{align-items:flex-start}}
'''

_JS = '''
(()=>{const body=document.body;const search=document.getElementById('review-search');const source=document.getElementById('source-filter');const status=document.getElementById('status-filter');const cards=[...document.querySelectorAll('tr.paper,.excluded-paper')];
function filter(){const q=search.value.toLocaleLowerCase().trim();let count=0;for(const card of cards){const show=(!q||(card.textContent+' '+card.dataset.search).toLocaleLowerCase().includes(q))&&(!source.value||card.dataset.sources.split('|').includes(source.value))&&(!status.value||card.dataset.status===status.value);card.hidden=!show;if(show)count++;}document.getElementById('visible-count').textContent=count;document.getElementById('empty-filter').hidden=count!==0;}
const locales=['zh-CN','en'];
function language(lang){if(!locales.includes(lang))return;body.dataset.language=lang;document.documentElement.lang=lang;for(const button of document.querySelectorAll('[data-switch-language]'))button.setAttribute('aria-pressed',String(button.dataset.switchLanguage===lang));for(const option of document.querySelectorAll('option[data-zh]'))option.textContent=lang==='en'?option.dataset.en:option.dataset.zh;search.placeholder=lang==='en'?'Paper ID, title, author, DOI, method':'文献编号、题名、作者、DOI、方法';
for(const link of document.querySelectorAll('a[data-dpl-language-link]')){const params=new URLSearchParams(link.search);params.set('lang',lang);link.search=params.toString();}
try{localStorage.setItem('dpl-literature-review-language',lang);}catch{}filter();}
for(const button of document.querySelectorAll('[data-switch-language]'))button.addEventListener('click',()=>language(button.dataset.switchLanguage));search.addEventListener('input',filter);source.addEventListener('change',filter);status.addEventListener('change',filter);
const requested=new URLSearchParams(window.location.search).get('lang');
let initial='zh-CN';
try{const saved=localStorage.getItem('dpl-literature-review-language');if(locales.includes(saved))initial=saved;}catch{}
language(locales.includes(requested)?requested:initial);
})();
'''


def _option(value: str, labels: tuple[str, str]) -> str:
    zh, en = labels
    return f'<option value="{escape(value, quote=True)}" data-zh="{escape(zh, quote=True)}" data-en="{escape(en, quote=True)}">{escape(zh)}</option>'


def _reading_status(reading: Mapping[str, Any] | None) -> str:
    from .literature_reading_plan import reading_status_labels

    status, zh, en = reading_status_labels(reading)
    text = f'<p id="review-reading-status" data-reading-status="{status}">{_pair(zh, en)}</p>'
    issues = reading.get("issues") if reading else None
    if issues:
        rows = "".join(f'<li>{_pair(row["zh-CN"], row["en"])}</li>' for row in issues[:24])
        more = _pair("其余待核项见命令报告。", "See the command report for remaining items.") if len(issues) > 24 else ""
        text += f'<details><summary>{_pair("阅读待核项", "Reading checks still open")}</summary><ul>{rows}</ul>{more}</details>'
    return text


def _page(model: Mapping[str, Any], *, reading: Mapping[str, Any] | None = None) -> bytes:
    sources = sorted({source for row in model["items"] for source in row["source_types"]})
    source_options = _option("", ("全部来源", "All sources")) + "".join(_option(source, _LABELS.get(source, (source, source))) for source in sources)
    status_options = _option("", ("全部分析状态", "All analysis states")) + "".join(_option(state, _LABELS[state]) for state in ("available", "historical_reading", "verification_deferred", "abstract_only", "pending", "stale", "blocked"))
    included = [row for row in model["items"] if not review_row_excluded(row)]
    excluded = [row for row in model["items"] if review_row_excluded(row)]
    rows = "".join(_row_html(row) for row in included)
    headings = (("优先级", "Priority"), ("论文与初筛内容", "Paper and screening notes"), ("限定引用角色", "Citation role"), ("阅读证据状态", "Reading evidence"), ("引用权重", "Citation weight"), ("相关性", "Relevance"), ("期刊名称与权威性", "Journal and authority"))
    table = '<div class="table-scroll" role="region" tabindex="0" aria-label="Literature review table"><table id="literature-review-table"><thead><tr>' + "".join(f'<th scope="col">{_pair(*label)}</th>' for label in headings) + '</tr></thead><tbody>' + rows + '</tbody></table></div>'
    exceptions = '<section id="excluded-literature"><h2>' + _pair("不准入文献与理由", "Excluded papers and reasons") + '</h2>'
    exceptions += '<p>' + _pair("仅列明确排除的条目；暂缓或尚未判断不等于排除，主表保留也不代表正式准入。", "Only explicit exclusions appear here. Deferred or unassessed papers are not exclusions; presence in the main table is not formal admission.") + '</p>'
    for row in excluded:
        exceptions += f'<article id="{escape(row["anchor"])}" class="excluded-paper" data-search="{escape(" ".join(row["aliases"]), quote=True)}" data-sources="{escape("|".join(row["source_types"]), quote=True)}" data-status="{escape(row["states"]["analysis"])}"><h3>{escape(str(row.get("display_id") or row["work_id"]))} · {escape(row["title"])}</h3>{_admission_html(row)}{_recovered_reading_html(row, include_fields=False)}{_pdf_links(row)}</article>'
    if not excluded:
        exceptions += '<p>' + _pair("本轮没有明确不准入的条目。", "No explicit exclusions in this review.") + '</p>'
    exceptions += '</section>'
    page = f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="draftpaper-snapshot-hash" content="{escape(str(model['input_binding'].get('snapshot_hash') or ''), quote=True)}"><title>文献审阅 / Literature Review</title><style>{_CSS}</style></head><body data-language="zh-CN"><main>
<div class="topline"><p>Draftpaper-loop · {_pair("独立文献审阅", "Independent Literature Review")}</p><div class="languages" role="group" aria-label="Language"><button type="button" data-switch-language="zh-CN" aria-pressed="true">中文</button><button type="button" data-switch-language="en" aria-pressed="false">English</button></div></div>
<h1>{_pair("文献审阅工作台", "Literature Review Workbench")}</h1><section class="overview"><h2>{_pair("本轮文献概况", "This literature review")}</h2>{_reading_status(reading)}<p>{_text(model['summary'])}</p></section>
<form class="toolbar" onsubmit="return false"><label>{_pair("搜索文献", "Search papers")}<input id="review-search" type="search" maxlength="300" placeholder="题名、作者、DOI、方法、项目用途"></label><label>{_pair("来源", "Source")}<select id="source-filter">{source_options}</select></label><label>{_pair("分析状态", "Analysis state")}<select id="status-filter">{status_options}</select></label></form>
<p role="status" aria-live="polite"><span id="visible-count">{len(model['items'])}</span> {_pair("篇可见文献（含下方排除区）", "visible papers (including exclusions below)")}</p><p class="empty" id="empty-filter" hidden>{_pair("没有符合当前筛选的文献。", "No papers match the current filters.")}</p>
{table}{exceptions}<footer><a href="../literature_summaries/index.html" data-dpl-language-link>{_pair("详细文献核查索引", "Detailed literature audit index")}</a><details><summary>{_pair("本页输入绑定", "Page input binding")}</summary><pre>{escape(json.dumps(model['input_binding'], ensure_ascii=False, indent=2))}</pre></details></footer>
</main><script>{_JS}</script></body></html>'''.encode("utf-8")
    digest = hashlib.sha256(page).hexdigest()
    return f'<!-- dpl.literature_review.v1 {model["generation"]} sha256:{digest} -->\n'.encode("ascii") + page


def _check_owned(directory: Path) -> dict[str, Any] | None:
    paths = (directory / "index.html", directory / "model.json")
    if any(path.is_symlink() for path in (directory, *paths)):
        raise ValueError("Unsafe literature review output path")
    if not any(path.exists() for path in paths):
        if directory.is_dir() and any(directory.iterdir()):
            raise ValueError("Unmanaged literature review directory requires migration")
        return None
    try:
        previous = json.loads(paths[1].read_text(encoding="utf-8"))
        header, body = paths[0].read_bytes().split(b"\n", 1)
    except (OSError, ValueError) as exc:
        raise ValueError("Unmanaged or incomplete review page; explicit migration is required") from exc
    if not isinstance(previous, dict) or previous.get("schema_version") != REVIEW_SCHEMA or previous.get("generation") != model_fingerprint(previous):
        raise ValueError("Modified literature review model conflicts with the managed projection")
    expected = f'<!-- dpl.literature_review.v1 {previous["generation"]} sha256:{hashlib.sha256(body).hexdigest()} -->'.encode("ascii")
    if header != expected:
        raise ValueError("Modified literature review page conflicts with the managed projection; migrate explicitly")
    return previous


def review_rollback_display(relative: str) -> bool:
    return relative in {
        "references/review/model.json", "references/review/index.html",
        "references/literature_review_notes.md", "references/literature_review_notes.html",
    } or relative.startswith("references/literature_summaries/") and relative.endswith(".html")


def review_redaction_overrides(root: Path, backups: Mapping[str, Path], affected: set[str]) -> dict[str, bytes]:
    """Do not restore previously published prose that is already restricted."""
    from .literature_html import _generated_summary_html
    from .literature_read_policy import body_read_restrictions
    from .literature_repository import project_registry_items
    from .literature_sources import _read_registry
    from .literature_transactions import _sha, committed_literature_artifact_hashes

    sources = {source["source_id"]: source for source in _read_registry(root)["sources"]}
    revoked = {item["work_id"] for item in project_registry_items(root)
               if item["work_id"] in affected and body_read_restrictions(item, sources)}
    if not revoked:
        return {}
    model_path = "references/review/model.json"
    model = json.loads(backups[model_path].read_text(encoding="utf-8"))
    for row in model["items"]:
        if row["work_id"] not in revoked:
            continue
        row.update({
            "content": {}, "historical_notes": {}, "recovered_reading": {}, "admission_assessment": {},
            "abstract": {}, "admission_reason": {}, "admission_suggestion": "", "citation_role": {},
            "evidence": [], "pdf_links": [], "analysis_fields": {}, "summary_basis": "restricted",
            "pending_actions": [{"zh-CN": "来源已撤权，暂停展示正文。", "en": "Source permission was withdrawn; body content is hidden."}],
        })
        row["states"].update(analysis="blocked", parse="restricted")
    counts = Counter(row["states"]["analysis"] for row in model["items"])
    model["counts"].update(analysis_available=counts["available"], restricted=counts["blocked"],
                           analysis_verification_deferred=counts["verification_deferred"],
                           analysis_historical_reading=counts["historical_reading"],
                           analysis_pending=len(model["items"]) - sum(counts[state] for state in
                               ("available", "blocked", "verification_deferred", "historical_reading")))
    zh = "本轮更新未发布；上版仍有权阅读的内容保留。已撤权条目的正文已隐藏，请修复发布问题后重建详细阅读页。"
    en = "The update did not publish. Permitted content from the previous review remains. Withdrawn content is hidden; rebuild the detailed reading pages after resolving the publication error."
    model["summary"] = {"zh-CN": zh, "en": en}
    reading = model.get("reading")
    if isinstance(reading, dict):
        from .literature_review_publication import _entry

        reading.update(status="reading_coverage_blocked", checked_count=0, works=[],
                       issues=[_entry(work, "analysis", "body_permission_changed") for work in sorted(revoked)])
    else:
        reading = None
    model["generation"] = model_fingerprint(model)
    safe = {model_path: (json.dumps(model, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
            "references/review/index.html": _page(model, reading=reading)}
    owned = committed_literature_artifact_hashes(root)
    for relative, backup in backups.items():
        if relative in safe or relative not in owned or _sha(backup) != owned[relative]:
            continue
        with backup.open("rb") as handle:
            head = handle.read(4096)
        if relative.endswith(".html") and (b'<meta name="draftpaper-snapshot-hash"' in head
                or relative.startswith("references/literature_summaries/") and _generated_summary_html(backup)):
            safe[relative] = (f'<!doctype html><meta charset="utf-8"><title>Literature review paused</title>'
                              f'<p lang="zh-CN">{zh}</p><p lang="en">{en}</p>').encode("utf-8")
        elif relative == "references/literature_review_notes.md" and b"Snapshot hash:" in head:
            safe[relative] = f"# Literature Review Notes\n\n{zh}\n\n{en}\n".encode("utf-8")
    return safe


def render_literature_review(
    references_dir: Path,
    model: Mapping[str, Any],
    *,
    allow_migration: bool = False,
    source_items: Sequence[Mapping[str, Any]] | None = None,
    stored_items: Sequence[Mapping[str, Any]] = (),
    translations: Mapping[str, Any] | None = None,
    publication_report: dict[str, Any] | None = None,
    reading_plan: ReadingPlanRequest | None = None,
    record_reading_plan: bool = False,
) -> list[str]:
    if model.get("schema_version") != REVIEW_SCHEMA or model.get("generation") != model_fingerprint(model):
        raise ValueError("Invalid literature review model contract")
    directory = references_dir / "review"
    if not directory.resolve().is_relative_to(references_dir.resolve()):
        raise ValueError("Unsafe literature review directory")
    if any(path.is_symlink() for path in (directory, directory / "index.html", directory / "model.json")):
        raise ValueError("Unsafe literature review output path")
    try:
        previous = _check_owned(directory)
    except ValueError:
        if not allow_migration:
            raise
        previous = None
    expected = None
    allowances = []
    if source_items is not None:
        rows = [_row(item) for item in source_items]
        if translations:
            from .literature_review_localization import apply_display_translations

            rows = apply_display_translations({"project_id": model.get("project_id"), "items": rows}, translations)["items"]
        expected = {row["work_id"]: row for row in rows}
        if len(expected) != len(rows):
            raise ValueError("Duplicate source work identity in review publication")
        allowances = source_review_allowances(previous, expected, source_items, translations, stored_items=stored_items)
        from .literature_transactions import register_review_redaction_on_rollback

        register_review_redaction_on_rollback(references_dir.parent, {
            change["work_id"] for change in allowances if change["reason"] == "body_permission_changed"
        })
    report = validate_review_content_continuity(previous, model, allowed_changes=allowances, expected_rows=expected)
    if report["issues"]:
        raise ReviewPublicationError(report)
    from .literature_reading_plan import READING_BATCH_PATH, check_reading_batch

    reading, batch = check_reading_batch(
        references_dir.parent, str(model.get("project_id") or ""), reading_plan,
        record_incomplete=record_reading_plan, rows=expected, source_items=source_items,
    )
    if reading is not None and reading["issues"]:
        if reading_plan is not None and not record_reading_plan:
            raise ReviewPublicationError({**report, "status": reading["status"], "issues": reading["issues"], "reading": reading})
        report["status"] = reading["status"]
    report["reading"] = reading or {"status": "browse_preview"}
    rendered = {key: value for key, value in model.items() if key != "reading"}
    if reading is not None:
        rendered["reading"] = reading
    rendered["generation"] = model_fingerprint(rendered)
    page = _page(rendered, reading=reading)
    directory.mkdir(parents=True, exist_ok=True)
    atomic_write_json(directory / "model.json", rendered)
    atomic_write_bytes(directory / "index.html", page)
    outputs = ["references/review/model.json", "references/review/index.html"]
    if batch is not None:
        atomic_write_json(references_dir.parent / READING_BATCH_PATH, batch)
        outputs.append(READING_BATCH_PATH)
    if publication_report is not None:
        publication_report.update(report)
    return outputs
