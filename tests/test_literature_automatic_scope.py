import json

import pytest

from draftpaper_cli import literature_search as search
from draftpaper_cli.cli_output import compact_payload
from draftpaper_cli.literature_default_plan import derive_literature_plan
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.project_state import load_project


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _forbid_provider(*_args, **_kwargs):
    pytest.fail("No provider may run while planning an offline or unresolved scope")


def _mock_discovery(monkeypatch):
    calls = []

    def metadata(query, *, limit, grouped=False, **_kwargs):
        calls.append((query, grouped))
        return []

    monkeypatch.setattr(search, "search_free_literature", metadata)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    return calls


def _blueprint(root, **overrides):
    metadata = load_project(root).metadata
    path = root / "research_plan/research_blueprint.json"
    path.write_text(json.dumps({
        "status": "written", "project_id": metadata["project_id"], "idea": metadata["idea"],
        "research_objective": {
            "working_title": "Monitoring estuary sediment using remote sensing",
            "methodological_hypothesis": "Remote sensing supports spatial monitoring.",
            "private_notes": "DO NOT SEND private-baseline-value",
        },
        **overrides,
    }), encoding="utf-8")
    return path


def test_new_project_uses_grouped_queries_without_manual_plan_or_confirmation(tmp_path, monkeypatch):
    root = create_project(
        root=tmp_path, idea="Mapping estuary water quality using remote sensing", field="coastal science",
    ).path
    calls = _mock_discovery(monkeypatch)
    result = search.search_literature_for_project(root, fetch_policy_mode="resolve_only",
                                                  enrich_code_sources=False)
    plan = result["literature_plan"]
    assert plan["status"] == "ready" and plan["source"] == "idea"
    active = _read(root / "references/query_contract.json")["research_queries"]
    assert {row["purpose"] for row in active} == {"primary_evidence", "method_background"}
    assert calls == [(row["query"], True) for row in active]
    primary = next(row for row in active if row["purpose"] == "primary_evidence")
    assert primary["evidence_anchor_groups"] and "estuary" in primary["query"].lower()
    assert not any("remote sensing" in group for group in primary["anchors"])
    assert compact_payload(result)["literature_plan"]["status"] == "ready"


def test_matching_blueprint_resolves_vague_idea_without_sending_internal_fields(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="An exploratory study", field="coastal science").path
    path = _blueprint(root)
    original = path.read_bytes()
    calls = _mock_discovery(monkeypatch)
    result = search.search_literature_for_project(root, include_online=True, fetch_policy_mode="resolve_only",
                                                  enrich_code_sources=False)
    assert result["literature_plan"]["source"] == "research_blueprint"
    assert result["literature_plan"]["status"] == "ready"
    assert calls and all("private-baseline-value" not in query and grouped for query, grouped in calls)
    assert any("estuary" in query for query, _ in calls)
    assert path.read_bytes() == original


