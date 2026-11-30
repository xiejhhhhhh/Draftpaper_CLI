from __future__ import annotations

import csv
import hashlib
import json
from urllib.error import HTTPError

import pytest

from draftpaper_cli import literature_providers
from draftpaper_cli.literature_relevance import apply_relevance_gate
from draftpaper_cli.literature_search import search_literature_for_project
from draftpaper_cli.postfetch_relevance import assess_postfetch_candidate
from draftpaper_cli.project_scaffold import create_project


PRIMARY = {
    "query_id": "crop-disease",
    "group": "disease",
    "purpose": "primary_evidence",
    "query": "potato late blight field monitoring",
    "anchors": [["potato", "马铃薯"], ["late blight", "Phytophthora infestans", "晚疫病"]],
}
METHOD = {
    "query_id": "adaptive-method",
    "group": "collaboration",
    "purpose": "method_background",
    "query": "learned communication adaptive evidence acquisition",
    "anchors": [["learned communication"], ["adaptive evidence acquisition", "request another observation"]],
}
CONTRACT = {
    "schema_version": "dpl.literature_query.v3",
    "discipline_hypotheses": ["life_science"],
    "entity_anchors": ["potato", "late blight", "quality-aware spectral temporal learning"],
    "discipline_anchors": [],
    "method_anchors": [],
    "generic_terms": ["population", "classification"],
    "research_queries": [PRIMARY, METHOD],
}


def _method(**extra):
    return {
        "title": "Learned communication for adaptive evidence acquisition in multi-agent perception",
        "abstract": "The method learns when to request another observation and when to stop. It compares learned communication with static fusion at a fixed inference budget.",
        "authors": ["Synthetic Author"],
        "year": "2025",
        "doi": "10.1000/scoped-method",
        **extra,
    }


def _disease(**extra):
    return {
        "title": "Potato late blight field monitoring in a plant pathology trial",
        "abstract": "This agronomy field study used hyperspectral reflectance to assess late blight caused by Phytophthora infestans in potato.",
        "authors": ["Synthetic Author"], "year": "2024", "doi": "10.1000/primary-disease",
        **extra,
    }


def test_scoped_method_is_readable_context_after_identity_but_cannot_be_primary():
    paper = _method(research_query_ids=[METHOD["query_id"]])
    accepted, rejected = apply_relevance_gate([paper], CONTRACT)
    assert rejected == []
    assert accepted[0]["gate_state"] == "accepted"
    assert accepted[0]["research_evidence_scope"] == "method_background"
    assessed = assess_postfetch_candidate({**accepted[0], "identity_resolution_status": "resolved_exact"}, CONTRACT)
    assert assessed["postfetch_state"] == "accepted_context_only"
    assert assessed["citation_eligibility"] == "context_only"
    assert assessed["research_evidence_scope"] == "method_background"

    _, primary_rejected = apply_relevance_gate([{**paper, "research_query_ids": [PRIMARY["query_id"]]}], CONTRACT)
    assert primary_rejected[0]["gate_state"] == "rejected"
    assert "research_scope_mismatch" in primary_rejected[0]["rejection_codes"]


def test_scoped_method_requires_real_anchors_and_rechecks_the_fetched_subject():
    generic = _method(title="Population classification model",
                      abstract="The method classifies forest biodiversity across ecological habitats.",
                      research_query_ids=[METHOD["query_id"]], intended_use="learned communication adaptive evidence acquisition")
    _, rejected = apply_relevance_gate([generic], CONTRACT)
    assert "research_scope_mismatch" in rejected[0]["rejection_codes"]

    accepted, _ = apply_relevance_gate([_method(research_query_ids=[METHOD["query_id"]])], CONTRACT)
    old = {**accepted[0], "identity_resolution_status": "resolved_exact"}
    mismatch = assess_postfetch_candidate({
        **old, "paper_fetch_resolved_metadata": {"title": "A coastal diversity inventory", "doi": "10.1000/other"},
    }, CONTRACT)
    assert mismatch["postfetch_state"] == "rejected_identity_mismatch"
    altered = assess_postfetch_candidate({
        **old, "abstract": "A census of ecological communities and species distributions. No technical method is described.",
        "paper_fetch_resolved_metadata": {"doi": old["doi"]},
    }, CONTRACT)
    assert altered["postfetch_state"] == "rejected_topic_mismatch"


