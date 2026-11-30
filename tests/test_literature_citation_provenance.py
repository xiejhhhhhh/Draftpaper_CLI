import json
from copy import deepcopy

import pytest

from draftpaper_cli.references import normalize_reference_item, normalize_reference_items, weight_literature_items


OBSERVED_AT = "2026-10-11T07:00:00+00:00"


def observation(value, provider="openalex", source_field="cited_by_count"):
    return {"value": value, "provider": provider, "source_field": source_field,
            "retrieved_at": OBSERVED_AT, "status": "observed"}


@pytest.mark.parametrize("count", [None, 0, 37])
def test_legacy_normalization_does_not_invent_query_time(count):
    raw = {"title": "Citation provenance fixture", "source": "openalex", "citation_count": count}
    normalized = normalize_reference_item(raw, 0)
    origin = normalized["field_provenance"]["citation_count"]
    assert origin["value"] == count and origin["provider"] == "openalex"
    assert origin["retrieved_at"] is None
    assert origin["status"] == ("not_supplied" if count is None else "reported_time_unknown")
    assert normalize_reference_item(normalized, 0)["field_provenance"]["citation_count"] == origin


def test_missing_first_origin_cannot_misattribute_a_later_known_count():
    missing = {"title": "Same paper", "doi": "10.1000/count-origin", "source": "zotero_collection",
               "field_provenance": {"citation_count": {"value": None, "provider": "zotero_collection",
                   "source_field": "citation_count", "retrieved_at": None, "status": "not_supplied"}}}
    known = {**missing, "source": "openalex", "citation_count": 37,
             "field_provenance": {"citation_count": observation(37)}}
    for rows in ([missing, known], [known, missing]):
        result = normalize_reference_items(rows)[0]
        origin = result["field_provenance"]["citation_count"]
        assert result["citation_count"] == origin["value"] == 37
        assert origin["provider"] == "openalex" and origin["retrieved_at"] == OBSERVED_AT


def test_conflicting_provider_counts_keep_selected_value_and_other_observations():
    first = {"title": "Same paper", "doi": "10.1000/count-origin", "source": "openalex", "citation_count": 0,
             "field_provenance": {"citation_count": observation(0)}}
    second = {**first, "source": "semantic_scholar", "citation_count": 37,
              "field_provenance": {"citation_count": observation(37, "semantic_scholar", "citationCount")}}
    merged = normalize_reference_items([first, second, second])[0]
    origin = merged["field_provenance"]["citation_count"]
    assert merged["citation_count"] == origin["value"] == 0
    assert origin["provider"] == "openalex"
    others = origin["alternative_observations"]
    assert len(others) == 1 and others[0] == observation(37, "semantic_scholar", "citationCount")


def test_mismatched_origin_is_preserved_but_not_reported_as_current_observation():
    raw = {"title": "Legacy origin", "citation_count": 0, "source": "manual",
           "field_provenance": {"citation_count": observation(37)}}
    original = deepcopy(raw)
    result = normalize_reference_item(raw, 0)
    origin = result["field_provenance"]["citation_count"]
    assert origin["value"] == 0 and origin["retrieved_at"] is None
    assert origin["status"] == "unbound_legacy"
    assert origin["legacy_origin"] == raw["field_provenance"]["citation_count"]
    assert raw == original


def test_zotero_fetch_time_is_only_added_on_api_retrieval(monkeypatch):
    from draftpaper_cli import zotero_adapter

    raw = {"key": "TIME001", "data": {"title": "Source time fixture", "citationCount": 0}}
    direct = zotero_adapter.zotero_item_to_reference(raw, collection_name="Fixture")
    assert direct["field_provenance"]["citation_count"]["retrieved_at"] is None
    monkeypatch.setattr(zotero_adapter, "_zotero_config", lambda: ("123", "user", "secret"))
    monkeypatch.setattr(zotero_adapter, "find_zotero_collection_key", lambda name: ("COLL001", name))
    monkeypatch.setattr(zotero_adapter, "_get_json_list", lambda *args, **kwargs: [raw])
    monkeypatch.setattr(zotero_adapter, "utc_retrieval_time", lambda: OBSERVED_AT)
    rows, _ = zotero_adapter.fetch_zotero_collection_items("Fixture")
    assert rows[0]["field_provenance"]["citation_count"] == observation(0, "zotero_collection", "citationCount")


@pytest.mark.parametrize("broken", [{"retrieved_at": "not-a-time"}, {"status": "confirmed"}, {"alternative_observations": 12}])
def test_invalid_origin_remains_a_legacy_record_without_breaking_merge(broken):
    origin = {**observation(37), **broken}
    row = {"title": "Legacy metric", "doi": "10.1000/broken-origin", "citation_count": 37,
           "field_provenance": {"citation_count": origin}}
    normalized = normalize_reference_items([row, row])[0]
    selected = normalized["field_provenance"]["citation_count"]
    assert selected["status"] == "unbound_legacy"
    assert selected["legacy_origin"] == origin
    assert selected["retrieved_at"] is None


def test_score_and_reading_views_expose_the_selected_count_origin(tmp_path):
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Citation provenance fixture", field="science").path
    paper = {"title": "Citation provenance fixture", "doi": "10.1000/visible-origin", "reference_origin": "manual",
             "citation_count": 37, "field_provenance": {"citation_count": observation(37)}}
    ranked = weight_literature_items([paper], "Citation provenance fixture")[0]
    assert ranked["score_provenance"]["citation_count_observation"] == observation(37)
    write_reference_outputs(root, [ranked])
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert model["items"][0]["citation_metric"]["retrieved_at"] == OBSERVED_AT
    for relative in ("references/review/index.html", "references/literature_summaries/index.html"):
        html = (root / relative).read_text(encoding="utf-8")
        assert "openalex" in html and OBSERVED_AT in html
        assert "获取时间" in html and "Retrieved" in html


def test_legacy_metric_diagnostics_do_not_expose_credentials_in_reading_pages(tmp_path):
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Metric diagnostic redaction", field="science").path
    paper = {"title": "Metric diagnostic redaction", "reference_origin": "manual", "citation_count": 0,
             "field_provenance": {"citation_count": {**observation(37), "api_key": "PRIVATE_METRIC_CREDENTIAL"}}}
    write_reference_outputs(root, [paper])
    outputs = [root / "references/review/model.json", root / "references/review/index.html",
               *(root / "references/literature_summaries").glob("*.html")]
    for path in outputs:
        assert "PRIVATE_METRIC_CREDENTIAL" not in path.read_text(encoding="utf-8"), path
