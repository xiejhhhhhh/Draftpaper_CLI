import io
import json

import pytest

from draftpaper_cli.references import normalize_reference_item, normalize_reference_items, weight_literature_items
from draftpaper_cli.zotero_adapter import zotero_item_to_reference


@pytest.mark.parametrize("value,expected", [(None, None), ("", None), (0, 0), ("0", 0), (23, 23), ("23", 23),
                                            (True, None), (-1, None), (1.5, None), ("not supplied", None)])
def test_normalized_citation_count_keeps_unknown_separate_from_zero(value, expected):
    item = normalize_reference_item({"title": "Count-state fixture", "citation_count": value}, 0)
    assert item["citation_count"] == expected


def test_explicit_zero_takes_precedence_over_a_secondary_count_alias():
    item = normalize_reference_item({"title": "Zero-count fixture", "citation_count": 0, "citationCount": 52}, 0)
    assert item["citation_count"] == 0


@pytest.mark.parametrize("value", [None, 0, 19])
def test_zotero_adapter_does_not_invent_unknown_citations(value):
    data = {"title": "Zotero count-state fixture", "itemType": "journalArticle", "citation_count": value}
    item = zotero_item_to_reference({"key": "ABCD1234", "data": data}, collection_name="Selected papers")
    assert item["citation_count"] == value


@pytest.mark.parametrize("count", [None, 0, 31])
@pytest.mark.parametrize("provider", ["openalex", "europe_pmc", "nasa_ads", "semantic_scholar", "crossref", "serpapi"])
def test_provider_count_absence_and_real_zero_survive_adapter(provider, count, monkeypatch):
    from draftpaper_cli import literature_providers as providers, literature_search as search

    monkeypatch.setenv("NASA_ADS_API_TOKEN", "offline-fixture")
    monkeypatch.setenv("SERPAPI_API_KEY", "offline-fixture")
    payloads = {
        "openalex": {"results": [{"title": "Count fixture", "cited_by_count": count}]},
        "europe_pmc": {"resultList": {"result": [{"title": "Count fixture", "citedByCount": count}]}},
        "nasa_ads": {"response": {"docs": [{"title": ["Count fixture"], "citation_count": count}]}},
        "semantic_scholar": {"data": [{"title": "Count fixture", "citationCount": count}]},
        "crossref": {"message": {"items": [{"title": ["Count fixture"], "is-referenced-by-count": count}]}},
        "serpapi": {"organic_results": [{"title": "Count fixture", "inline_links": {"cited_by": {"total": count}}}]},
    }
    module = providers if provider in {"openalex", "europe_pmc", "nasa_ads"} else search
    monkeypatch.setattr(module, "_get_json", lambda *a, **k: payloads[provider])
    functions = {"openalex": providers._openalex, "europe_pmc": providers._europe_pmc, "nasa_ads": providers._nasa_ads,
                 "semantic_scholar": search.search_semantic_scholar, "crossref": search.search_crossref,
                 "serpapi": search.search_serpapi}
    rows = functions[provider]("count fixture", 1)
    assert rows[0]["citation_count"] == count
    origin = rows[0]["field_provenance"]["citation_count"]
    assert origin["provider"] == ("google_scholar_serpapi" if provider == "serpapi" else provider)
    assert origin["value"] == count and origin["retrieved_at"]
    assert origin["status"] == ("not_supplied" if count is None else "observed")


@pytest.mark.parametrize("provider", ["pubmed", "dblp", "arxiv"])
def test_providers_without_citation_metrics_return_unknown(provider, monkeypatch):
    from draftpaper_cli import literature_providers as providers, literature_search as search

    if provider == "pubmed":
        replies = iter([{"esearchresult": {"idlist": ["1"]}}, {"result": {"1": {"title": "Count fixture"}}}])
        monkeypatch.setattr(providers, "_get_json", lambda *a, **k: next(replies))
        rows = providers._pubmed("fixture", 1)
    elif provider == "dblp":
        monkeypatch.setattr(providers, "_get_json", lambda *a, **k: {"result": {"hits": {"hit": [{"info": {"title": "Count fixture"}}]}}})
        rows = providers._dblp("fixture", 1)
    else:
        feed = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Count fixture</title><id>https://arxiv.org/abs/1234.5678</id></entry></feed>'
        monkeypatch.setattr(search.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(feed))
        rows = search.search_arxiv("fixture", 1)
    assert rows[0]["citation_count"] is None


def test_merging_missing_and_known_counts_is_order_independent():
    unknown = {"title": "Same scientific paper", "doi": "10.1000/count-merge", "source": "zotero_collection"}
    known = {**unknown, "source": "openalex", "citation_count": 37}
    for rows in ([unknown, known], [known, unknown]):
        merged = normalize_reference_items(rows)
        assert len(merged) == 1 and merged[0]["citation_count"] == 37