@pytest.mark.parametrize(("abstract", "anchors"), [
    ("To support field deployments, we introduce a routine for intermittent sampling and timestamp alignment.",
     [["intermittent sampling"], ["timestamp alignment"]]),
    ("本文提出了一种同时支持断续采样与时间戳对齐的流程。", [["断续采样"], ["时间戳对齐"]]),
])
def test_scoped_method_recognizes_an_anchored_contribution_without_role_keywords(abstract, anchors):
    from draftpaper_cli.literature_relevance import classify_content_roles
    from draftpaper_cli.paper_identity_resolution import resolve_candidate_identity

    assert not any(classify_content_roles({"abstract": abstract})[role]["supported"]
                   for role in ("method", "evaluation_standard", "baseline"))
    facet = {**METHOD, "anchors": anchors}
    contract = {**CONTRACT, "research_queries": [facet]}
    paper = _method(title="Coordinate alignment for sensor streams", abstract=abstract, research_query_ids=[facet["query_id"]])
    accepted, rejected = apply_relevance_gate([paper], contract)
    assert not rejected
    candidate, = accepted
    assert candidate["gate_state"] == "accepted"
    assert candidate["research_scope_assessment"]["anchored_contribution_query_ids"] == [facet["query_id"]]
    assert candidate["citation_eligibility"] == "not_eligible_pending_review"
    receipt = resolve_candidate_identity(candidate, allow_network=False)
    candidate.update(identity_resolution_receipt=receipt, identity_resolution_status=receipt["status"])
    assessed = assess_postfetch_candidate(candidate, contract)
    assert assessed["postfetch_state"] == "accepted_context_only"
    assert assessed["citation_eligibility"] == "context_only"
    changed = assess_postfetch_candidate({**candidate, "abstract": "Only a description of the field site."}, contract)
    assert changed["postfetch_state"] == "rejected_topic_mismatch"


@pytest.mark.parametrize("abstract", [
    "We propose to investigate intermittent sampling and timestamp alignment in future work.",
    "We propose that intermittent sampling and timestamp alignment are important challenges.",
    "We introduce a routine for brightness adjustment. Intermittent sampling and timestamp alignment are common issues.",
    "We introduce a routine for intermittent sampling.",
    "They introduce a routine for intermittent sampling and timestamp alignment.",
])
def test_scoped_method_does_not_infer_contribution_from_intent_or_separate_anchors(abstract):
    facet = {**METHOD, "anchors": [["intermittent sampling"], ["timestamp alignment"]]}
    contract = {**CONTRACT, "research_queries": [facet]}
    paper = _method(title="Intermittent sampling with timestamp alignment", abstract=abstract, research_query_ids=[facet["query_id"]])
    accepted, rejected = apply_relevance_gate([paper], contract)
    assert not accepted
    assert rejected[0]["rejection_codes"] == ["research_scope_mismatch"]


@pytest.mark.parametrize(("document_type", "title"), [
    ("report", "Field season and regional policy for coastal sediment"),
    ("journal-article", "Field season and regional policy for coastal sediment"),
    ("proceedings-article", "Hyperspectral mapping of coastal sediment"),
])
def test_primary_title_alone_always_needs_material_even_after_exact_identity(document_type, title):
    from draftpaper_cli.paper_identity_resolution import resolve_candidate_identity

    query = {**PRIMARY, "query": "coastal sediment hyperspectral mapping field season", "anchors": [["coastal"], ["sediment"]]}
    contract = {"discipline_hypotheses": ["environmental_science"], "research_queries": [query]}
    record = {
        "doi": "10.1000/sparse-metadata", "title": title, "authors": ["Ada Example"], "year": "2024",
        "document_type": document_type, "research_query_ids": [query["query_id"]],
        "publication": "Environmental Science Letters",
        "evidence_notes": "Hyperspectral mapping assumed by the search operator.",
    }
    accepted, rejected = apply_relevance_gate([record], contract)
    assert not rejected
    candidate, = accepted
    assert candidate["gate_state"] == "review_required"
    assert candidate["review_codes"] == ["research_scope_material_needed"]
    assert candidate["research_scope_assessment"]["primary_material_pending_query_ids"] == [query["query_id"]]
    assert not candidate["research_evidence_scope"]

    receipt = resolve_candidate_identity(candidate, allow_network=False)
    assert receipt["status"] == "resolved_exact"
    verified = {**candidate, "identity_resolution_receipt": receipt, "identity_resolution_status": receipt["status"]}
    unresolved_role = assess_postfetch_candidate(verified, contract)
    assert unresolved_role["postfetch_state"] == "review_required"
    assert unresolved_role["postfetch_relevance"]["reason_codes"] == ["research_scope_material_needed"]
    assert unresolved_role["citation_eligibility"] == "not_eligible_pending_review"

    hydrated = assess_postfetch_candidate(
        {**verified, "abstract": "Coastal sediment was mapped with hyperspectral measurements at independent observation sites."},
        contract,
    )
    assert hydrated["postfetch_state"] == "accepted_active"
    assert hydrated["research_evidence_scope"] == "primary_evidence"
    assert hydrated["citation_eligibility"] == "eligible_for_declared_role"