def test_current_blueprint_title_is_used_before_a_broader_idea(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Monitoring coastal waters", field="coastal science").path
    _blueprint(root)
    _mock_discovery(monkeypatch)
    result = search.search_literature_for_project(root, fetch_policy_mode="off", enrich_code_sources=False)
    assert result["literature_plan"]["source"] == "research_blueprint"
    assert result["literature_plan"]["queries"][0]["query"] == "estuary sediment monitoring"


def test_chinese_method_first_title_does_not_guess_an_english_subject(tmp_path):
    plan = derive_literature_plan(tmp_path, {"idea": "基于遥感的河口水质监测"})
    assert plan["status"] == "ready"
    assert [row["query"] for row in plan["queries"]] == ["河口水质 监测", "遥感 监测"]


def test_short_chinese_title_executes_primary_without_inventing_a_method(tmp_path):
    plan = derive_literature_plan(tmp_path, {"idea": "城市内涝预警"})
    assert plan["status"] == "partial" and plan["missing"] == ["method_background"]
    assert [row["query"] for row in plan["queries"]] == ["城市内涝 预警"]


def test_stale_objective_cannot_supply_terms_from_old_blueprint(tmp_path):
    root = create_project(root=tmp_path, idea="An exploratory study", field="coastal science").path
    _blueprint(root)
    metadata = {**load_project(root).metadata, "research_objective": {
        "working_title": "Monitoring estuary salinity",
    }}
    plan = derive_literature_plan(root, metadata)
    assert plan["source"] == "research_objective" and plan["status"] == "partial"
    assert [row["query"] for row in plan["queries"]] == ["estuary salinity monitoring"]


@pytest.mark.parametrize("blueprint", ["missing", "other-project", "outdated-idea"])
def test_unresolved_scope_blocks_default_provider_instead_of_using_broad_fallback(tmp_path, monkeypatch, blueprint):
    root = create_project(root=tmp_path, idea="A study", field="science").path
    if blueprint == "other-project":
        _blueprint(root, project_id="not-this-project")
    elif blueprint == "outdated-idea":
        _blueprint(root, idea="Earlier research scope")
    monkeypatch.setattr(search, "search_free_literature", _forbid_provider)
    monkeypatch.setattr(search, "search_provider_router", _forbid_provider)
    prior = (root / "project.json").read_bytes()
    result = search.search_literature_for_project(root, include_online=True, enrich_code_sources=False)
    assert result["status"] == "scope_review_required"
    scope = compact_payload(result)["literature_plan"]
    assert scope["status"] == "scope_review_required" and scope["clarification_zh"]
    assert (root / "project.json").read_bytes() == prior
    assert not (root / "references/literature_provider_report.json").exists()


def test_local_only_exposes_the_plan_without_running_or_adopting_online_results(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Monitoring estuary sediment using remote sensing",
                          field="coastal science").path
    monkeypatch.setattr(search, "search_free_literature", _forbid_provider)
    monkeypatch.setattr(search, "search_provider_router", _forbid_provider)
    result = search.search_literature_for_project(root, include_online=False, fetch_policy_mode="off",
                                                  enrich_code_sources=False)
    assert result["literature_plan"]["status"] == "ready"
    contract = _read(root / "references/query_contract.json")
    assert contract["literature_plan"]["queries"] and "research_queries" not in contract
    assert _read(root / "references/literature_provider_report.json")["query_count"] == 0


def test_missing_method_does_not_ask_to_reconfirm_clear_primary_scope(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Monitoring estuary sediment", field="coastal science").path
    calls = _mock_discovery(monkeypatch)
    result = search.search_literature_for_project(root, include_online=True, fetch_policy_mode="resolve_only",
                                                  enrich_code_sources=False)
    plan = result["literature_plan"]
    assert plan["status"] == "partial" and plan["missing"] == ["method_background"]
    assert len(calls) == 1 and calls[0][1] is True
    assert {row["purpose"] for row in plan["queries"]} == {"primary_evidence"}


def test_unclear_online_scope_does_not_drop_explicit_local_import(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="A study", field="science").path
    manual = tmp_path / "manual.json"
    manual.write_text(json.dumps([{"title": "A locally supplied reference", "doi": "10.1000/local", "year": "2025"}]),
                      encoding="utf-8")
    monkeypatch.setattr(search, "search_free_literature", _forbid_provider)
    monkeypatch.setattr(search, "search_provider_router", _forbid_provider)
    result = search.search_literature_for_project(
        root, from_json=manual, include_online=True, fetch_policy_mode="off", enrich_code_sources=False,
    )
    assert result["status"] == "written" and result["item_count"] == 1
    assert result["literature_plan"]["status"] == "scope_review_required"
    assert _read(root / "references/literature_provider_report.json")["query_count"] == 0


@pytest.mark.parametrize("offline", [False, True])
def test_zotero_supplement_reuses_scope_and_does_not_override_offline(tmp_path, monkeypatch, offline):
    root = create_project(
        root=tmp_path, idea="Mapping estuary water quality using remote sensing", field="coastal science",
    ).path
    calls = _mock_discovery(monkeypatch)
    monkeypatch.setattr(search, "fetch_zotero_collection_items",
                        lambda *_args, **_kwargs: ([], {"status": "loaded", "usable_item_count": 0}))
    result = search.search_literature_for_project(
        root, zotero_collection="test", include_online=False if offline else None,
        fetch_policy_mode="off", enrich_code_sources=False,
    )
    assert result["literature_plan"]["status"] == "ready"
    assert calls == ([] if offline else [(row["query"], True) for row in result["literature_plan"]["queries"]])
