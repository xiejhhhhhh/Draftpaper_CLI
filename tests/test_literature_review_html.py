import json
from html.parser import HTMLParser

import pytest


def _model():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    return build_review_model_from_snapshot({"schema_version": "dpl.shared_literature_snapshot.v1", "project_id": "bilingual", "scope": "candidates", "status": "available", "items": [{"work_id": "one", "title": "Long title <script>ATTACK</script>", "url": "javascript:alert(1)", "source_type": "zotero", "screening_summary": {"research_question": {"zh-CN": "真实研究问题", "en": "Actual research question"}, "methods": "</script><script>ATTACK</script>"}, "evidence_passages": [{"text": "Original evidence marker", "page": 3}], "journal_score": None}]})


def test_bilingual_review_is_independent_offline_and_safe(tmp_path):
    from draftpaper_cli.literature_review_html import render_literature_review

    references = tmp_path / "references"
    references.mkdir()
    model = _model()
    outputs = render_literature_review(references, model)
    page = references / "review/index.html"
    html = page.read_text(encoding="utf-8")
    assert set(outputs) == {"references/review/index.html", "references/review/model.json"}
    assert 'data-lang="zh-CN"' in html and 'data-lang="en"' in html
    assert "真实研究问题" in html and "Actual research question" in html
    assert "Original evidence marker" in html
    assert 'id="review-search"' in html and 'id="source-filter"' in html and 'id="status-filter"' in html
    assert "<details" in html and 'name="viewport"' in html
    assert "<iframe" not in html and "fetch(" not in html and "http-equiv=\"refresh\"" not in html
    assert 'href="javascript:' not in html and "<script>ATTACK</script>" not in html
    assert "sha256:" not in model["summary"]["zh-CN"]
    assert json.loads((references / "review/model.json").read_text(encoding="utf-8")) == model


def test_hand_edited_managed_page_requires_explicit_migration(tmp_path):
    from draftpaper_cli.literature_review_html import render_literature_review

    references = tmp_path / "references"
    references.mkdir()
    model = _model()
    render_literature_review(references, model)
    page = references / "review/index.html"
    page.write_text(page.read_text(encoding="utf-8") + "USER NOTE", encoding="utf-8")
    with pytest.raises(ValueError, match="[Cc]onflict|[Mm]odified|[Mm]igration"):
        render_literature_review(references, model)
    assert "USER NOTE" in page.read_text(encoding="utf-8")


class _ReviewStructure(HTMLParser):
    def __init__(self):
        super().__init__()
        self.details = []
        self.rows = []
        self.tables = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "details":
            self.details.append(attributes)
        elif tag == "tr":
            self.rows.append(attributes)
        elif tag == "table":
            self.tables.append(attributes)


def test_review_restores_compact_table_with_visible_ids_metrics_and_closed_reading(tmp_path):
    from draftpaper_cli.literature_review_html import render_literature_review
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot({"schema_version": "dpl.shared_literature_snapshot.v1",
        "status": "available", "items": [{"work_id": "one", "bibtex_key": "ncl001", "title": "A study",
        "publication": "Example Journal", "screening_reading_order": 1,
        "screening_summary": {"methods": {"zh-CN": "使用冻结特征和线性分类器", "en": "Frozen features and a linear classifier"}},
        "journal_metrics": {"jcr_quartile": "Q1", "impact_factor": 4.3, "year": None, "provider": "Example metrics"}}]})
    render_literature_review(tmp_path, model)
    html = (tmp_path / "review/index.html").read_text(encoding="utf-8")
    parsed = _ReviewStructure()
    parsed.feed(html)
    assert any(table.get("id") == "literature-review-table" for table in parsed.tables)
    assert any(row.get("class") == "paper" for row in parsed.rows)
    assert not any("open" in details for details in parsed.details)
    assert 'class="citation-key">ncl001</' in html
    assert "Example Journal" in html and "JCR Q1" in html and "IF 4.3" in html
    assert "指标年份未提供" in html
    assert "使用冻结特征和线性分类器" in html
    assert "article.paper" not in html and "tr.paper" in html


def test_untranslated_english_is_labelled_instead_of_disguised_as_chinese(tmp_path):
    from draftpaper_cli.literature_review_html import render_literature_review

    render_literature_review(tmp_path, _model())
    html = (tmp_path / "review/index.html").read_text(encoding="utf-8")
    assert 'data-original-language="en"' in html
    assert "中文解读待补充；切换 English" not in html
    assert 'lang="en"' in html


def test_history_folds_and_shows_only_new_text_for_the_same_field(tmp_path):
    from draftpaper_cli.literature_review_html import render_literature_review
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    source = "sha256:" + "a" * 64
    repeated = "测量单位为地块，不是图像。"
    distinct = "Earlier notes did not establish the sampling unit."
    model = build_review_model_from_snapshot({"schema_version": "dpl.shared_literature_snapshot.v1",
        "status": "available", "items": [{"work_id": "one", "title": "A study",
            "screening_summary": {"methods": {"zh-CN": repeated, "en": "Plots, not images, are the measurement units."}},
            "legacy_review_notes": {"source_sha256": source, "fields": {"methods": {"zh-CN": repeated, "en": distinct}}}}]})
    render_literature_review(tmp_path, model)
    page = (tmp_path / "review/index.html").read_text(encoding="utf-8")
    parser = _ReviewStructure()
    parser.feed(page)
    assert page.count(repeated) == 1 and page.count(distinct) == 1
    assert any(detail.get("class") == "historical-notes" and "open" not in detail for detail in parser.details)
    assert source in page
    assert model["items"][0]["historical_notes"]["fields"]["methods"]["zh-CN"] == repeated