def test_subject_only_primary_candidate_does_not_use_the_on_demand_fulltext_budget():
    from draftpaper_cli.paper_fetch_adapter import _build_fetch_decisions
    from draftpaper_cli.paper_identity_resolution import resolve_candidate_identity

    query = {**PRIMARY, "query": "coastal sediment hyperspectral mapping field season", "anchors": [["coastal"], ["sediment"]]}
    contract = {"research_queries": [query]}
    weak = {
        "doi": "10.1000/field-season", "title": "Coastal sediment policy and the field season",
        "authors": ["Ada Example"], "year": "2024", "research_query_ids": [query["query_id"]],
    }
    task_signal = {**weak, "doi": "10.1000/hyperspectral-mapping", "title": "Hyperspectral mapping of coastal sediment"}
    retained, rejected = apply_relevance_gate([weak, task_signal], contract)
    assert not rejected
    for row in retained:
        receipt = resolve_candidate_identity(row, allow_network=False)
        assert receipt["status"] == "resolved_exact"
        row.update(identity_resolution_status=receipt["status"], identity_resolution_receipt=receipt)

    policy = {"mode": "resolve_then_fetch_on_demand", "max_fulltext_candidates": 1}
    decisions, _ = _build_fetch_decisions(retained, policy)
    assert [(item["fetch"], item["reason"]) for item in decisions] == [
        (False, "primary_task_evidence_required"),
        (True, "missing_readable_abstract_or_text"),
    ]
    explicit, _ = _build_fetch_decisions([{**retained[0], "requires_fulltext": True}], policy)
    assert explicit[0]["fetch"] is True
    assert explicit[0]["reason"] == "declared_evidence_requirement"
    resolve_only, _ = _build_fetch_decisions(retained, {**policy, "mode": "resolve_only"})
    assert all(not item["fetch"] for item in resolve_only)


def test_grouped_search_sends_only_declared_queries_and_does_not_count_an_imported_seed(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Potato late blight early warning with quality-aware spectral temporal learning", field="crop disease and agricultural hyperspectral sensing").path
    plan = root / "research-queries.json"
    plan.write_text(json.dumps({"queries": [PRIMARY, METHOD]}, ensure_ascii=False), encoding="utf-8")
    seed = root / "known-seed.json"
    seed.write_text(json.dumps([_method(doi="10.1000/known-seed", research_query_ids=[METHOD["query_id"]])]), encoding="utf-8")
    calls = []

    def fake_search(query, limit, *, grouped=False, arxiv_expression="", arxiv_retry_budget=None, provider_backoffs=None):
        assert grouped
        calls.append(query)
        if query == METHOD["query"]:
            assert arxiv_expression == (
                'all:"learned communication" AND (all:"adaptive evidence acquisition" OR all:"request another observation")'
            )
            return [_method()]
        if query == PRIMARY["query"]:
            assert arxiv_expression == (
                'all:"potato" AND (all:"late blight" OR all:"phytophthora infestans") AND all:"monitoring"'
            )
            return [_disease(), _method()]
        pytest.fail("Grouped search sent undeclared query: " + query)

    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature", fake_search)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    search_literature_for_project(root, research_query_plan=plan.name, from_json=seed, include_online=True,
                                  fetch_policy_mode="resolve_only", enrich_code_sources=False)
    assert calls == [PRIMARY["query"], METHOD["query"]]
    report = json.loads((root / "references/literature_provider_report.json").read_text(encoding="utf-8"))
    assert report["topic_discovery_work_count"] == 2
    assert {q["group"]: q["candidate_work_ids"] for q in report["queries"]} == {
        "disease": ["doi:10.1000/primary-disease", "doi:10.1000/scoped-method"], "collaboration": ["doi:10.1000/scoped-method"],
    }
    assert all(q["source_mode"] == "topic_discovery" for q in report["queries"])
    items = {row["doi"]: row for row in json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))}
    assert items["10.1000/primary-disease"]["research_evidence_scope"] == "primary_evidence"
    assert items["10.1000/primary-disease"]["postfetch_state"] == "accepted_active"
    assert items["10.1000/scoped-method"]["citation_eligibility"] == "context_only"
    assert items["10.1000/scoped-method"]["research_evidence_scope"] == "method_background"
    assert not items.get("10.1000/known-seed", {}).get("research_evidence_scope")
    fetch = json.loads((root / "references/paper_fetch_manifest.json").read_text(encoding="utf-8"))
    assert "doi:10.1000/scoped-method" not in fetch["quarantined_work_ids"]


