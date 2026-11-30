from __future__ import annotations

import io
import json
from urllib.error import HTTPError

import pytest

from draftpaper_cli import literature_providers as providers, literature_search as search
from draftpaper_cli.literature_research_queries import provider_contract_for_query
from draftpaper_cli.project_scaffold import create_project


METHOD = {
    "query_id": "irregular-calibration",
    "group": "measurement",
    "purpose": "method_background",
    "query": "spectral calibration for irregular sensor sampling",
    "anchors": [
        ["spectral calibration", "wavelength correction", "\u5149\u8c31\u6821\u51c6"],
        ["irregular sampling", "uneven intervals"],
    ],
}
CONTRACT = {"discipline_hypotheses": ["physics"], "languages": ["en"], "roles": ["method"]}
ENDPOINT = "https://api.datacite.org/dois"
ABSTRACT = "We propose a spectral calibration method for irregular sampling and evaluate it across sensor observations."


def _record(doi="10.1000/calibration", **overrides):
    return {
        "type": "dois",
        "id": doi,
        "attributes": {
            "doi": doi,
            "types": {"resourceTypeGeneral": "Preprint"},
            "titles": [{"title": "Spectral calibration for irregular sampling"}],
            "publicationYear": 2025,
            "creators": [
                {"name": "Example, Ada", "givenName": "Ada", "familyName": "Example", "nameType": "Personal"},
                {"name": "Sensor Methods Consortium", "nameType": "Organizational"},
            ],
            "descriptions": [
                {"descriptionType": "Other", "description": "Registration notes should not become abstract text."},
                {"descriptionType": "Abstract", "description": ABSTRACT},
            ],
            "publisher": "Test Preprints",
            "version": "3",
            "citationCount": 100,
            "url": "https://example.invalid/wrong-document.pdf",
            **overrides,
        },
    }


def _status(report, provider="datacite"):
    return next(row for row in report["provider_status"] if row["provider"] == provider)


def test_source_request_uses_only_declared_concepts_and_caps_one_page(monkeypatch):
    calls = []

    def metadata(url, **kwargs):
        calls.append((url, kwargs))
        return {"data": []}

    monkeypatch.setattr(providers, "_get_json", metadata)
    query = {**METHOD, "anchors": [*METHOD["anchors"], ["secondary calibration procedure"]],
             "discovery_anchor_groups": [1, 2]}
    contract = provider_contract_for_query(CONTRACT, query)
    _, report = providers.search_provider_router(query["query"], providers=["datacite"], query_contract=contract, limit=30)
    a = '"spectral calibration" OR "wavelength correction"'
    b = '"irregular sampling" OR "uneven intervals"'
    expected = f"(titles.title:({a}) OR descriptions.description:({a})) AND (titles.title:({b}) OR descriptions.description:({b}))"
    url, options = calls[0]
    assert len(calls) == 1 and url == ENDPOINT
    assert options["params"]["query"] == expected
    assert options["params"]["page[size]"] == 10
    assert options["params"]["resource-type-id"] == "preprint"
    assert options["params"]["sort"] == "relevance"
    assert options["max_bytes"] == 2 * 1024 * 1024 and options["timeout"] == 12
    assert "authorization" not in options and "page[number]" not in options["params"]
    assert _status(report) == {
        "provider": "datacite", "status": "success_empty", "item_count": 0,
        "query_variant": "declared_concepts", "query_expression": expected,
        "sort": "relevance", "ranked_work_ids": [], "ranked_observations": [],
    }


def test_records_keep_wire_rank_and_abstract_but_not_registration_version_or_metric(monkeypatch):
    conflicting = _record()
    conflicting["id"] = "10.1000/not-calibration"
    accepted = _record("10.48550/arxiv.2501.00000")
    monkeypatch.setattr(providers, "_get_json", lambda *a, **k: {"data": [
        conflicting, _record(types={"resourceTypeGeneral": "Dataset"}), accepted,
        _record("doi with no stable identifier"), _record("10.1000/no-title", titles=[]),
        _record("10.1000/no-abstract", descriptions=[{"descriptionType": "Other", "description": ABSTRACT}]),
    ]})
    contract = provider_contract_for_query(CONTRACT, METHOD)
    items, report = providers.search_provider_router(METHOD["query"], providers=["datacite"], query_contract=contract)
    row, no_abstract = items
    assert row["doi"] == "10.48550/arxiv.2501.00000"
    assert row["authors"] == ["Ada Example", "Sensor Methods Consortium"] and str(row["year"]) == "2025"
    assert row["abstract"] == ABSTRACT and no_abstract["abstract"] == ""
    assert row["url"] == "https://doi.org/10.48550/arxiv.2501.00000"
    assert not any(row.get(field) for field in ("pdf_url", "arxiv_version", "document_version", "citation_count"))
    assert _status(report)["ranked_observations"] == [
        {"rank": 3, "work_id": "doi:10.48550/arxiv.2501.00000"},
        {"rank": 6, "work_id": "doi:10.1000/no-abstract"},
    ]


