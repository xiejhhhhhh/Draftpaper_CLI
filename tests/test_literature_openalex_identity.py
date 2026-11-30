from __future__ import annotations

import json

import pytest

from draftpaper_cli import literature_providers as providers, literature_search as search
from draftpaper_cli.literature_identity import canonical_work_id
from draftpaper_cli.literature_openalex import apply_openalex_rediscoveries, partition_openalex_rediscoveries
from draftpaper_cli.literature_research_queries import fuse_research_observations, scoped_identity_verified
from draftpaper_cli.paper_identity_resolution import resolve_candidate_identity
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


TITLE = "Irregular sampling for sensor monitoring"
AUTHOR = "Ada Example"
ABSTRACT = "We evaluate a method for sensor monitoring with irregular sampling."
LANDING = "https://proceedings.example.org/articles/example"
ID = "w1234567"
NATIVE_URL = "https://openalex.org/W1234567"
METHOD = {
    "query_id": "sampling",
    "group": "monitoring",
    "purpose": "method_background",
    "query": "irregular sampling in sensor monitoring",
    "anchors": [["irregular sampling"], ["sensor monitoring"]],
}


def _record(work_id=NATIVE_URL, *, landing=LANDING, doi=None):
    return {
        "id": work_id,
        "doi": doi,
        "title": TITLE,
        "publication_year": 2024,
        "type": "article",
        "authorships": [{"author": {"display_name": AUTHOR}}],
        "primary_location": {"landing_page_url": landing, "source": {"display_name": "Example Proceedings"}},
        "abstract_inverted_index": {term: [i] for i, term in enumerate(ABSTRACT.split())},
    }


def _mock_online(monkeypatch, rows):
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {"results": rows})
    monkeypatch.setattr(search, "search_free_literature", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        search, "search_provider_router",
        lambda query, **kwargs: providers.search_provider_router(query, **kwargs, providers=["openalex"]),
    )
    monkeypatch.delenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", raising=False)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")


def _json(root, filename):
    return json.loads((root / "references" / filename).read_text(encoding="utf-8"))


def _project(tmp_path):
    root = create_project(root=tmp_path, idea=TITLE, field="computer science").path
    (root / "query.json").write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    return root


def _discover(root):
    return search.search_literature_for_project(
        root, include_online=True, research_query_plan="query.json",
        fetch_policy_mode="resolve_only", enrich_code_sources=False,
    )


@pytest.mark.parametrize("wire_id", [NATIVE_URL, "https://openalex.org/works/W1234567", "W1234567"])
def test_openalex_work_id_survives_a_separate_landing_url(monkeypatch, wire_id):
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {"results": [_record(wire_id)]})
    items, report = providers.search_provider_router(TITLE, providers=["openalex"])
    item, = items
    assert item["openalex_id"] == ID
    assert item["url"] == LANDING
    assert not item["doi"] and not item.get("arxiv_id")
    assert canonical_work_id(item) == f"openalex_id:{ID}"
    assert report["provider_status"][0]["status"] == "loaded"


@pytest.mark.parametrize("wire_id", ["https://openalex.org.evil.example/W1234567", "A1234567", "W0", 1234567, ""])
def test_invalid_openalex_id_does_not_become_an_identifier_or_fallback_url(monkeypatch, wire_id):
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {"results": [_record(wire_id, landing="")]})
    item, = providers._openalex(TITLE, 10)
    assert not item.get("openalex_id") and not item["url"]
    assert canonical_work_id(item).startswith("title:")


def test_doi_retained_with_openalex_observation_and_identifier(monkeypatch):
    doi = "10.1000/example"
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {"results": [_record(doi=f"https://doi.org/{doi}")]})
    item, = providers._openalex(TITLE, 10)
    crossref = {key: item[key] for key in ("title", "authors", "year", "doi", "abstract")}
    crossref["source"] = "crossref"
    fused, = fuse_research_observations([crossref, item], METHOD)
    assert canonical_work_id(fused) == f"doi:{doi}"
    assert fused["openalex_id"] == ID
    assert next(row for row in fused["source_records"] if row["provider"] == "openalex")["openalex_id"] == ID