def test_provider_cannot_forge_a_checked_method_when_fetch_policy_is_off(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Potato late blight", field="crop science").path
    plan = root / "query-plan.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature", lambda query, limit, **kwargs: [
        _method(identity_resolution_status="resolved_exact", postfetch_state="accepted_context_only",
                citation_eligibility="context_only", research_query_ids=[PRIMARY["query_id"]]),
    ])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                  fetch_policy_mode="off", enrich_code_sources=False)
    item = json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))[0]
    assert item["research_query_ids"] == [METHOD["query_id"]]
    assert item["citation_eligibility"] == "not_eligible_pending_review"
    assert item.get("postfetch_state") != "accepted_context_only"
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                  fetch_policy_mode="resolve_only", enrich_code_sources=False)
    records = json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))
    assert len(records) == 1 and records[0]["bibtex_key"] == item["bibtex_key"]
    assert records[0]["citation_eligibility"] == "context_only"


def test_scope_without_explicit_online_permission_stops_before_provider_or_project_write(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Safe query staging", field="research methods").path
    plan = root / "query-plan.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature",
                        lambda *args, **kwargs: pytest.fail("Unexpected online request"))
    contract = root / "references/query_contract.json"
    assert not contract.exists()
    with pytest.raises(ValueError, match="requires --include-online"):
        search_literature_for_project(root, research_query_plan=plan.name)
    assert not contract.exists()


def test_matched_primary_work_survives_a_later_title_only_observation(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Potato late blight field monitoring", field="agronomy").path
    plan = root / "queries.json"
    plan.write_text(json.dumps({"queries": [PRIMARY]}, ensure_ascii=False), encoding="utf-8")
    observed = _disease(source="crossref")

    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature", lambda *a, **kw: [dict(observed)])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    options = {"research_query_plan": plan.name, "include_online": True,
               "fetch_policy_mode": "resolve_only", "enrich_code_sources": False}
    search_literature_for_project(root, **options)
    refs = root / "references"
    canonical = refs / "literature_items.json"
    before, = json.loads(canonical.read_text(encoding="utf-8"))
    assert before["postfetch_state"] == "accepted_active"

    observed["abstract"] = ""
    search_literature_for_project(root, **options)
    after, = json.loads(canonical.read_text(encoding="utf-8"))
    for field in ("abstract", "bibtex_key", "research_evidence_scope", "postfetch_state", "citation_eligibility"):
        assert after[field] == before[field]
    prefetch = [json.loads(line) for line in (refs / "prefetch_literature_candidates.jsonl").read_text(encoding="utf-8").splitlines()]
    assert prefetch[0]["gate_state"] == "review_required"


def test_method_observation_cannot_relabel_an_existing_verified_direct_work(tmp_path, monkeypatch):
    from draftpaper_cli.paper_identity_resolution import resolve_candidate_identity
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Potato late blight field monitoring", field="agronomy").path
    baseline = _disease(abstract=_disease()["abstract"] + " " + _method()["abstract"], search_context="data")
    identity = resolve_candidate_identity(baseline)
    write_reference_outputs(root, [{
        **baseline, "postfetch_state": "accepted_active", "citation_eligibility": "eligible_for_declared_role",
        "identity_resolution_receipt": identity, "identity_resolution_status": identity["status"],
    }])
    records = root / "references/literature_items.json"
    before = json.loads(records.read_text(encoding="utf-8"))[0]
    plan = root / "query-plan.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature", lambda query, limit, **kwargs: [baseline])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                  fetch_policy_mode="resolve_only", enrich_code_sources=False)
    after = json.loads(records.read_text(encoding="utf-8"))
    assert len(after) == 1 and after[0]["bibtex_key"] == before["bibtex_key"]
    assert not after[0].get("research_evidence_scope")
    assert after[0]["postfetch_state"] == "accepted_active"
    assert after[0]["citation_eligibility"] == "eligible_for_declared_role"
    assert any(row["query_id"] == METHOD["query_id"] for row in after[0]["query_provenance"])
    with (root / "references/citation_evidence.csv").open(encoding="utf-8-sig", newline="") as handle:
        evidence = list(csv.DictReader(handle))
    assert any(row["section"] == "data" for row in evidence if row["citation_key"] == before["bibtex_key"])


