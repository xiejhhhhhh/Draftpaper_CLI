import json
import re

import pytest

from draftpaper_cli import literature_search
from draftpaper_cli.literature_query_contract import build_query_contract
from draftpaper_cli.literature_relevance import apply_relevance_gate
from draftpaper_cli.postfetch_relevance import assess_postfetch_candidate
from draftpaper_cli.project_scaffold import create_project


@pytest.mark.parametrize(("idea", "field", "english_terms"), [
    ("工业遗产步行可达性与老年居民公共空间使用", "城市规划与公共管理", set()),
    ("工业遗产步行可达性与老年居民公共空间使用 GIS", "城市规划与公共管理", {"gis"}),
])
def test_explicit_chinese_queries_preserve_subject_without_scaffold_or_repeats(tmp_path, monkeypatch, idea, field, english_terms):
    project = create_project(root=tmp_path, idea=idea, field=field).path
    calls = []

    def no_results(query, *, limit, **_kwargs):
        calls.append(query)
        return []

    monkeypatch.setattr(literature_search, "search_free_literature", no_results)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    result = literature_search.search_literature_for_project(
        project, query=idea, include_online=True, fetch_policy_mode="resolve_only", enrich_code_sources=False,
    )
    report = json.loads((project / "references/literature_provider_report.json").read_text(encoding="utf-8"))
    assert calls and report["query_count"] == len(calls) == len({query.casefold() for query in calls})
    assert result["item_count"] == 0
    assert all("工业遗产" in query and "老年居民" in query and query.count("工业遗产") == 1 for query in calls)
    assert {word.casefold() for query in calls for word in re.findall(r"[A-Za-z]+", query)} == english_terms


def test_default_english_queries_remove_placeholder_without_losing_subject_or_methods(tmp_path, monkeypatch):
    project = create_project(
        root=tmp_path, idea="Estuary sediment transport monitoring using remote sensing", field="coastal engineering",
    ).path
    calls = []

    def no_results(query, *, limit, **_kwargs):
        calls.append(query)
        return []

    monkeypatch.setattr(literature_search, "search_free_literature", no_results)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    literature_search.search_literature_for_project(project, include_online=True, fetch_policy_mode="resolve_only", enrich_code_sources=False)
    assert calls == ["Estuary sediment transport monitoring", "remote sensing monitoring"]
    assert not any("held-out validation" in query or "general academic journal" in query.casefold() for query in calls)


def _observation(doi_suffix, title, abstract):
    return {
        "doi": f"10.1000/{doi_suffix}", "title": title, "abstract": abstract,
        "authors": ["A. Researcher"], "year": "2025", "source": "crossref",
    }


def test_default_purpose_title_discovers_by_subject_and_keeps_method_only_noise_out(tmp_path, monkeypatch):
    project = create_project(root=tmp_path, idea="面向城市内涝提前预警的时序遥感观测", field="地理科学与遥感").path
    wanted = _observation("urban-flood", "基于遥感的城市内涝预警研究", "本研究评估了城市内涝早期预警中逐时遥感观测的适用性。")
    noise = _observation("remote-noise", "时序遥感观测与海表温度分布", "本文以地理遥感观测评估海表温度异常。")
    method = _observation("warning-method", "遥感提前预警方法", "本文提出一种遥感提前预警方法，并评估其误报率。")
    calls = []

    def find(query, *, limit, **_kwargs):
        calls.append(query)
        if query == "城市内涝 提前预警":
            return [wanted.copy(), method.copy(), noise.copy()]
        return [method.copy(), noise.copy()]

    monkeypatch.setattr(literature_search, "search_free_literature", find)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    literature_search.search_literature_for_project(project, include_online=True, fetch_policy_mode="resolve_only", enrich_code_sources=False)
    assert calls == ["城市内涝 提前预警", "遥感 提前预警", "时序 提前预警"]
    assert not any(re.search(r"[A-Za-z]", query) for query in calls)
    references = project / "references"
    papers = json.loads((references / "literature_items.json").read_text(encoding="utf-8"))
    assert {paper["doi"]: (paper["research_evidence_scope"], paper["citation_eligibility"]) for paper in papers} == {
        wanted["doi"]: ("primary_evidence", "eligible_for_declared_role"),
        method["doi"]: ("method_background", "context_only"),
    }
    prefetch = json.loads((references / "prefetch_relevance_report.json").read_text(encoding="utf-8"))
    assert any(row["title"] == noise["title"] and "research_scope_mismatch" in row["rejection_codes"] for row in prefetch["rejections"])
    fetch = json.loads((references / "paper_fetch_manifest.json").read_text(encoding="utf-8"))
    assert fetch["attempted_count"] == 0


def test_declared_english_subject_routes_by_query_language_and_rechecks_real_subject(tmp_path, monkeypatch):
    project = create_project(root=tmp_path, idea="面向滑坡（landslide）提前预警的时序遥感观测", field="地理科学与遥感").path
    routed = {}

    def route(query, *, limit, query_contract, **_kwargs):
        routed[query] = query_contract["languages"]
        return [], {}

    monkeypatch.setattr(literature_search, "search_free_literature", lambda query, *, limit, **_kwargs: [])
    monkeypatch.setattr(literature_search, "search_provider_router", route)
    monkeypatch.delenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", raising=False)
    literature_search.search_literature_for_project(project, include_online=True, fetch_policy_mode="resolve_only", enrich_code_sources=False)
    assert routed["滑坡 提前预警"] == ["zh-CN"]
    assert routed["landslide early warning"] == ["en"]

    contract = build_query_contract(project)
    correct = _observation("slope", "Landslide early warning by remote sensing", "Remote sensing measurements evaluated landslide risk.")
    context_only = _observation("hill", "滑坡历史档案分类", "使用统计学整理地理档案。")
    wrong = _observation("coastal", "Coastal early warning by remote sensing", "Remote sensing measurements evaluated coastal risk.")
    accepted, rejected = apply_relevance_gate([correct, context_only, wrong], contract)
    decisions = {row["doi"]: row["gate_state"] for row in [*accepted, *rejected]}
    assert decisions == {correct["doi"]: "accepted", context_only["doi"]: "review_required", wrong["doi"]: "rejected"}
    disputed = assess_postfetch_candidate({**wrong, "identity_resolution_status": "resolved_exact", "gate_state": "accepted"}, contract)
    assert disputed["postfetch_state"] == "rejected_topic_mismatch"
    assert "topic_subject_mismatch" in disputed["postfetch_relevance"]["reason_codes"]
    assert "default_topic_focus" not in build_query_contract(project, "explicit analyst query")


def test_default_focus_does_not_treat_project_notes_as_observed_topic(tmp_path):
    project = create_project(root=tmp_path, idea="面向河口盐度预测的遥感观测", field="地理科学与遥感").path
    contract = build_query_contract(project)
    other = _observation("weather", "海上气象预测中的遥感观测", "分析海上气象变化的遥感数据。")
    other["evidence_notes"] = "计划在项目中把这个方法用于河口盐度预测。"
    accepted, rejected = apply_relevance_gate([other], contract)
    assert not accepted
    assert "topic_subject_mismatch" in rejected[0]["rejection_codes"]
