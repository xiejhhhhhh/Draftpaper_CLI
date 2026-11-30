from __future__ import annotations

import io
import json
from urllib.error import HTTPError, URLError

import pytest

from draftpaper_cli import literature_providers as providers, literature_search as search
from draftpaper_cli.literature_relevance import apply_relevance_gate
from draftpaper_cli.literature_research_queries import (
    completed_scope_fields,
    fuse_research_observations,
    load_research_queries,
    provider_contract_for_query,
    schedule_identity_candidates,
    scoped_identity_verified,
)
from draftpaper_cli.paper_identity_resolution import resolve_literature_identities
from draftpaper_cli.postfetch_relevance import assess_postfetch_candidate
from draftpaper_cli.project_scaffold import create_project


METHOD = {
    "query_id": "grouped-monitoring",
    "group": "monitoring",
    "purpose": "method_background",
    "query": "longitudinal sensor monitoring irregular intervals with validation",
    "anchors": [["irregular sampling", "uneven intervals", "\u4e0d\u89c4\u5219\u91c7\u6837"], ["sensor monitoring", "observation quality"]],
}


def _paper(stub: str, **extra):
    return {
        "doi": f"10.1000/{stub}",
        "title": "Sensor monitoring with irregular sampling",
        "authors": ["Ada Author"],
        "year": "2024",
        "publication": "Measurement Methods",
        **extra,
    }


def test_grouped_openalex_uses_declared_concepts_instead_of_long_query(monkeypatch):
    recorded = []

    def metadata(url, *, params, **kwargs):
        recorded.append(params)
        return {"results": []}

    monkeypatch.setattr(providers, "_get_json", metadata)
    contract = provider_contract_for_query({"discipline_hypotheses": ["astronomy"], "languages": ["en"]}, METHOD)
    _, report = providers.search_provider_router(METHOD["query"], query_contract=contract, providers=["openalex"])
    assert recorded[0]["search.title_and_abstract"] == (
        '("irregular sampling" OR "uneven intervals") AND ("sensor monitoring" OR "observation quality")'
    )
    assert recorded[0]["sort"] == "cited_by_count:desc"
    assert "search" not in recorded[0] and len(recorded) == 1
    status = report["provider_status"][0]
    assert status["query_variant"] == "declared_concepts"
    assert status["status"] == "success_empty"


def test_primary_group_routes_agriculture_to_europe_pmc_without_routing_it_to_physics(monkeypatch):
    called = []
    for name in ("europe_pmc", "pubmed", "nasa_ads", "openalex"):
        monkeypatch.setitem(providers._PROVIDERS, name, lambda *a, provider=name, **k: called.append(provider) or [])
    query = {**METHOD, "purpose": "primary_evidence", "query": "agriculture crop hyperspectral field monitoring"}
    contract = provider_contract_for_query({"discipline_hypotheses": ["agriculture"], "languages": ["en"]}, query)
    _, report = providers.search_provider_router(query["query"], query_contract=contract)
    assert "europe_pmc" in called
    assert "openalex" in called
    assert "pubmed" not in called and "nasa_ads" not in called
    assert report["execution_plan"]["europe_pmc"] == "planned_primary"


def test_arxiv_metadata_keeps_feed_identifier_and_version_without_assigning_publisher_doi(monkeypatch):
    feed = b'''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
      <entry><id>https://arxiv.org/abs/2401.00001v2</id><title>Sensor monitoring</title>
      <author><name>Ada Author</name></author><published>2024-01-02</published>
      <summary>Method evaluated on uneven time intervals.</summary><arxiv:doi>10.1000/final</arxiv:doi></entry>
    </feed>'''
    monkeypatch.setattr(search.urllib.request, "urlopen", lambda *args, **kwargs: io.BytesIO(feed))
    item, = search.search_arxiv("sensor monitoring", limit=1)
    assert item["arxiv_id"] == "2401.00001"
    assert item["arxiv_version"] == "v2"
    assert item["doi"] == ""
    assert item["work_id"] == "arxiv_id:2401.00001"