class _VisibleCells(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cells = []
        self.current = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        if tag == "td":
            self.current = []
        elif tag == "details":
            self.depth += 1

    def handle_endtag(self, tag):
        if tag == "td":
            self.cells.append(" ".join(self.current))
            self.current = None
        elif tag == "details":
            self.depth -= 1

    def handle_data(self, data):
        if self.current is not None and not self.depth:
            self.current.append(data)


def _admission_page(tmp_path, **fields):
    from draftpaper_cli.literature_review_html import render_literature_review, _admission_html
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot({"schema_version": "dpl.shared_literature_snapshot.v1",
        "status": "available", "items": [{"work_id": "screened", "title": "Screened study", **fields}]})
    render_literature_review(tmp_path, model)
    html = (tmp_path / "review/index.html").read_text(encoding="utf-8")
    cells = _VisibleCells()
    # Rationale formatting remains tested independently of the removed column.
    cells.feed("<td>" + _admission_html(model["items"][0]) + "</td>")
    assert 'class="admission-judgment"' not in html
    return html, cells.cells[0]


def test_admission_column_prioritizes_agent_judgment_not_repeat_human_admission(tmp_path):
    html, visible = _admission_page(tmp_path, screening_admission_suggestion="accept",
        screening_admission_reason={"zh-CN": "方法与当前问题直接相关，仅作方法背景。",
                                    "en": "Directly relevant to the method, for background only."})
    assert "建议准入" in visible and "方法与当前问题直接相关" in visible
    assert "尚未准入" not in visible
    assert "人工仅纠正" in html and "待 Agent" not in visible
    assert "请逐篇核对" not in html
    assert "尚未准入" in html  # The real receipt status is still available, collapsed.


def test_missing_judgment_returns_to_agent_not_per_paper_human_approval(tmp_path):
    html, visible = _admission_page(tmp_path, citation_weight=0.99, relevance_score=1)
    assert "待 Agent 完成初筛判断" in visible
    assert "建议准入" not in visible  # High scores cannot manufacture a judgment.
    assert "AI 先完成" in html


def test_legacy_free_text_judgment_is_visible_without_claiming_ai_provenance(tmp_path):
    _, visible = _admission_page(tmp_path, screening_admission_suggestion="仅作跨学科方法背景，不作性能对照")
    assert "仅作跨学科方法背景，不作性能对照" in visible
    assert "建议未记录" not in visible
    assert "AI 已核验" not in visible


def test_stale_analysis_keeps_judgment_but_assigns_reevaluation_to_agent(tmp_path):
    _, visible = _admission_page(tmp_path, screening_admission_suggestion="accept",
        basic_analysis_state="stale", screening_summary={"methods": "Old method"})
    assert "建议准入" in visible
    assert "待 Agent 复核" in visible


def test_admission_reason_is_escaped_and_not_exposed_for_restricted_work(tmp_path):
    html, _ = _admission_page(tmp_path / "public", screening_admission_suggestion="exclude",
        screening_admission_reason={"zh-CN": "<script>unsafe-reason</script>", "en": "Wrong discipline."})
    assert "&lt;script&gt;unsafe-reason&lt;/script&gt;" in html
    assert "<script>unsafe-reason</script>" not in html
    restricted, _ = _admission_page(tmp_path / "restricted", current_project_use="retain_only",
        screening_admission_reason="PRIVATE REASON", screening_admission_suggestion="PRIVATE SUGGESTION")
    assert "PRIVATE REASON" not in restricted
    assert "PRIVATE SUGGESTION" not in restricted


def test_recorded_decision_takes_precedence_over_an_older_screening_suggestion(tmp_path):
    _, visible = _admission_page(tmp_path, screening_admission_suggestion="accept",
        core_review_state={"admission": "deferred", "confirmation": "not_established", "deep_reading": "not_established"},
        admission_assessment={"decision": "deferred", "reason": "需先补足本项目的任务对照依据。",
            "source": "verified_core_receipt", "receipt_hash": "sha256:" + "a" * 64})
    assert "暂缓准入" in visible
    assert "需先补足本项目" in visible
    assert "建议准入" not in visible and "待 Agent 补充" not in visible


@pytest.mark.parametrize("state", ["metadata_only", "stale"])
def test_verified_decision_is_not_lost_when_rationale_is_unavailable(tmp_path, state):
    fields = {"evidence_access": "metadata_only"} if state == "metadata_only" else {
        "basic_analysis_state": "stale", "screening_summary": {"methods": "Prior analysis"}}
    _, visible = _admission_page(tmp_path, screening_admission_suggestion="accept",
        core_review_state={"admission": "deferred", "confirmation": "not_established", "deep_reading": "not_established"},
        **fields)
    assert "暂缓准入" in visible
    assert "建议准入" not in visible and "待 Agent" not in visible