def test_rejected_method_observation_leaves_legacy_cached_direct_artifact_intact(tmp_path, monkeypatch):
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Potato late blight field monitoring", field="agronomy").path
    work = _disease()
    path = root / "references/fulltext/canonical-legacy-fetch.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"article": {"metadata": work}, "markdown": "# Results\n" + work["abstract"]}).encode()
    path.write_bytes(body)
    relative = path.relative_to(root).as_posix()
    digest = "sha256:" + hashlib.sha256(body).hexdigest()
    write_reference_outputs(root, [{
        **work, "identity_resolution_status": "resolved_exact", "postfetch_state": "accepted_active",
        "paper_fetch_markdown_path": relative, "paper_fetch_output_sha256": digest,
    }])
    (root / "references/paper_fetch_manifest.json").write_text(json.dumps({
        "outputs": [{"work_id": "doi:" + work["doi"], "path": relative, "sha256": digest}],
    }), encoding="utf-8")
    plan = root / "query-plan.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature",
                        lambda query, limit, **kwargs: [{**work, "abstract": _method()["abstract"]}])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                  fetch_policy_mode="resolve_only", enrich_code_sources=False)
    quarantine = json.loads((root / "references/quarantined_literature_candidates.json").read_text(encoding="utf-8"))
    assert quarantine["items"][0]["postfetch_state"] == "rejected_topic_mismatch"
    assert quarantine["items"][0]["paper_fetch_cache_hit"] is True
    assert path.read_bytes() == body
    assert quarantine["artifact_count"] == 0
    records = json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))
    assert len(records) == 1 and records[0]["paper_fetch_markdown_path"] == relative