def test_grouped_discovery_audits_all_provider_ranks_and_recovers_matching_metadata(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Coverage across irregular sensor readings", field="computer science").path
    plan = root / "research-queries.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")

    noise = [
        _paper(f"noisy-{index}", title=f"Longitudinal sensor monitoring irregular intervals with validation: lecture {index}")
        for index in range(10)
    ]
    good_body = "Our method evaluates sensor monitoring and the handling of irregular sampling over repeated observations."
    monkeypatch.setattr(search, "search_semantic_scholar", lambda *a, **k: noise)
    monkeypatch.setattr(search, "search_arxiv", lambda *a, **k: [])
    monkeypatch.setattr(search, "search_serpapi", lambda *a, **k: [])
    monkeypatch.setattr(search, "search_crossref", lambda *a, **k: [
        _paper("method-source"), _paper("conflict"), _paper("component", document_type="component", abstract=good_body),
    ])
    monkeypatch.setitem(providers._PROVIDERS, "openalex", lambda *a, **k: [
        _paper("method-source", abstract=good_body),
        _paper("conflict", title="Range expansion of coastal plants", abstract="An ecological field survey."),
    ])
    monkeypatch.setitem(providers._PROVIDERS, "dblp", lambda *a, **k: [])
    monkeypatch.setitem(providers._PROVIDERS, "datacite", lambda *a, **k: [])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)

    search.search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                         fetch_policy_mode="resolve_only", enrich_code_sources=False)
    refs = root / "references"
    report = json.loads((refs / "literature_provider_report.json").read_text(encoding="utf-8"))
    query = report["queries"][0]
    by_source = {row["provider"]: row.get("ranked_work_ids", []) for row in query["providers"]}
    assert by_source["crossref"] == ["doi:10.1000/method-source", "doi:10.1000/conflict", "doi:10.1000/component"]
    assert by_source["openalex"] == ["doi:10.1000/method-source", "doi:10.1000/conflict"]
    assert len(query["candidate_work_ids"]) == 13
    items = json.loads((refs / "literature_items.json").read_text(encoding="utf-8"))
    main = next(item for item in items if item["doi"] == "10.1000/method-source")
    assert main["abstract"] == good_body
    assert {entry["provider"] for entry in main["source_records"]} == {"crossref", "openalex"}
    assert main["postfetch_state"] == "accepted_context_only"
    assert set(item["doi"] for item in items).isdisjoint({"10.1000/conflict", "10.1000/component"})
    rejects = json.loads((refs / "quarantined_literature_candidates.json").read_text(encoding="utf-8"))
    assert any(row["doi"] == "10.1000/conflict" and "provider_observation_conflict" in row.get("review_codes", []) for row in rejects["items"])


def test_non_paper_abstract_cannot_supply_evidence_for_same_doi_in_either_order():
    paper = _paper("text-ownership", source_provider="crossref", document_type="journal-article")
    attachment = _paper("text-ownership", source_provider="openalex", document_type="paratext",
                        abstract="We propose an irregular sampling method for sensor monitoring.")
    for observations in ([paper, attachment], [attachment, paper]):
        selected, = fuse_research_observations(observations, METHOD)
        assert selected["document_type"] == "journal-article"
        assert not selected.get("abstract")
        accepted, _ = apply_relevance_gate([selected], {"research_queries": [METHOD]})
        assert accepted[0]["citation_eligibility"] == "not_eligible_pending_review"


def test_same_version_extended_abstract_is_not_hidden_by_provider_excerpt():
    short = "We evaluate a sensor monitoring method."
    extended = short + " The algorithm handles irregular sampling and tests accuracy with field readings."
    base = {"title": "The evaluation of sensor monitoring", "document_type": "journal-article"}
    result, = fuse_research_observations([
        _paper("abstract-extension", **base, abstract=short, source_provider="crossref"),
        _paper("abstract-extension", **base, abstract=extended, source_provider="openalex"),
    ], METHOD)
    assert result["abstract"] == extended
    assert result["field_provenance"]["abstract"] == "openalex"
    accepted, _ = apply_relevance_gate([result], {"research_queries": [METHOD]})
    assert accepted[0]["gate_state"] == "accepted"


def test_same_work_identity_receipt_cannot_be_replayed_for_another_arxiv_version(tmp_path):
    root = create_project(root=tmp_path, idea="Irregular observations", field="research methods").path
    contract = {"research_queries": [METHOD]}
    paper = _paper("unused", doi="", arxiv_id="2401.00001", arxiv_version="v1", url="https://arxiv.org/abs/2401.00001v1",
                   abstract="Our method evaluates irregular sampling in sensor monitoring.", research_query_ids=[METHOD["query_id"]])
    admitted, _ = apply_relevance_gate([paper], contract)
    checked, _ = resolve_literature_identities(root, admitted, query_contract=contract)
    checked_v1 = assess_postfetch_candidate(checked[0], contract)
    assert scoped_identity_verified(checked_v1)

    new_version = {"arxiv_version": "v2", "url": "https://arxiv.org/abs/2401.00001v2"}
    assert not scoped_identity_verified({**checked_v1, **new_version})
    assert completed_scope_fields({**admitted[0], **new_version}, checked_v1) == {}