@pytest.mark.parametrize("scope, reason", [
    (None, "skipped_non_method_discovery"),
    ({**METHOD, "purpose": "primary_evidence"}, "skipped_non_method_discovery"),
    ({**METHOD, "query": "\u4e0d\u89c4\u5219\u4f20\u611f\u91c7\u6837"}, "skipped_non_method_discovery"),
    ({**METHOD, "anchors": [METHOD["anchors"][0], ["\u4e0d\u89c4\u5219\u91c7\u6837"]]},
     "skipped_non_method_discovery"),
    ({**METHOD, "anchors": [[f"{i} " + "a" * 95 for i in range(n, n + 8)] for n in range(0, 48, 8)]},
     "skipped_non_method_discovery"),
])
def test_explicit_source_selection_cannot_bypass_query_scope(monkeypatch, scope, reason):
    calls = []
    monkeypatch.setattr(providers, "_get_json", lambda *a, **k: calls.append(a))
    contract = provider_contract_for_query(CONTRACT, scope) if scope else CONTRACT
    items, report = providers.search_provider_router(METHOD["query"], providers=["datacite"], query_contract=contract)
    assert not items and not calls
    assert _status(report)["status"] == reason and not report["degraded"]
    assert "datacite" not in providers.plan_provider_ids(contract, ("datacite",))[0]


def test_oversize_or_wrong_response_envelope_is_degraded_not_empty(monkeypatch):
    class BoundedResponse(io.BytesIO):
        def read(self, amount=-1):
            reads.append(amount)
            return super().read(amount)

    contract = provider_contract_for_query(CONTRACT, METHOD)
    reads = []
    cap = 2 * 1024 * 1024
    oversized = b" " * (cap + 1)
    for payload in (oversized, b'{"errors":[]}'):
        monkeypatch.setattr(providers.urllib.request, "urlopen", lambda *a, **k: BoundedResponse(payload))
        _, report = providers.search_provider_router(METHOD["query"], providers=["datacite"], query_contract=contract)
        assert _status(report)["status"] == "degraded" and report["degraded"]
    assert reads == [cap + 1, cap + 1]


def test_datacite_429_is_deferred_only_for_datacite_until_retry_after(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(providers, "monotonic", lambda: now[0])
    calls = []

    def metadata(url, **kwargs):
        calls.append(url)
        if url == ENDPOINT and calls.count(ENDPOINT) == 1:
            raise HTTPError(url, 429, "limited", {"Retry-After": "30"}, None)
        return {"data": [], "results": []}

    monkeypatch.setattr(providers, "_get_json", metadata)
    backoff = providers.ProviderSearchBackoff()
    contract = provider_contract_for_query(CONTRACT, METHOD)

    def run():
        return providers.search_provider_router(METHOD["query"], providers=["openalex", "datacite"],
                                                query_contract=contract, datacite_backoff=backoff)[1]

    first = run()
    assert _status(first)["status"] == "rate_limited"
    assert _status(first)["retry_after_seconds"] == 30 and first["degraded"]
    now[0] += 10
    second = run()
    assert _status(second)["status"] == "deferred_rate_limit"
    assert _status(second)["retry_after_seconds"] == 20 and second["degraded"]
    assert _status(second, "openalex")["status"] == "success_empty"
    assert calls.count(ENDPOINT) == 1 and len(calls) == 3
    now[0] += 20
    assert _status(run())["status"] == "success_empty"
    assert calls.count(ENDPOINT) == 2 and len(calls) == 5


def test_grouped_project_routes_metadata_through_normal_context_only_gates(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea=METHOD["query"], field="physics").path
    plan = root / "queries.json"
    plan.write_text(json.dumps({"queries": [METHOD]}), encoding="utf-8")
    calls = []

    def metadata(url, **kwargs):
        calls.append(url)
        assert url == ENDPOINT
        return {"data": [_record()]}

    monkeypatch.setattr(providers, "_get_json", metadata)
    for name in ("openalex", "nasa_ads", "dblp", "europe_pmc", "pubmed"):
        monkeypatch.setitem(providers._PROVIDERS, name, lambda *a, **k: [])
    monkeypatch.setattr(search, "search_free_literature", lambda *a, **k: [])
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    monkeypatch.delenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", raising=False)
    with pytest.raises(ValueError, match="requires --include-online"):
        search.search_literature_for_project(root, research_query_plan=plan.name, include_online=False)
    assert not calls

    search.search_literature_for_project(root, research_query_plan=plan.name, include_online=True,
                                         fetch_policy_mode="resolve_only", enrich_code_sources=False)
    refs = root / "references"
    report = json.loads((refs / "literature_provider_report.json").read_text(encoding="utf-8"))
    trace = next(row for row in report["queries"][0]["providers"] if row["provider"] == "datacite")
    assert calls == [ENDPOINT] and trace["ranked_observations"] == [{"rank": 1, "work_id": "doi:10.1000/calibration"}]
    row, = json.loads((refs / "literature_items.json").read_text(encoding="utf-8"))
    assert row["work_id"] == "doi:10.1000/calibration"
    assert row["postfetch_state"] == "accepted_context_only"
    assert {source["provider"] for source in row["source_records"]} == {"datacite"}
    assert json.loads((refs / "paper_fetch_manifest.json").read_text(encoding="utf-8"))["attempted_count"] == 0
