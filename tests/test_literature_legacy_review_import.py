import json

import pytest

from draftpaper_cli.literature_migration import _migration_items
from draftpaper_cli.literature_review_model import build_review_model_from_snapshot


def _legacy(tmp_path, *, key="ncl001", title="Synthetic observation study"):
    references = tmp_path / "references"
    references.mkdir()
    original = {"work_id": "doi:10.1000/synthetic", "bibtex_key": "ncl001", "title": "Synthetic observation study",
                "doi": "10.1000/synthetic", "publication": "Synthetic Journal", "reference_origin": "manual",
                "citation_weight": 0.3, "relevance_score": 0.4, "journal_score": 0.2,
                "score_provenance": {"policy": "current"}}
    (references / "literature_items.json").write_text(json.dumps([original]), encoding="utf-8")
    page = references / "old-review.html"
    page.write_text(f'''<table><thead><tr><th>优先级</th><th>论文与初筛内容</th><th>限定引用角色</th>
      <th>阅读证据状态</th><th>建议准入</th><th>引用权重</th><th>相关性</th><th>期刊名称与权威性</th></tr></thead>
      <tbody><tr><td>2</td><td><b>{key}</b><br>{title}<br><a href="https://doi.org/10.1000/synthetic">DOI</a>
      <details><summary>展开初筛</summary><h3>问题</h3><p>能否改善观测分类？</p><h3>方法</h3><p>比较冻结特征与线性分类器。</p>
      <h3>限制与待核查</h3><p>仅在单地区验证。</p></details></td><td>方法背景</td><td>历史人工初筛</td><td>accept</td>
      <td>0.9</td><td>0.8</td><td>Synthetic Journal<br>JCR Q1 | IF 4.3 | 期刊分数 0.910<br>Example metrics · 指标年份未提供</td>
      </tr></tbody></table>''', encoding="utf-8")
    return page, original


def test_explicit_legacy_review_migration_preserves_notes_without_promoting_scores_or_admission(tmp_path):
    page, original = _legacy(tmp_path)
    items, counts = _migration_items(tmp_path, page)
    assert counts["proposed_item_count"] == 1
    item = items[0]
    assert item["bibtex_key"] == "ncl001" and item["screening_reading_order"] == 2
    assert item["legacy_review_notes"]["fields"]["methods"]["zh-CN"] == "比较冻结特征与线性分类器。"
    assert item["legacy_review_notes"]["status"] == "pending_dependency_review"
    assert item["legacy_review_notes"]["source_sha256"].startswith("sha256:")
    assert item["journal_metrics"]["impact_factor"] == 4.3
    assert item["journal_metrics"]["year"] is None
    for field in ("citation_weight", "relevance_score", "journal_score"):
        assert item[field] == original[field]
    assert not item.get("user_confirmed") and "core_review_state" not in item
    model = build_review_model_from_snapshot({"schema_version": "dpl.shared_literature_snapshot.v1", "status": "available", "items": items})
    row = model["items"][0]
    assert row["historical_notes"]["fields"]["methods"]["zh-CN"] == "比较冻结特征与线性分类器。"
    assert row["states"]["confirmation"] == "not_established"
    assert row["states"]["analysis"] != "available"


@pytest.mark.parametrize("key,title", [("ncl001", "A different paper"), ("missing", "Synthetic observation study")])
def test_legacy_review_requires_existing_identity_and_matching_title(tmp_path, key, title):
    page, _ = _legacy(tmp_path, key=key, title=title)
    before = (tmp_path / "references/literature_items.json").read_bytes()
    with pytest.raises(ValueError, match="[Ii]dentity|[Tt]itle|[Mm]atch"):
        _migration_items(tmp_path, page)
    assert (tmp_path / "references/literature_items.json").read_bytes() == before


@pytest.mark.parametrize("restriction", ["retain_only", "metadata_only", "quarantined"])
def test_restricted_review_does_not_expose_historical_body_notes(restriction):
    from draftpaper_cli.literature_read_policy import BODY_FIELDS

    item = {"work_id": "one", "title": "Visible metadata", "legacy_review_notes": {
        "status": "pending_dependency_review", "fields": {"methods": {"zh-CN": "PRIVATE HISTORICAL BODY"}}}}
    item[{"retain_only": "current_project_use", "metadata_only": "evidence_access", "quarantined": "candidate_state"}[restriction]] = restriction
    model = build_review_model_from_snapshot({"schema_version": "dpl.shared_literature_snapshot.v1", "status": "available", "items": [item]})
    assert "PRIVATE HISTORICAL BODY" not in json.dumps(model)
    assert "legacy_review_notes" in BODY_FIELDS


def test_metadata_only_shared_policy_removes_historical_notes(tmp_path):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    item = {"work_id": "one", "evidence_access": "metadata_only", "legacy_review_notes": {
        "fields": {"methods": {"zh-CN": "PRIVATE BODY"}}}}
    apply_shared_read_policy(tmp_path, item, {})
    assert "PRIVATE BODY" not in json.dumps(item)


@pytest.mark.parametrize("policy", ["metadata_only", "retain_only", "quarantined"])
def test_shared_policy_hides_body_derived_screening_rationale(tmp_path, policy):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    item = {"work_id": "one", "screening_admission_reason": "PRIVATE EXTRACT IN RATIONALE",
            "screening_admission_suggestion": "PRIVATE EXTRACT IN A FREE-TEXT OPINION"}
    field = {"metadata_only": "evidence_access", "retain_only": "current_project_use", "quarantined": "candidate_state"}[policy]
    item[field] = policy
    apply_shared_read_policy(tmp_path, item, {})
    assert "PRIVATE EXTRACT" not in json.dumps(item)


@pytest.mark.parametrize("decision", ["accept", "exclude", "defer"])
def test_body_restriction_keeps_non_body_screening_decision_codes(tmp_path, decision):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    item = {"work_id": "one", "evidence_access": "metadata_only",
            "screening_admission_suggestion": decision, "screening_admission_reason": "PRIVATE EXTRACT"}
    apply_shared_read_policy(tmp_path, item, {})
    assert item.get("screening_admission_suggestion") == decision
    assert "PRIVATE EXTRACT" not in json.dumps(item)


def test_legacy_import_does_not_replace_current_analysis_and_is_repeatable(tmp_path):
    page, original = _legacy(tmp_path)
    original["screening_summary"] = {"methods": {"zh-CN": "当前有效方法说明"}}
    items_path = tmp_path / "references/literature_items.json"
    items_path.write_text(json.dumps([original]), encoding="utf-8")
    first, _ = _migration_items(tmp_path, page)
    items_path.write_text(json.dumps(first), encoding="utf-8")
    second, _ = _migration_items(tmp_path, page)
    assert second == first
    assert second[0]["screening_summary"] == original["screening_summary"]