def test_provider_rank_trace_does_not_compress_duplicate_positions(monkeypatch):
    first, second = _paper("first"), _paper("second")
    monkeypatch.setitem(providers._PROVIDERS, "openalex", lambda *a, **k: [first, first, second])
    contract = provider_contract_for_query({"discipline_hypotheses": ["astronomy"], "languages": ["en"]}, METHOD)
    received, report = providers.search_provider_router(METHOD["query"], query_contract=contract, providers=["openalex"])
    status = report["provider_status"][0]
    assert status["ranked_observations"] == [
        {"rank": 1, "work_id": "doi:10.1000/first"}, {"rank": 2, "work_id": "doi:10.1000/first"}, {"rank": 3, "work_id": "doi:10.1000/second"},
    ]
    combined = {item["doi"]: item for item in fuse_research_observations(received, METHOD)}
    assert combined["10.1000/second"]["source_records"][0]["provider_rank"] == 3


def test_free_provider_rank_trace_retains_raw_position_after_duplicate_doi(monkeypatch):
    first = {"title": ["First work"], "DOI": "10.1000/first"}
    second = {"title": ["Second work"], "DOI": "10.1000/second"}
    monkeypatch.setattr(search, "_get_json", lambda *a, **k: {"message": {"items": [first, first, second]}})
    for adapter in ("search_arxiv", "search_serpapi", "search_semantic_scholar"):
        monkeypatch.setattr(search, adapter, lambda *a, **k: [])
    result = search.search_free_literature_with_outcome(METHOD["query"], limit=10, grouped=True)
    trace = next(row for row in result["providers"] if row["provider"] == "crossref")
    assert trace["ranked_observations"][-1] == {"rank": 3, "work_id": "doi:10.1000/second"}
    assert len(trace["ranked_observations"]) == 3


def test_primary_scoped_provider_keeps_task_context_instead_of_searching_only_for_subject(monkeypatch):
    received = []

    def metadata(url, *, params, **kwargs):
        received.append(params)
        return {"results": []}

    query = {
        **METHOD,
        "purpose": "primary_evidence",
        "query": "estuary marsh multispectral mapping with sensors",
        "anchors": [["estuary"], ["marsh"]],
    }
    monkeypatch.setattr(providers, "_get_json", metadata)
    contract = provider_contract_for_query({"discipline_hypotheses": ["ecology"]}, query)
    _, report = providers.search_provider_router(query["query"], providers=["openalex"], query_contract=contract)
    expression = '"estuary" AND "marsh" AND ("multispectral" OR "mapping" OR "sensors")'
    assert [row.get("search.title_and_abstract") for row in received] == [expression]
    assert report["provider_status"][0]["query_expression"] == expression


def test_task_context_ranks_direct_work_ahead_of_subject_only_observations():
    query = {
        **METHOD, "purpose": "primary_evidence", "query": "estuary marsh multispectral mapping",
        "anchors": [["estuary"], ["marsh"]],
    }
    rows = fuse_research_observations([
        _paper("subject", source_provider="openalex", title="Historical policy in the estuary marsh",
               abstract="A review of fishing rights and regional administration."),
        _paper("task", source_provider="openalex", title="Mapping vegetation in an estuary marsh",
               abstract="We tested a multispectral model in field surveys."),
    ], query)
    assert [row["doi"] for row in rows] == ["10.1000/task", "10.1000/subject"]
    assert rows[0]["source_records"][0]["provider_rank"] == 2


@pytest.mark.parametrize("explicit_task", [False, True])
def test_primary_ranking_prefers_performed_task_over_background_and_plans(explicit_task):
    query = {**PRIMARY_MARSH, "query": "estuary marsh thermal imaging"}
    if explicit_task:
        query.update(anchors=[*query["anchors"], ["thermal imaging"]], evidence_anchor_groups=[3])
    rows = fuse_research_observations([
        _paper("background", source_provider="crossref", title="Thermal imaging of an estuary marsh",
               abstract="Previous studies used thermal imaging in an estuary marsh."),
        _paper("planned", source_provider="crossref", title="Thermal imaging of an estuary marsh",
               abstract="We plan to apply thermal imaging in an estuary marsh."),
        _paper("observed", source_provider="crossref", title="Mapping an estuary marsh",
               abstract="We have evaluated thermal imaging in an estuary marsh."),
    ], query)
    assert [row["doi"] for row in rows] == ["10.1000/observed", "10.1000/background", "10.1000/planned"]
    assert [row["source_records"][0]["provider_rank"] for row in rows] == [3, 1, 2]