def test_same_native_work_does_not_borrow_abstract_from_another_landing(monkeypatch):
    first = {**_record(), "abstract_inverted_index": {}}
    second = _record(landing="https://repository.example.org/another-version")
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {"results": [first, second]})
    fused, = fuse_research_observations(providers._openalex(TITLE, 10), METHOD)
    assert fused["provider_observation_conflict"]
    assert fused["url"] == LANDING and not fused["abstract"]
    assert [row["provider_rank"] for row in fused["source_records"]] == [1, 2]


def _published_record(work_id=NATIVE_URL, *, doi="10.1000/published", category="article", landing=LANDING):
    item = _record(work_id, landing=landing, doi=f"https://doi.org/{doi}")
    item["type"] = category
    item["authorships"].append({"author": {"display_name": "Bo Example"}})
    item["primary_location"].update(doi=f"https://doi.org/{doi}", version="publishedVersion", is_published=True)
    return item


def test_grouped_same_published_doi_keeps_two_native_observations_and_one_scope_receipt(tmp_path, monkeypatch):
    root = _project(tmp_path)
    first = {**_published_record(), "cited_by_count": 9}
    second = {**_published_record("W7654321", category="conference-paper",
                                  landing="https://doi.org/10.1000/published"), "cited_by_count": 8000}
    second["primary_location"]["pdf"] = {"url": "https://proceedings.example.org/other-file.pdf"}
    _mock_online(monkeypatch, [first, second])
    _discover(root)

    references, = _json(root, "literature_items.json")
    assert references["work_id"] == "doi:10.1000/published" and scoped_identity_verified(references)
    assert references["postfetch_state"] == "accepted_context_only"
    assert references["citation_eligibility"] == "context_only"
    assert not references.get("provider_observation_conflict")
    assert references["openalex_id"] == ID and references["url"] == LANDING
    assert references["citation_count"] == 9 and not references.get("pdf_url")
    origins = [row for row in references["source_records"] if row["provider"] == "openalex"]
    assert [(row["openalex_id"], row["provider_rank"]) for row in origins] == [(ID, 1), ("w7654321", 2)]
    assert origins[1]["observation_resolution"] == "same_published_doi"
    assert origins[1]["openalex_location"]["version"] == "publishedVersion"
    report = _json(root, "literature_provider_report.json")["queries"][0]
    raw = next(row for row in report["providers"] if row["provider"] == "openalex")
    assert raw["ranked_work_ids"] == ["doi:10.1000/published"]
    assert raw["ranked_observations"] == [{"rank": 1, "work_id": references["work_id"]},
                                           {"rank": 2, "work_id": references["work_id"]}]
    assert len((root / "references/paper_identity_resolutions.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert _json(root, "paper_fetch_manifest.json")["attempted_count"] == 0


@pytest.mark.parametrize("disagreement", [
    "missing-location-doi", "different-location-doi", "accepted-version", "missing-version",
    "contradictory-flag", "preprint", "arxiv-doi", "different-title", "different-year",
    "order-of-authors", "missing-authors", "different-abstract",
])
def test_same_doi_does_not_override_a_missing_or_conflicting_publication_fingerprint(monkeypatch, disagreement):
    doi = "10.48550/arxiv.2401.00001" if disagreement == "arxiv-doi" else "10.1000/published"
    first = _published_record(doi=doi)
    second = _published_record("W7654321", doi=doi)
    primary = second["primary_location"]
    if disagreement == "missing-location-doi":
        primary.pop("doi")
    elif disagreement == "different-location-doi":
        primary["doi"] = "https://doi.org/10.1000/other"
    elif disagreement == "accepted-version":
        primary["version"] = "acceptedVersion"
    elif disagreement == "missing-version":
        primary.pop("version")
    elif disagreement == "contradictory-flag":
        primary["is_published"] = False
    elif disagreement == "preprint":
        second["type"] = "preprint"
    elif disagreement == "different-title":
        second["title"] += " revised"
    elif disagreement == "different-year":
        second["publication_year"] = 2025
    elif disagreement == "order-of-authors":
        second["authorships"].reverse()
    elif disagreement == "missing-authors":
        second["authorships"][0]["author"]["display_name"] = None
    elif disagreement == "different-abstract":
        second["abstract_inverted_index"] = {"Other": [0], "paper": [1]}
    monkeypatch.setattr(providers, "_get_json", lambda *a, **k: {"results": [first, second]})
    fused, = fuse_research_observations(providers._openalex(TITLE, 10), METHOD)
    assert fused["provider_observation_conflict"]
    assert [row["openalex_id"] for row in fused["source_records"]] == [ID, "w7654321"]
    assert not any(row.get("observation_resolution") for row in fused["source_records"])


def test_duplicate_check_uses_the_two_native_records_not_fields_filled_from_crossref(monkeypatch):
    first = _published_record()
    second = _published_record("W7654321", category="conference-paper")
    monkeypatch.setattr(providers, "_get_json", lambda *a, **k: {"results": [first, second]})
    records = providers._openalex(TITLE, 10)
    crossref = {"source": "crossref", "title": TITLE, "doi": "10.1000/published", "authors": [AUTHOR], "year": 2023}
    fused, = fuse_research_observations([crossref, *records], METHOD)
    assert not fused.get("provider_observation_conflict")
    assert fused["authors"] == [AUTHOR] and fused["year"] == 2023
    assert fused["source_records"][-1]["observation_resolution"] == "same_published_doi"


def test_fresh_grouped_no_doi_work_has_a_native_identity_receipt_without_acquisition(tmp_path, monkeypatch):
    root = _project(tmp_path)
    _mock_online(monkeypatch, [_record()])
    _discover(root)
    receipt, = [
        json.loads(line) for line in (root / "references/paper_identity_resolutions.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    key = f"openalex_id:{ID}"
    assert receipt["candidate_id"] == receipt["resolved"]["work_id"] == key
    assert receipt["input"]["stable_identifiers"] == {"openalex_id": ID}
    assert receipt["resolved"]["resolution_basis"] == "normalized_openalex_id"
    assert not receipt["resolved"]["doi"]
    item, = _json(root, "literature_items.json")
    assert item["work_id"] == key and scoped_identity_verified(item)
    assert item["postfetch_state"] == "accepted_context_only"
    reference, = _json(root, "reference_registry.json")["records"]
    assert reference["canonical_work_id"] == key
    assert _json(root, "paper_fetch_manifest.json")["attempted_count"] == 0
    assert not scoped_identity_verified({**item, "openalex_id": "w7654321"})
    assert not scoped_identity_verified({**item, "openalex_id": ""})


def test_identity_resolver_rejects_an_openalex_key_bound_to_another_native_id():
    item = {
        "title": TITLE, "authors": [AUTHOR], "year": "2024",
        "work_id": f"openalex_id:{ID}", "openalex_id": "w7654321",
    }
    receipt = resolve_candidate_identity(item)
    assert receipt["status"] == "mismatch"
    assert "openalex_work_id_mismatch" in receipt["reason_codes"]


def _legacy_item(**extra):
    return {
        "title": TITLE,
        "authors": [AUTHOR],
        "year": "2024",
        "url": LANDING,
        "abstract": ABSTRACT,
        "source": "openalex",
        "source_type": "online_search",
        "citation_weight": 0.42,
        "relevance_score": 0.67,
        "deep_summary": {"limitations": "Original author notes."},
        **extra,
    }


def test_rediscovery_preserves_legacy_binding_and_records_only_openalex_provenance(tmp_path, monkeypatch):
    root = _project(tmp_path)
    write_reference_outputs(root, [_legacy_item()])
    old, = _json(root, "literature_items.json")
    assert old["work_id"].startswith("title:")

    _mock_online(monkeypatch, [_record()])
    _discover(root)

    new, = _json(root, "literature_items.json")
    assert new["work_id"] == new["canonical_work_id"] == old["work_id"]
    assert not new["openalex_id"]
    for key in ("citation_weight", "relevance_score", "deep_summary", "document_parses", "user_confirmed"):
        assert new.get(key) == old.get(key)
    assert any(record.get("openalex_id") == ID for record in new["source_records"])
    assert not new.get("research_evidence_scope") and not new.get("identity_resolution_receipt")
    assert _json(root, "paper_identity_resolution_summary.json")["identity_budget"]["new_candidates"] == 0
    assert _json(root, "paper_fetch_manifest.json")["attempted_count"] == 0
    result, = _json(root, "literature_provider_report.json")["queries"]
    assert result["candidate_work_ids"] == [f"openalex_id:{ID}"]


def test_conflicting_openalex_ids_for_a_legacy_work_stay_deferred(tmp_path, monkeypatch):
    root = _project(tmp_path)
    write_reference_outputs(root, [_legacy_item()])
    old, = _json(root, "literature_items.json")
    _mock_online(monkeypatch, [_record(), _record("W7654321")])
    _discover(root)
    new, = _json(root, "literature_items.json")
    assert new["work_id"] == old["work_id"]
    assert new["source_records"] == old["source_records"]
    assert _json(root, "paper_identity_resolution_summary.json")["identity_budget"]["new_candidates"] == 0
    report = _json(root, "literature_provider_report.json")
    assert {row["status"] for row in report["openalex_rediscoveries"]} == {"deferred_conflict"}
    assert {row["openalex_id"] for row in report["openalex_rediscoveries"]} == {ID, "w7654321"}


def test_same_title_at_another_landing_is_not_reconciled_as_the_legacy_record(tmp_path, monkeypatch):
    root = _project(tmp_path)
    write_reference_outputs(root, [_legacy_item()])
    old, = _json(root, "literature_items.json")
    _mock_online(monkeypatch, [_record(landing="https://repository.example.org/another-version")])
    _discover(root)
    items = {row["work_id"]: row for row in _json(root, "literature_items.json")}
    assert set(items) == {old["work_id"], f"openalex_id:{ID}"}
    assert items[old["work_id"]]["source_records"] == old["source_records"]


def test_rediscovery_revalidates_work_owner_and_locator_before_publication(monkeypatch):
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {"results": [_record()]})
    incoming = providers._openalex(TITLE, 10)
    existing = _legacy_item()
    _, pending, conflicts = partition_openalex_rediscoveries(incoming, [existing])
    assert len(pending) == 1 and not conflicts

    changed = _legacy_item(url="https://another.example.org/changing-source")
    for baseline in ([changed], [existing, changed]):
        reports = apply_openalex_rediscoveries(baseline, pending)
        assert reports[0]["status"] == "deferred_baseline_changed"
        assert all(not record.get("source_records") for record in baseline)


def test_repeat_rediscovery_does_not_duplicate_provenance(monkeypatch):
    monkeypatch.setattr(providers, "_get_json", lambda *args, **kwargs: {"results": [_record()]})
    incoming = providers._openalex(TITLE, 10)
    baseline = [_legacy_item()]
    _, pending, _ = partition_openalex_rediscoveries([*incoming, *incoming], baseline)
    initial = apply_openalex_rediscoveries(baseline, pending)
    repeat = apply_openalex_rediscoveries(baseline, pending)
    assert len(initial) == len(repeat) == 1
    assert initial[0]["status"] == "source_record_added"
    assert repeat[0]["status"] == "source_record_reused"
    assert len(baseline[0]["source_records"]) == 1