def test_ranking_marks_missing_citation_component_without_inventing_zero():
    rows = weight_literature_items([
        {"title": "Shared topic", "doi": "10.1000/unknown", "publication": "Test Journal"},
        {"title": "Shared topic", "doi": "10.1000/zero", "publication": "Test Journal", "citation_count": 0},
    ], "Shared topic")
    by_doi = {row["doi"]: row for row in rows}
    unknown, zero = by_doi["10.1000/unknown"], by_doi["10.1000/zero"]
    assert unknown["citation_authority_score"] is None
    assert unknown["score_status"]["citation_authority_score"] == "not_evaluated"
    assert unknown["score_status"]["citation_weight"] == "computed_partial"
    assert unknown["score_provenance"]["missing_inputs"] == ["citation_count"]
    assert zero["citation_authority_score"] == 0
    assert zero["score_status"]["citation_weight"] == "computed"
    assert unknown["score_context_hash"] != zero["score_context_hash"]


def test_count_and_partial_score_state_survive_registry_and_both_pages(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Shared topic", field="science").path
    item = weight_literature_items([{"title": "Shared topic", "doi": "10.1000/partial-count",
                                    "publication": "Test Journal", "reference_origin": "manual"}], "Shared topic")[0]
    write_reference_outputs(root, [item])
    canonical = project_registry_items(root)[0]
    assert canonical["citation_count"] is None
    assert canonical["score_status"]["citation_weight"] == "computed_partial"
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert model["items"][0]["scores"]["citation_weight"]["status"] == "computed_partial"
    for relative in ("references/review/index.html", "references/literature_summaries/index.html"):
        page = (root / relative).read_text(encoding="utf-8")
        assert "部分依据" in page and "Partial inputs" in page


def test_score_context_binds_same_work_measurement_and_available_component_formula():
    paper = {"title": "Shared topic", "doi": "10.1000/same-work", "publication": "Test Journal"}
    unknown = weight_literature_items([paper], "Shared topic")[0]
    known = weight_literature_items([{**paper, "citation_count": 0}], "Shared topic")[0]
    assert unknown["score_context_hash"] != known["score_context_hash"]
    assert unknown["authority_score"] == unknown["journal_score"]
    assert unknown["score_provenance"]["policy_id"] == "dpl.reference_ranking.v2"
    assert "citation_count" not in unknown["score_provenance"]["computed_from"]
    assert known["score_provenance"]["missing_inputs"] == []


def test_external_scored_import_preserves_its_values_and_policy(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Shared topic", field="science").path
    paper = {"title": "Shared topic", "doi": "10.1000/imported-score", "publication": "Test Journal",
             "authors": ["Fixture Author"], "year": "2024", "abstract": "Shared topic evidence.",
             "source": "openalex", "citation_weight": 0.7, "relevance_score": 0.9, "journal_score": 0.45,
             "score_status": {"citation_weight": "computed", "relevance_score": "computed", "journal_score": "computed"},
             "score_provenance": {"policy_id": "fixture.reviewed.v1"}, "score_context_hash": "sha256:reviewed"}
    write_reference_outputs(root, [paper], query="Shared topic")
    retained = project_registry_items(root)[0]
    for field in ("citation_weight", "relevance_score", "journal_score", "score_provenance", "score_context_hash"):
        assert retained[field] == paper[field]
    assert retained["authority_score"] is None


def test_augment_cannot_promote_an_existing_partial_score_without_refresh(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Shared topic", field="science").path
    paper = {"title": "Shared topic", "doi": "10.1000/retained-partial", "publication": "Test Journal",
             "authors": ["Fixture Author"], "year": "2024", "abstract": "Shared topic evidence.", "source": "openalex"}
    write_reference_outputs(root, [paper], query="Shared topic")
    original = project_registry_items(root)[0]
    assert original["score_status"]["citation_weight"] == "computed_partial"
    write_reference_outputs(root, [{**paper, "source": "manual", "reference_origin": "manual", "citation_weight": 0.99,
                                    "score_status": {"citation_weight": "computed"}}])
    retained = project_registry_items(root)[0]
    assert retained["citation_weight"] == original["citation_weight"]
    assert retained["score_status"]["citation_weight"] == "computed_partial"
    assert retained["score_provenance"] == original["score_provenance"]


@pytest.mark.parametrize("count", [None, 0, 27])
def test_code_lead_enrichment_preserves_the_shared_paper_count(tmp_path, count):
    from draftpaper_cli.literature_code_enrichment import enrich_literature_code_leads
    from draftpaper_cli.project_scaffold import create_project

    root = create_project(root=tmp_path, idea="Count fixture", field="science").path
    (root / "references/literature_items.json").write_text(json.dumps({"items": [{
        "title": "Count fixture", "doi": "10.1000/count-lead", "retained": True,
        "citation_count": count, "github_url": "https://github.com/example/count-fixture",
    }]}), encoding="utf-8")
    seeds = tmp_path / "github-seeds.json"
    seeds.write_text(json.dumps([{"paper_doi": "10.1000/count-lead",
                                 "html_url": "https://github.com/example/count-fixture"}]), encoding="utf-8")
    enrich_literature_code_leads(root, providers="github", github_metadata=seeds)
    records = json.loads((root / "references/code_sources.json").read_text(encoding="utf-8"))["records"]
    assert len(records) == 1
    assert records[0]["quality_signals"]["paper_citation_count"] == count