def test_identity_shortlist_considers_other_screened_sources_before_a_second_same_source_work():
    query_id = METHOD["query_id"]

    def candidate(stub, provider, **extra):
        return _paper(
            stub, source_provider=provider, source_type="online_search",
            research_query_ids=[query_id],
            source_records=[{"provider": provider, "query_id": query_id, "provider_rank": 1}],
            **{"gate_state": "accepted", "abstract": "A validation for sensor monitoring.", **extra},
        )

    items = [
        candidate("first", "arxiv"),
        candidate("second", "arxiv"),
        candidate("other", "crossref"),
        candidate("not-ready", "openalex", gate_state="review_required", abstract=""),
    ]
    ordered = schedule_identity_candidates(items, {"research_queries": [METHOD]})
    assert [row["doi"] for row in ordered] == [
        "10.1000/first", "10.1000/other", "10.1000/second", "10.1000/not-ready",
    ]


PRIMARY_MARSH = {
    "query_id": "estuary-observation", "group": "estuary",
    "purpose": "primary_evidence", "query": "estuary marsh multispectral mapping field survey season",
    "anchors": [["estuary", "tidal inlet"], ["marsh", "wetland"]],
}


def _marsh_observations():
    return [
        _paper("grazing", title="Field season in an estuary marsh", abstract="A comparative grazing policy study."),
        _paper("mapping", title="Multispectral monitoring in an estuary marsh", abstract="Optical imagery quantified water extent."),
        _paper("finance", title="Marsh conservation finance in an estuary", abstract="Fundraising during the field season."),
        _paper("access", title="Marsh access in an estuary", abstract="Field rules for every season."),
    ]


