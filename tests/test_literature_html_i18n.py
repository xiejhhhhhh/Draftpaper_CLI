from __future__ import annotations

import json

from draftpaper_cli.literature_merge import rebuild_literature_index
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs
from draftpaper_cli.references import _merge_reference_fields


def test_core_literature_html_has_offline_bilingual_switch_and_shared_values(tmp_path) -> None:
    project = create_project(root=tmp_path / "projects", idea="Bilingual literature", field="science").path
    write_reference_outputs(
        project,
        [{
            "title": "A bilingual source",
            "authors": ["A. Author"],
            "year": "2024",
            "doi": "10.1000/bilingual",
            "abstract": "A source with a stable numeric score and local evidence.",
            "publication": "Test Journal",
            "citation_count": 10,
            "source": "openalex",
            "screening_summary": {
                "read_status": "PDF screening, not confirmed teaching",
                "data_used": "Verified screening data marker",
                "methods": "Support vector regression & random forest.",
                "research_question": "遥感数据如何用于验证？",
                "limitations": {"en": "Only the original plots were evaluated.", "zh-CN": "只评估原始小区。"},
            },
        }],
        query="Bilingual literature",
    )
    result = rebuild_literature_index(project)
    index = (project / "references" / "literature_summaries" / "index.html").read_text(encoding="utf-8")
    details = [path for path in (project / "references" / "literature_summaries").glob("*.html") if path.name != "index.html"]
    detail = details[0].read_text(encoding="utf-8")
    workbench = (project / "references" / "review" / "index.html").read_text(encoding="utf-8")

    assert result["status"] == "rebuilt"
    assert "中文" in index and "English" in index
    assert "data-i18n=\"citation_weight\"" in index
    assert "DPL_LOCALES" in index
    assert "localStorage" in index
    assert "中文" in detail and "English" in detail
    assert "10.1000/bilingual" in detail
    assert "Test Journal ·" in index
    assert "Test Journal ·" in detail
    assert "Verified screening data marker" in detail
    assert 'data-original-language="en" lang="en"' in detail and 'data-original-language="zh-CN" lang="zh-CN"' in detail
    assert 'data-original-language="en" lang="en"' in workbench
    assert "Support vector regression &amp; random forest." in detail
    assert 'data-dpl-zh="Support vector regression' not in detail
    assert 'data-i18n="original_text"' in detail
    assert 'data-dpl-zh="只评估原始小区。"' in detail
    assert 'href="../literature_summaries/index.html" data-dpl-language-link' in workbench
    assert f'href="{details[0].name}" data-dpl-language-link' in index
    assert 'href="index.html" data-dpl-language-link' in detail
    assert 'href="https://doi.org/10.1000/bilingual" data-dpl-language-link' not in detail
    assert json.loads((project / "references" / "literature_items.json").read_text(encoding="utf-8"))[0]["work_id"] == "doi:10.1000/bilingual"


def test_detail_shows_distinct_legacy_notes_as_closed_reading_history():
    from draftpaper_cli.literature_html import LOCALES, _detail_html

    item = {
        "title": "Historical reading example",
        "screening_summary": {"research_question": "Current question marker"},
        "legacy_review_notes": {"fields": {
            "research_question": {"en": "Current question marker", "zh-CN": "原有的不同问题。"},
            "methods": "Saved historical method marker",
            "limitations": {"en": "Earlier scope", "zh-CN": "旧范围"},
        }},
    }
    page = _detail_html(item, "test.html", LOCALES, {})
    assert '<details class="historical-notes">' in page
    archived = page.split('<details class="historical-notes">', 1)[1].split("</details>", 1)[0]
    assert 'data-i18n="historical_analysis"' in archived
    assert "原有的不同问题。" in archived
    assert "Current question marker" not in archived
    assert "Saved historical method marker" in archived
    assert 'data-original-language="en" lang="en"' in archived
    assert 'data-dpl-zh="旧范围"' in archived


def test_detail_does_not_expose_legacy_notes_for_restricted_records():
    from draftpaper_cli.literature_html import LOCALES, _detail_html

    item = {"title": "Restricted item", "legacy_review_notes": {
        "fields": {"methods": "Restricted historical content marker"},
    }}
    for restrictions in ({"current_project_use": "retain_only"}, {"evidence_access": "metadata_only"},
                         {"candidate_state": "quarantined"}, {"candidate_state": "excluded"}):
        page = _detail_html({**item, **restrictions}, "test.html", LOCALES, {})
        assert '<details class="historical-notes">' not in page
        assert "Restricted historical content marker" not in page


def test_scored_import_replaces_not_evaluated_status(tmp_path):
    project = create_project(root=tmp_path / "projects", idea="potato blight", field="agriculture").path
    item = {"title": "Potato blight", "doi": "10.1000/score", "publication": "Test Journal",
            "authors": ["A. Author"], "year": "2024", "abstract": "Potato blight detection study.",
            "reference_origin": "manual"}
    write_reference_outputs(project, [item], query="potato blight")
    initial = json.loads((project / "references/literature_items.json").read_text(encoding="utf-8"))[0]
    assert initial["citation_weight"] is None
    assert initial["score_status"]["citation_weight"] == "not_evaluated"
    scored = dict(item, citation_weight=0.7, relevance_score=0.9, journal_score=0.45,
                  score_status={"citation_weight": "computed", "relevance_score": "computed", "journal_score": "computed"})
    write_reference_outputs(project, [scored], query="potato blight")
    result = json.loads((project / "references/literature_items.json").read_text(encoding="utf-8"))[0]
    assert result["score_status"]["citation_weight"] == "computed"


def test_import_promotes_existing_unscored_numeric_value():
    target = {"citation_weight": 0.355, "score_status": {"citation_weight": "not_evaluated"}}
    source = {"citation_weight": 0.355, "score_status": {"citation_weight": "computed"}}
    _merge_reference_fields(target, source)
    assert target["score_status"]["citation_weight"] == "computed"