def test_scoped_primary_requires_identity_even_with_manual_admission(tmp_path, monkeypatch):
    from draftpaper_cli.literature_admission import (
        ADMISSION_DECISION_SCHEMA, LiteratureAdmissionError, activate_literature_corpus, build_literature_admission_packet,
    )
    from draftpaper_cli.reference_usage import build_reference_usage_plan

    root = create_project(root=tmp_path, idea="Potato late blight field monitoring", field="agronomy").path
    plan = root / "query-plan.json"
    plan.write_text(json.dumps({"queries": [PRIMARY]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature", lambda query, limit, **kwargs: [_disease()])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")

    def offer(policy):
        search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                      fetch_policy_mode=policy, enrich_code_sources=False)
        build_reference_usage_plan(root)
        packet = build_literature_admission_packet(root)
        admission = json.loads((root / "references/literature_admission_packet.json").read_text(encoding="utf-8"))
        key = admission["candidates"][0]["citation_key"]
        decision = root / "decisions.json"
        decision.write_text(json.dumps({
            "schema_version": ADMISSION_DECISION_SCHEMA, "packet_hash": packet["packet_hash"],
            "decisions": [{"citation_key": key, "decision": "accept", "reason": "Relevant field comparison.",
                           "gate_override": True, "roles": {"citation_role": "prior_result_comparison", "target_section": "discussion"}}],
        }), encoding="utf-8")
        return packet["packet_hash"], decision

    packet_hash, decision = offer("off")
    with pytest.raises(LiteratureAdmissionError, match="verified.*identity|identity.*verif"):
        activate_literature_corpus(root, packet_hash=packet_hash, decision_file=str(decision))
    assert not (root / "references/active_literature.json").exists()
    packet_hash, decision = offer("resolve_only")
    activate_literature_corpus(root, packet_hash=packet_hash, decision_file=str(decision))
    item = json.loads((root / "references/active_literature.json").read_text(encoding="utf-8"))["items"][0]
    assert item["postfetch_state"] == "accepted_active"
    assert item["admission_roles"]["citation_role"] == "prior_result_comparison"


def test_group_report_retains_timeout_even_when_other_providers_return_empty(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Bounded query diagnostics", field="computer science").path
    plan = root / "query-plan.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    monkeypatch.setattr("draftpaper_cli.literature_search.search_free_literature", lambda query, limit, **kwargs: [])

    def fail(*args, **kwargs):
        raise TimeoutError("deadline")

    monkeypatch.setitem(literature_providers._PROVIDERS, "openalex", fail)
    monkeypatch.setitem(literature_providers._PROVIDERS, "datacite", lambda *a, **k: [])
    monkeypatch.setitem(literature_providers._PROVIDERS, "dblp", lambda *a, **k: [])
    monkeypatch.delenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", raising=False)
    search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                  fetch_policy_mode="off", enrich_code_sources=False)
    report = json.loads((root / "references/literature_provider_report.json").read_text(encoding="utf-8"))
    assert report["status"] == "timeout"
    assert report["topic_discovery_work_count"] == 0
    assert report["queries"][0]["status"] == "timeout"
    assert report["queries"][0]["partial_provider_failure"] is True


def test_identity_budget_is_shared_between_research_groups_and_query_facets(tmp_path, monkeypatch):
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch

    root = create_project(root=tmp_path, idea="Quality-aware methods for crop monitoring", field="agronomy").path
    queries = [
        {**METHOD, "query_id": query, "group": group}
        for query, group in (("first-a", "first"), ("first-b", "first"), ("second", "second"),
                             ("third", "third"), ("fourth", "fourth"))
    ]
    contract = {**CONTRACT, "research_queries": queries}
    (root / "references/query_contract.json").write_text(json.dumps(contract), encoding="utf-8")
    (root / "references/literature_fetch_policy.json").write_text(json.dumps({
        "mode": "resolve_only", "max_identity_candidates": 5,
    }), encoding="utf-8")
    candidates = [
        _method(doi=f"10.1000/{query}-{i}", research_query_ids=[query])
        for query, count in (("first-a", 6), ("first-b", 2), ("second", 1), ("third", 1), ("fourth", 1))
        for i in range(count)
    ]
    calls = []

    def resolve(item):
        calls.append(item["doi"])
        return {**item, "confidence": 1.0, "resolution_basis": "test_exact_identifier"}

    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    active, manifest = enrich_with_paper_fetch(root, candidates, identity_resolver=resolve)
    assert calls == [
        "10.1000/first-a-0", "10.1000/second-0", "10.1000/third-0", "10.1000/fourth-0", "10.1000/first-b-0",
    ]
    assert len(active) == 5
    assert {query for row in active for query in row["research_query_ids"]} == set(row["query_id"] for row in queries)
    assert all(row["citation_eligibility"] == "context_only" for row in active)
    assert manifest["attempted_count"] == 0
    assert manifest["identity_status_counts"] == {"resolved_exact": 5, "unresolved": 6}
    receipts = [json.loads(line) for line in (root / "references/paper_identity_resolutions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(receipts) == len(candidates)
    assert sum("identity_candidate_limit_exceeded" in row["reason_codes"] for row in receipts) == 6
    report = json.loads((root / "references/postfetch_relevance_report.json").read_text(encoding="utf-8"))
    awaiting = [row for row in report["assessments"] if row["status"] == "review_required"]
    assert len(awaiting) == 6
    assert all(row["reason_codes"] == [
        "identity_unresolved", "identity_candidate_limit_exceeded",
    ] for row in awaiting)
    assert all(row["citation_eligibility"] == "not_eligible_pending_review" for row in awaiting)
    ordinary = assess_postfetch_candidate(
        {**candidates[0], "identity_resolution_status": "unresolved"},
        contract,
    )
    assert ordinary["postfetch_relevance"]["reason_codes"] == ["identity_unresolved"]


def test_verified_identity_cache_does_not_consume_new_candidate_budget(tmp_path):
    from draftpaper_cli.paper_identity_resolution import resolve_literature_identities

    root = create_project(root=tmp_path, idea="Incremental identity budgets", field="research methods").path
    existing = [_method(doi=f"10.1000/existing-{i}") for i in range(2)]
    new = [_method(doi=f"10.1000/new-{i}") for i in range(2)]
    calls = []

    def resolve(item):
        calls.append(item["doi"])
        return {**item, "confidence": 1.0, "resolution_basis": "test_exact_identifier"}

    resolve_literature_identities(root, existing, fetch_policy={"max_identity_candidates": 2}, resolver=resolve)
    calls.clear()
    output, summary = resolve_literature_identities(
        root, [*existing, *new], fetch_policy={"max_identity_candidates": 2}, resolver=resolve,
    )
    assert calls == ["10.1000/new-0", "10.1000/new-1"]
    assert [row["identity_resolution_receipt"]["cache_hit"] for row in output] == [True, True, False, False]
    assert summary["status_counts"] == {"resolved_exact": 4}
    assert summary["identity_budget"] == {"maximum_new_candidates": 2, "new_candidates": 2, "cache_hits": 2}


def test_scope_identity_budget_prefers_readable_matches_within_group_without_starving_other_groups(tmp_path, monkeypatch):
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch

    root = create_project(root=tmp_path, idea="Distributed sensor decision research", field="computer science").path
    other = {**METHOD, "query_id": "other-facet", "group": "other-group"}
    (root / "references/query_contract.json").write_text(
        json.dumps({**CONTRACT, "research_queries": [METHOD, other]}), encoding="utf-8",
    )
    (root / "references/literature_fetch_policy.json").write_text(
        json.dumps({"mode": "resolve_only", "max_identity_candidates": 2}), encoding="utf-8",
    )
    candidates = [
        _method(doi="10.1000/no-body", abstract="", research_query_ids=[METHOD["query_id"]]),
        _method(doi="10.1000/readable", research_query_ids=[METHOD["query_id"]]),
        _method(doi="10.1000/readable-next", research_query_ids=[METHOD["query_id"]]),
        _method(doi="10.1000/other-pending", abstract="", research_query_ids=[other["query_id"]]),
    ]
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    active, manifest = enrich_with_paper_fetch(
        root, candidates, identity_resolver=lambda row: {**row, "confidence": 1.0, "resolution_basis": "test_exact_identifier"},
    )
    receipts = [json.loads(line) for line in (root / "references/paper_identity_resolutions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["candidate_id"] for row in receipts if row["status"] == "resolved_exact"] == [
        "doi:10.1000/readable", "doi:10.1000/other-pending",
    ]
    assert {row["doi"] for row in active} == {"10.1000/readable"}
    assert active[0]["citation_eligibility"] == "context_only"
    assert manifest["attempted_count"] == 0
    assert {row["candidate_id"] for row in receipts if "identity_candidate_limit_exceeded" in row["reason_codes"]} == {
        "doi:10.1000/no-body", "doi:10.1000/readable-next",
    }


def test_grouped_identity_does_not_repeatedly_spend_early_slots_on_pending_facets(tmp_path, monkeypatch):
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch

    root = create_project(root=tmp_path, idea="Distributed sensor evidence selection", field="computer science").path
    queries = [
        {**METHOD, "query_id": query, "group": group}
        for query, group in (("sparse-first", "covered"), ("rich-second", "covered"),
                             ("gap", "not-yet-covered"), ("independent", "other-method"))
    ]
    refs = root / "references"
    (refs / "query_contract.json").write_text(
        json.dumps({**CONTRACT, "research_queries": queries}), encoding="utf-8",
    )
    (refs / "literature_fetch_policy.json").write_text(
        json.dumps({"mode": "resolve_only", "max_identity_candidates": 4}), encoding="utf-8",
    )
    candidates = [
        _method(doi=f"10.1000/{name}", research_query_ids=[query], **({} if readable else {"abstract": ""}))
        for name, query, readable in (
            ("sparse-a", "sparse-first", False), ("sparse-b", "sparse-first", False),
            ("covered", "rich-second", True),
            ("gap-a", "gap", False), ("gap-b", "gap", False),
            ("ready-a", "independent", True), ("ready-b", "independent", True),
        )
    ]
    calls = []

    def resolve(item):
        calls.append(item["doi"])
        return {**item, "confidence": 1.0, "resolution_basis": "test_exact_identifier"}

    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    active, manifest = enrich_with_paper_fetch(root, candidates, identity_resolver=resolve)
    assert calls == [f"10.1000/{name}" for name in ("covered", "gap-a", "ready-a", "ready-b")]
    assert {row["doi"] for row in active} == {f"10.1000/{name}" for name in ("covered", "ready-a", "ready-b")}
    assert all(row["citation_eligibility"] == "context_only" for row in active)
    assert manifest["attempted_count"] == 0

    receipts = [json.loads(line) for line in (refs / "paper_identity_resolutions.jsonl").read_text(encoding="utf-8").splitlines()]
    by_candidate = {row["candidate_id"]: row for row in receipts}
    assert len(by_candidate) == 7
    assert by_candidate["doi:10.1000/gap-a"]["status"] == "resolved_exact"
    for name in ("sparse-a", "sparse-b", "gap-b"):
        receipt = by_candidate[f"doi:10.1000/{name}"]
        assert receipt["status"] == "unresolved"
        assert receipt["reason_codes"] == ["identity_candidate_limit_exceeded"]
    assert json.loads((refs / "paper_identity_resolution_summary.json").read_text(encoding="utf-8"))["identity_budget"] == {
        "maximum_new_candidates": 4, "new_candidates": 4, "cache_hits": 0,
    }


def test_primary_identity_turn_keeps_one_strong_title_candidate_with_no_abstract(tmp_path):
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch

    primary = {**PRIMARY, "query": "coastal sediment hyperspectral mapping field season", "anchors": [["coastal"], ["sediment"]]}
    root = create_project(root=tmp_path, idea=primary["query"], field="environmental monitoring").path
    refs = root / "references"
    (refs / "query_contract.json").write_text(json.dumps({
        "discipline_hypotheses": ["environmental_science"], "research_queries": [primary, METHOD],
    }), encoding="utf-8")
    (refs / "literature_fetch_policy.json").write_text(json.dumps({
        "mode": "resolve_only", "max_identity_candidates": 5,
    }), encoding="utf-8")

    def row(name, title, abstract="", **extra):
        return {"doi": f"10.1000/{name}", "title": title, "abstract": abstract, "year": "2024",
                "publication": "Environmental Science Letters",
                "authors": ["A. Reviewer"], "research_query_ids": [primary["query_id"]], **extra}

    complete = "Coastal sediment samples were compared with hyperspectral mapping in field observations."
    candidates = [
        row("unrelated", "Coastal sediment economic policy during the field season", document_type="report"),
        row("missing-a", "Hyperspectral mapping of coastal sediment"),
        row("missing-b", "Coastal sediment hyperspectral measurements"),
        row("full-a", "Coastal sediment hyperspectral mapping from a survey", complete),
        row("full-b", "Coastal sediment hyperspectral mapping from repeated observations", complete),
        row("full-c", "Coastal sediment hyperspectral mapping at another site", complete),
        _method(doi="10.1000/method", research_query_ids=[METHOD["query_id"]]),
    ]
    active, manifest = enrich_with_paper_fetch(
        root, candidates, identity_resolver=lambda item: {**item, "confidence": 1.0, "resolution_basis": "test_exact_identifier"},
    )
    receipts = [json.loads(line) for line in (refs / "paper_identity_resolutions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["candidate_id"] for row in receipts if row["status"] == "resolved_exact"] == [
        "doi:10.1000/full-a", "doi:10.1000/method", "doi:10.1000/missing-a", "doi:10.1000/full-b", "doi:10.1000/full-c",
    ]
    assert {row["doi"] for row in active} == {
        "10.1000/full-a", "10.1000/full-b", "10.1000/full-c", "10.1000/method",
    }
    assert manifest["attempted_count"] == 0


def test_method_only_scope_cannot_be_admitted_as_empirical_evidence(tmp_path):
    from draftpaper_cli.literature_admission import (
        ADMISSION_DECISION_SCHEMA, LiteratureAdmissionError, activate_literature_corpus, build_literature_admission_packet,
    )
    from draftpaper_cli.paper_identity_resolution import resolve_literature_identities
    from draftpaper_cli.reference_usage import build_reference_usage_plan
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Potato late blight", field="crop science").path
    accepted, _ = apply_relevance_gate([_method(research_query_ids=[METHOD["query_id"]], search_context="data")], CONTRACT)
    checked, _ = resolve_literature_identities(root, accepted, query_contract=CONTRACT)
    item = assess_postfetch_candidate(checked[0], CONTRACT)
    write_reference_outputs(root, [item])
    build_reference_usage_plan(root)
    packet = build_literature_admission_packet(root)
    admission = json.loads((root / "references/literature_admission_packet.json").read_text(encoding="utf-8"))
    key = admission["candidates"][0]["citation_key"]
    decision = root / "decisions.json"
    doc = {
        "schema_version": ADMISSION_DECISION_SCHEMA,
        "packet_hash": packet["packet_hash"],
        "decisions": [{"citation_key": key, "decision": "accept", "reason": "Read as method context.",
                       "gate_override": True, "roles": {"citation_role": "dataset_provenance", "target_section": "data"}}],
    }
    decision.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(LiteratureAdmissionError, match="method.*background|method-only"):
        activate_literature_corpus(root, packet_hash=packet["packet_hash"], decision_file=str(decision))
    assert not (root / "references/active_literature.json").exists()
    usage = json.loads((root / "references/reference_usage_plan.json").read_text(encoding="utf-8"))["entries"][0]
    assert usage["citation_role"] == "method_or_tool_background"
    assert usage["required"] is False

    doc["decisions"][0].pop("roles")
    decision.write_text(json.dumps(doc), encoding="utf-8")
    activate_literature_corpus(root, packet_hash=packet["packet_hash"], decision_file=str(decision))
    item = json.loads((root / "references/active_literature.json").read_text(encoding="utf-8"))["items"][0]
    assert item["admission_roles"]["citation_role"] == "method_or_tool_background"
    assert item["citation_eligibility"] == "context_only"


@pytest.mark.parametrize(("error", "status"), [(401, "auth_required"), (429, "rate_limited"), (0, "timeout")])
def test_group_provider_errors_are_not_reported_as_success_empty(monkeypatch, error, status):
    def fail(*args):
        if error == 0:
            raise TimeoutError("deadline")
        raise HTTPError("https://example.invalid", error, "provider refused", {}, None)

    monkeypatch.setitem(literature_providers._PROVIDERS, "openalex", fail)
    items, report = literature_providers.search_provider_router(METHOD["query"], providers=["openalex"])
    assert items == []
    assert report["provider_status"][0]["status"] == status
    assert report["degraded"] is True