@pytest.mark.parametrize("groups", [None, [], [1], [0, 2], [1, 1], [1, 4], [True, 2], ["1", 2], "1,2"])
def test_discovery_anchor_groups_must_reference_distinct_declared_groups(tmp_path, groups):
    row = {**PRIMARY_MARSH, "anchors": [*PRIMARY_MARSH["anchors"], ["multispectral"]],
           "discovery_anchor_groups": groups}
    (tmp_path / "plan.json").write_text(json.dumps({"queries": [row]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Discovery anchor groups"):
        load_research_queries(tmp_path, "plan.json")


def test_primary_evidence_anchor_groups_round_trip_without_changing_provider_queries(tmp_path):
    anchored = {**PRIMARY_MARSH, "anchors": [*PRIMARY_MARSH["anchors"], ["thermal imaging"]]}
    row = {**anchored, "evidence_anchor_groups": [3]}
    (tmp_path / "plan.json").write_text(json.dumps({"queries": [row]}), encoding="utf-8")
    assert load_research_queries(tmp_path, "plan.json") == [row]
    assert provider_contract_for_query({}, row) == provider_contract_for_query({}, anchored)


@pytest.mark.parametrize(("purpose", "groups"), [
    ("primary_evidence", []), ("primary_evidence", None), ("primary_evidence", [True]),
    ("primary_evidence", [0]), ("primary_evidence", [4]), ("primary_evidence", [1, 1]),
    ("primary_evidence", "3"), ("method_background", [3]),
])
def test_evidence_anchor_groups_reject_unsupported_primary_contracts(tmp_path, purpose, groups):
    row = {**PRIMARY_MARSH, "purpose": purpose, "anchors": [*PRIMARY_MARSH["anchors"], ["thermal imaging"]],
           "evidence_anchor_groups": groups}
    (tmp_path / "plan.json").write_text(json.dumps({"queries": [row]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Evidence anchor groups"):
        load_research_queries(tmp_path, "plan.json")


def _task_evidence_case(abstract):
    query = {**PRIMARY_MARSH, "anchors": [*PRIMARY_MARSH["anchors"], ["thermal imaging", "热成像"]],
             "evidence_anchor_groups": [3]}
    return _paper("scoped-observation", title="Thermal imaging of an estuary marsh", abstract=abstract,
                  publication="Estuary Ecology", research_query_ids=[query["query_id"]]), {
                      "discipline_hypotheses": ["ecology"], "research_queries": [query],
                  }


@pytest.mark.parametrize("abstract", [
    "In prior work, we used thermal imaging. In this study we analyzed public access policies.",
    "In prior work, we have evaluated a sensor using thermal imaging. This survey analyzed zoning policy.",
    "We have evaluated thermal imaging in prior work. This survey analyzed access policy.",
    "We used oral-history interviews instead of thermal imaging.",
    "We did not use thermal imaging. We evaluated access policies with interviews.",
    "We have not evaluated the survey using thermal imaging.",
    "We plan to use thermal imaging. This study evaluated regional regulations.",
    "Background: Thermal imaging was used in earlier studies. Methods: We analyzed access policy.",
    "Methods: Earlier studies used thermal imaging. We compared planning documents.",
    "Methods: Thermal imaging was not used. We compared planning documents.",
    "Methods: No thermal imaging was collected at the survey sites.",
    "方法：热成像未用于本研究。本文分析了公开调查报告。",
    "We assessed whether thermal imaging would be useful in an additional survey.",
    "We assessed site access, but thermal imaging is an option for future work.",
    "既有研究采用热成像。本文使用访谈分析开放政策，并未使用热成像。",
])
def test_required_primary_task_must_be_supported_by_the_current_study(abstract):
    from draftpaper_cli.paper_fetch_adapter import _build_fetch_decisions

    paper, contract = _task_evidence_case(abstract)
    retained, rejected = apply_relevance_gate([paper], contract)
    assert not rejected
    item, = retained
    assert item["gate_state"] == "review_required"
    assert "research_scope_task_evidence_needed" in item["review_codes"]
    scope = item["research_scope_assessment"]
    query_id = contract["research_queries"][0]["query_id"]
    assert scope["primary_evidence_anchor_checks"][query_id] == {
        "required": [3], "supported": [], "missing": [3],
    }
    identified = {**item, "identity_resolution_status": "resolved_exact"}
    final = assess_postfetch_candidate(identified, contract)
    assert final["postfetch_state"] == "review_required"
    assert final["citation_eligibility"] == "not_eligible_pending_review"
    decisions, _ = _build_fetch_decisions([identified], {
        "mode": "resolve_then_fetch_on_demand", "max_fulltext_candidates": 1,
    })
    assert (decisions[0]["fetch"], decisions[0]["reason"]) == (False, "primary_task_evidence_required")


@pytest.mark.parametrize("abstract", [
    "At the survey sites, we used thermal imaging to estimate surface temperature.",
    "We have evaluated the model using thermal imaging collected in the estuary.",
    "This study has compared thermal imaging with direct temperature measurements.",
    "Thermal imaging observations were collected during repeated estuary surveys.",
    "Methods: Thermal imaging with an independent reference survey.",
    "An optical model was applied to thermal imaging observations from the survey.",
    "We report on the use of thermal imaging for estimating surface temperature.",
    "We acquired thermal imaging observations, but the measurements did not predict surface temperature accurately.",
    "本研究使用热成像观察河口湿地的地表温度。",
])
def test_declared_primary_task_reopens_when_current_abstract_supports_it(abstract):
    paper, contract = _task_evidence_case("Previous studies used thermal imaging. We evaluated access policies.")
    candidate, = apply_relevance_gate([paper], contract)[0]
    result = assess_postfetch_candidate({**candidate, "abstract": abstract, "identity_resolution_status": "resolved_exact"}, contract)
    assert result["postfetch_state"] == "accepted_active"
    query_id = contract["research_queries"][0]["query_id"]
    assert result["research_scope_assessment"]["primary_evidence_anchor_checks"][query_id] == {
        "required": [3], "supported": [3], "missing": [],
    }


def test_all_designated_evidence_groups_need_independent_support():
    paper, contract = _task_evidence_case("We used thermal imaging at the survey sites.")
    row = contract["research_queries"][0]
    row["anchors"] = [*row["anchors"], ["temperature logs"]]
    row["evidence_anchor_groups"] = [3, 4]
    paper["title"] = "Thermal imaging and temperature logs for an estuary marsh"
    retained, rejected = apply_relevance_gate([paper], contract)
    assert not rejected
    candidate, = retained
    checks = candidate["research_scope_assessment"]["primary_evidence_anchor_checks"][row["query_id"]]
    assert checks == {"required": [3, 4], "supported": [3], "missing": [4]}
    assert candidate["gate_state"] == "review_required"
    result = assess_postfetch_candidate({
        **candidate, "abstract": paper["abstract"] + " Temperature logs were recorded during the repeated survey.",
        "identity_resolution_status": "resolved_exact",
    }, contract)
    assert result["postfetch_state"] == "accepted_active"


def test_projected_discovery_keeps_full_scope_and_original_provider_ranks(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Estuary marsh evidence from multispectral observation", field="ecology").path
    query = {**PRIMARY_MARSH, "anchors": [*PRIMARY_MARSH["anchors"], ["multispectral", "optical imagery"]],
             "discovery_anchor_groups": [1, 2], "evidence_anchor_groups": [3]}
    plan = root / "plan.json"
    plan.write_text(json.dumps({"queries": [query]}), encoding="utf-8")
    traces = {}
    titles = _marsh_observations()
    titles[1]["abstract"] = "We used optical imagery to quantify water extent in repeated estuary surveys."

    def free_service(term, limit, *, grouped, arxiv_expression, arxiv_retry_budget, provider_backoffs):
        assert grouped and limit == 20 and "arxiv" not in traces
        traces["arxiv"] = arxiv_expression
        return []

    def openalex(term, limit, *, concept_search, method_search):
        assert not method_search and limit == 20 and "openalex" not in traces
        traces["openalex"] = concept_search
        return [{**item, "publication": "Estuary Ecology"} for item in titles[:2]]

    monkeypatch.setattr(search, "search_free_literature", free_service)
    monkeypatch.setitem(providers._PROVIDERS, "openalex", openalex)
    monkeypatch.setitem(providers._PROVIDERS, "europe_pmc", lambda *a, **kw: [])
    monkeypatch.setitem(providers._PROVIDERS, "pubmed", lambda *a, **kw: [])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    search.search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                         fetch_policy_mode="resolve_only", enrich_code_sources=False)

    assert traces == {
        "arxiv": '(all:"estuary" OR all:"tidal inlet") AND (all:"marsh" OR all:"wetland")',
        "openalex": '("estuary" OR "tidal inlet") AND ("marsh" OR "wetland")',
    }
    refs = root / "references"
    contract = json.loads((refs / "query_contract.json").read_text(encoding="utf-8"))
    assert contract["research_queries"] == [query]
    report = json.loads((refs / "literature_provider_report.json").read_text(encoding="utf-8"))
    observed, = report["queries"]
    assert observed["discovery_anchor_groups"] == [1, 2]
    assert observed["evidence_anchor_groups"] == [3]
    provider = next(row for row in observed["providers"] if row["provider"] == "openalex")
    assert provider["ranked_observations"] == [
        {"rank": 1, "work_id": "doi:10.1000/grazing"}, {"rank": 2, "work_id": "doi:10.1000/mapping"},
    ]
    assert observed["candidate_work_ids"] == ["doi:10.1000/mapping", "doi:10.1000/grazing"]
    items = json.loads((refs / "literature_items.json").read_text(encoding="utf-8"))
    assert [item["doi"] for item in items] == ["10.1000/mapping"]
    assert items[0]["postfetch_state"] == "accepted_active"
    assert items[0]["research_scope_assessment"]["primary_evidence_anchor_checks"][query["query_id"]]["supported"] == [3]
    quarantined = json.loads((refs / "quarantined_literature_candidates.json").read_text(encoding="utf-8"))
    assert any(row["doi"] == "10.1000/grazing" and "research_scope_mismatch" in row["rejection_codes"]
               for row in quarantined["items"])
    fetch = json.loads((refs / "paper_fetch_manifest.json").read_text(encoding="utf-8"))
    assert fetch["attempted_count"] == 0


def test_an_explicit_observation_criterion_is_not_satisfied_by_shared_subject_and_context():
    query = {**PRIMARY_MARSH, "anchors": [*PRIMARY_MARSH["anchors"], ["multispectral", "optical imagery"]]}
    observations = [{**row, "source_provider": "crossref"} for row in _marsh_observations()]
    rows = fuse_research_observations(observations, query)
    assert rows[0]["doi"] == "10.1000/mapping"
    assert rows[0]["source_records"][0]["provider_rank"] == 2
    assert {row["doi"] for row in rows} == {row["doi"] for row in observations}
    accepted, rejected = apply_relevance_gate(rows, {"research_queries": [query]})
    assert [row["doi"] for row in accepted] == ["10.1000/mapping"]
    assert len(rejected) == 3
    assert all("research_scope_mismatch" in row["rejection_codes"] for row in rejected)


def test_scoped_observation_uses_the_same_compound_alias_in_ranking_and_gate():
    query = {
        **PRIMARY_MARSH, "query": "estuary marsh thermal imaging",
        "anchors": [*PRIMARY_MARSH["anchors"], ["thermal imaging"]],
    }
    background = _paper("policy", title="Estuary marsh allocation policy", abstract="The study models seasonal access.")
    study = _paper("imaging", title="Thermal\u2011imaging of an estuary marsh",
                   abstract="We compared optical measurements across repeated observations.")
    rows = fuse_research_observations([background, study], query)
    assert [row["doi"] for row in rows] == ["10.1000/imaging", "10.1000/policy"]
    assert rows[0]["source_records"][0]["provider_rank"] == 2
    accepted, rejected = apply_relevance_gate(rows, {"research_queries": [query]})
    assert [row["doi"] for row in accepted] == ["10.1000/imaging"]
    assert [row["doi"] for row in rejected] == ["10.1000/policy"]


def test_scoped_observation_does_not_join_title_and_abstract_to_make_a_phrase():
    query = {
        **PRIMARY_MARSH, "query": "estuary marsh optical imaging",
        "anchors": [*PRIMARY_MARSH["anchors"], ["optical imaging"]],
    }
    paper = _paper("split", title="Marsh regulations in the estuary: handbook of Optical",
                   abstract="Imaging is the name of the district. We compared land access policies.")
    row, = fuse_research_observations([paper], query)
    accepted, rejected = apply_relevance_gate([row], {"research_queries": [query]})
    assert not accepted
    assert rejected[0]["rejection_codes"] == ["research_scope_mismatch"]


def test_scope_checks_compound_alias_again_after_metadata_hydration():
    query = {
        **PRIMARY_MARSH, "query": "estuary marsh thermal imaging",
        "anchors": [*PRIMARY_MARSH["anchors"], ["thermal imaging"]],
    }
    dry = _paper("observed", title="Thermal imaging of an estuary marsh",
                 abstract="A marine ecology study evaluated optical measurements in field surveys.",
                 research_query_ids=[query["query_id"]], identity_resolution_status="resolved_exact")
    hydrated = {**dry, "paper_fetch_resolved_metadata": {"doi": dry["doi"], "title": "Thermal\u2010imaging of an estuary marsh"}}
    result = assess_postfetch_candidate(hydrated, {"research_queries": [query], "discipline_hypotheses": ["ecology"]})
    assert result["postfetch_state"] == "accepted_active"


def test_required_task_anchor_does_not_need_a_superfluous_query_token_for_title_priority():
    from draftpaper_cli.literature_research_queries import schedule_identity_candidates

    query = {
        **PRIMARY_MARSH, "query": "estuary marsh thermal imaging",
        "anchors": [*PRIMARY_MARSH["anchors"], ["thermal imaging"]],
    }
    source = {"research_query_ids": [query["query_id"]], "publication": "Estuary Ecology"}
    rows = [
        _paper("first", title="Thermal imaging in the estuary marsh", abstract="Site survey and validated outcomes.", **source),
        _paper("second", title="Thermal imaging for the estuary marsh", abstract="A repeated sensor survey.", **source),
        _paper("missing-task", title="Resource access in the estuary marsh", **source),
        _paper("full-scope", title="Thermal\u2011imaging of an estuary marsh", **source),
        _paper("same", title="Thermal imaging of an estuary marsh", **source),
    ]
    contract = {"research_queries": [query], "discipline_hypotheses": ["ecology"]}
    shortlisted, rejected = apply_relevance_gate(rows, contract)
    assert not rejected
    ranked = schedule_identity_candidates(shortlisted, contract)
    assert [row["doi"] for row in ranked] == [
        "10.1000/first", "10.1000/full-scope", "10.1000/second", "10.1000/missing-task", "10.1000/same",
    ]
    assert ranked[1]["gate_state"] == "review_required"
    assert ranked[1]["citation_eligibility"] == "not_eligible_pending_review"


@pytest.mark.parametrize("explicit_discovery", [False, True])
def test_arxiv_grouped_primary_uses_declared_aliases_without_changing_ordinary_search(monkeypatch, explicit_discovery):
    received = []

    def atom(params):
        from urllib.parse import parse_qs
        from xml.etree import ElementTree as ET

        received.append(parse_qs(params))
        return ET.fromstring('<feed xmlns="http://www.w3.org/2005/Atom" />')

    monkeypatch.setattr(search, "_arxiv_feed", atom)
    for adapter in ("search_crossref", "search_serpapi", "search_semantic_scholar"):
        monkeypatch.setattr(search, adapter, lambda *a, **k: [])
    query = {**PRIMARY_MARSH, **({"discovery_anchor_groups": [1, 2]} if explicit_discovery else {})}
    contract = provider_contract_for_query({}, query)["research_provider_query"]
    result = search.search_free_literature_with_outcome(PRIMARY_MARSH["query"], limit=10, grouped=True,
                                                      arxiv_expression=contract["arxiv_expression"])
    wanted = '(all:"estuary" OR all:"tidal inlet") AND (all:"marsh" OR all:"wetland")'
    if not explicit_discovery:
        wanted += ' AND (all:"multispectral" OR all:"mapping")'
    assert received[0]["search_query"] == [wanted]
    assert received[0]["max_results"] == ["10"]
    arxiv = next(row for row in result["providers"] if row["provider"] == "arxiv")
    assert arxiv["query_expression"] == wanted

    search.search_arxiv(PRIMARY_MARSH["query"], limit=10)
    assert len(received) == 2
    assert received[1]["search_query"] == ["all:estuary AND all:marsh AND all:multispectral AND all:mapping AND all:field"]


def test_arxiv_grouped_method_expands_declared_aliases_in_one_bounded_request(tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlsplit

    root = create_project(root=tmp_path, idea="Irregular sensor monitoring", field="computer science").path
    plan = root / "research-queries.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    received = []

    def atom(url, **kwargs):
        received.append(parse_qs(urlsplit(url).query))
        return io.BytesIO(b'<feed xmlns="http://www.w3.org/2005/Atom" />')

    monkeypatch.setattr(search, "_LAST_ARXIV_REQUEST", 0.0)
    monkeypatch.setattr(search.urllib.request, "urlopen", atom)
    for adapter in ("search_crossref", "search_serpapi", "search_semantic_scholar"):
        monkeypatch.setattr(search, adapter, lambda *a, **k: [])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    search.search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                         fetch_policy_mode="off", enrich_code_sources=False)
    wanted = ('(all:"irregular sampling" OR all:"uneven intervals") AND '
              '(all:"sensor monitoring" OR all:"observation quality")')
    assert len(received) == 1
    assert received[0]["search_query"] == [wanted]
    assert received[0]["max_results"] == ["10"]
    report = json.loads((root / "references/literature_provider_report.json").read_text(encoding="utf-8"))
    trace = next(row for row in report["queries"][0]["providers"] if row["provider"] == "arxiv")
    assert trace["query_expression"] == wanted
    assert trace["status"] == "success_empty"


def test_declared_dataset_cannot_serve_as_grouped_paper_evidence():
    data = _paper("dataset", document_type="dataset", research_query_ids=[METHOD["query_id"]],
                  abstract="We evaluate an algorithm for irregular sampling in sensor monitoring.")
    accepted, rejected = apply_relevance_gate([data], {"research_queries": [METHOD]})
    assert not accepted
    assert rejected[0]["rejection_codes"] == ["non_paper_provider_record"]


def test_grouped_arxiv_timeout_retry_is_local_bounded_and_audited(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Sparse sensor monitoring and calibration", field="computer science").path
    names = ("rate-limited", "recovered", "persistent", "budget-exhausted")
    queries = [
        {**METHOD, "query_id": name, "group": name, "query": f"{METHOD['query']} {name}",
         "anchors": [*METHOD["anchors"], [f"sampling {name}"]]}
        for name in names
    ]
    plan = root / "queries.json"
    plan.write_text(json.dumps({"queries": queries}), encoding="utf-8")
    by_query = {row["query"]: row["query_id"] for row in queries}
    calls = {name: [] for name in names}
    crossref = []

    def arxiv(query, *, limit, raw_observations, concept_search):
        name = by_query[query]
        calls[name].append((limit, raw_observations, concept_search))
        if name == "rate-limited":
            raise HTTPError("https://export.arxiv.org/api/query", 429, "rate limited", {"Retry-After": "0"}, None)
        if name == "recovered" and len(calls[name]) == 2:
            return [_paper(
                "recovered", doi="", arxiv_id="2401.00001", arxiv_version="v2", source="arxiv",
                title="Sensor monitoring with irregular sampling and sampling recovered",
                abstract="We evaluate an algorithm for sensor monitoring with irregular sampling and sampling recovered.",
            )]
        raise URLError(TimeoutError("request timed out"))

    def crossref_once(query, **kwargs):
        crossref.append(query)
        return []

    monkeypatch.setattr(search, "search_arxiv", arxiv)
    monkeypatch.setattr(search, "search_crossref", crossref_once)
    monkeypatch.setattr(search, "search_semantic_scholar", lambda *a, **kw: [])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    search.search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                         fetch_policy_mode="resolve_only", enrich_code_sources=False)

    assert [len(calls[name]) for name in names] == [1, 2, 2, 1]
    assert calls["recovered"][0] == calls["recovered"][1]
    assert calls["persistent"][0] == calls["persistent"][1]
    assert crossref == list(by_query)
    report = json.loads((root / "references/literature_provider_report.json").read_text(encoding="utf-8"))
    outcomes = {row["query_id"]: row for row in report["queries"]}
    arxiv_rows = {name: next(row for row in outcome["providers"] if row["provider"] == "arxiv")
                  for name, outcome in outcomes.items()}
    assert arxiv_rows["rate-limited"]["status"] == "rate_limited"
    assert arxiv_rows["rate-limited"]["retry_after_seconds"] == 0
    assert "attempts" not in arxiv_rows["rate-limited"]
    assert "attempts" not in arxiv_rows["budget-exhausted"]
    assert outcomes["budget-exhausted"]["status"] == "timeout"
    assert outcomes["persistent"]["partial_provider_failure"]
    assert [event["status"] for event in arxiv_rows["persistent"]["attempts"]] == ["timeout", "timeout"]
    assert [event["status"] for event in arxiv_rows["recovered"]["attempts"]] == ["timeout", "success_with_items"]
    assert arxiv_rows["recovered"]["attempts"][0]["reason_code"] == "URLError"
    assert arxiv_rows["recovered"]["ranked_observations"] == [{"rank": 1, "work_id": "arxiv_id:2401.00001"}]
    assert outcomes["recovered"]["candidate_work_ids"] == ["arxiv_id:2401.00001"]
    assert report["topic_discovery_work_count"] == 1
    manifest = json.loads((root / "references/paper_fetch_manifest.json").read_text(encoding="utf-8"))
    assert manifest["attempted_count"] == 0
