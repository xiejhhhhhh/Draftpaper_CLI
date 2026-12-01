from __future__ import annotations

import io
import json
from urllib.error import HTTPError
from urllib.parse import urlsplit

import pytest

from draftpaper_cli import literature_providers as providers, literature_search as search
from draftpaper_cli.project_scaffold import create_project


@pytest.mark.parametrize("credential", [False, True])
def test_optional_openalex_key_is_only_sent_in_an_unredirected_header(monkeypatch, credential):
    key = "example-openalex-secret-for-test"
    if credential:
        monkeypatch.setenv("OPENALEX_API_KEY", f" {key} ")
    else:
        monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.delenv("OPENALEX_MAILTO", raising=False)
    requests = []

    def transport(request, *, timeout):
        requests.append(request)
        return io.BytesIO(b'{"results":[]}')

    monkeypatch.setattr(providers.urllib.request, "urlopen", transport)
    configured = next(row for row in providers.provider_status_report()["providers"] if row["id"] == "openalex")
    assert configured["credential_mode"] == ("api_key" if credential else "anonymous")
    assert configured["live_availability"] == "not_checked"
    assert not requests
    items, report = providers.search_provider_router("Regional observation quality", providers=["openalex"])
    assert items == []
    request, = requests
    assert (urlsplit(request.full_url).scheme, urlsplit(request.full_url).netloc) == ("https", "api.openalex.org")
    assert request.get_header("Authorization") == (f"Bearer {key}" if credential else None)
    assert "Authorization" not in request.headers  # urllib copies only these headers when redirecting.
    assert key not in request.full_url and "api_key=" not in request.full_url
    row = report["provider_status"][0]
    assert row["status"] == "success_empty"
    assert row["credential_mode"] == ("api_key" if credential else "anonymous")
    assert key not in json.dumps(report)


@pytest.mark.parametrize(
    ("header", "seconds"),
    [("2", 2), ("Wed, 25 Nov 2026 20:00:02 GMT", 2), (None, None), ("<invalid>", None)],
)
def test_openalex_backoff_only_resumes_after_a_known_deadline_or_new_command(monkeypatch, header, seconds):
    clock = [100.0]
    calls = []

    def openalex(query, limit):
        calls.append(query)
        if len(calls) == 1:
            headers = {} if header is None else {"Retry-After": header}
            raise HTTPError("https://api.openalex.org/works", 429, "limited", headers, None)
        return []

    monkeypatch.setattr(providers, "monotonic", lambda: clock[0], raising=False)
    monkeypatch.setattr(providers, "time", lambda: 1795636800.0, raising=False)  # 2026-11-25 20:00 UTC
    monkeypatch.setitem(providers._PROVIDERS, "openalex", openalex)
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    backoff = providers.OpenAlexSearchBackoff()

    def search_one(query, scope):
        _, report = providers.search_provider_router(query, providers=["openalex"], openalex_backoff=scope)
        return report["provider_status"][0]

    initial = search_one("first", backoff)
    assert initial["status"] == "rate_limited"
    assert initial["retry_after_seconds"] == seconds
    assert initial.get("retry_not_before_utc") == ("2026-11-25T20:00:02Z" if seconds is not None else None)
    assert initial["next_action"] == ("wait_for_retry_after" if seconds is not None else "wait_or_configure_openalex_api_key")
    clock[0] += 1
    blocked = search_one("second", backoff)
    assert blocked["status"] == "deferred_rate_limit"
    assert blocked["retry_after_seconds"] == (None if seconds is None else seconds - 1)
    assert blocked.get("retry_not_before_utc") == initial.get("retry_not_before_utc")
    clock[0] += 1
    assert search_one("third", backoff)["status"] == ("deferred_rate_limit" if seconds is None else "success_empty")
    assert search_one("new command", providers.OpenAlexSearchBackoff())["status"] == "success_empty"
    assert calls == (["first", "new command"] if seconds is None else ["first", "third", "new command"])


@pytest.mark.parametrize(
    ("reason", "message", "expected"),
    [
        ("daily_budget", "untrusted-provider-message", "daily_budget"),
        ("requests_per_second", "untrusted-provider-message", "requests_per_second"),
        ("untrusted-provider-reason", "untrusted-provider-message", None),
        ("daily_budget", "x" * 8192, None),
    ],
)
def test_openalex_read_only_rate_limit_diagnosis_keeps_only_bounded_reason(monkeypatch, reason, message, expected):
    calls = []

    def openalex(query, limit):
        calls.append(query)
        body = io.BytesIO(json.dumps({"reason": reason, "message": message}).encode())
        raise HTTPError("https://api.openalex.org/works", 429, "limited", {"Retry-After": "1800"}, body)

    monkeypatch.setitem(providers._PROVIDERS, "openalex", openalex)
    backoff = providers.OpenAlexSearchBackoff()
    for query, status in (("first", "rate_limited"), ("second", "deferred_rate_limit")):
        _, report = providers.search_provider_router(query, providers=["openalex"], openalex_backoff=backoff)
        row = report["provider_status"][0]
        assert row["status"] == status
        assert row.get("rate_limit_reason") == expected
        assert "untrusted-provider-" not in json.dumps(report)
    assert calls == ["first"]


def test_deferred_retry_delay_does_not_round_up_past_provider_limit(monkeypatch):
    clock = [248.001]
    monkeypatch.setattr(providers, "monotonic", lambda: clock[0])
    backoff = providers.ProviderSearchBackoff()
    backoff.defer(1800)
    assert backoff.pending_delay() == (True, 1800)
    clock[0] += 1.05
    assert backoff.pending_delay() == (True, 1799)
    clock[0] += 1800
    assert backoff.pending_delay() == (False, None)


@pytest.mark.parametrize("grouped", [False, True])
def test_online_project_search_defers_rate_limited_sources_independently(tmp_path, monkeypatch, grouped):
    root = create_project(root=tmp_path, idea="Regional sensor observations with irregular sampling",
                          field="computer science").path
    plan = None
    queries = []
    for name, phrase in (("calibration", "sensor calibration"), ("representation", "spectral representation"),
                         ("classification", "domain classification")):
        queries.append({
            "query_id": name,
            "group": name,
            "purpose": "method_background",
            "query": f"Sensor monitoring and irregular sampling {phrase}",
            "anchors": [["sensor monitoring"], ["irregular sampling"], [phrase]],
            "context": "introduction",
        })
    if grouped:
        plan = "queries.json"
        path = root / plan
        path.write_text(json.dumps({"queries": [{k: v for k, v in row.items() if k != "context"} for row in queries]}),
                        encoding="utf-8")
    else:
        monkeypatch.setattr(search, "build_context_search_queries", lambda *_: {"query_plan": queries})
        monkeypatch.setattr(search, "_fallback_query_plan", lambda _: [])
    openalex_calls = []
    semantic_calls = []
    crossref_calls = []

    def openalex(query, *args, **kwargs):
        openalex_calls.append(query)
        body = io.BytesIO(b'{"reason":"daily_budget","message":"untrusted-provider-message"}')
        raise HTTPError("https://api.openalex.org/works", 429, "limited", {"Retry-After": "1800"}, body)

    def semantic(query, **kwargs):
        semantic_calls.append(query)
        raise HTTPError("https://api.semanticscholar.org/graph/v1/paper/search", 429, "limited", {}, None)

    def crossref(query, **kwargs):
        crossref_calls.append(query)
        if query != queries[1]["query"]:
            return []
        return [{
            "title": "Spectral representation for sensor monitoring with irregular sampling",
            "abstract": "We develop and evaluate a spectral representation for irregular sampling in sensor monitoring.",
            "doi": "10.1000/monitoring-representation",
            "year": "2024",
            "authors": ["Ada Example"],
            "publication": "Measurement Methods",
            "source": "crossref",
        }]

    monkeypatch.setitem(providers._PROVIDERS, "openalex", openalex)
    monkeypatch.setitem(providers._PROVIDERS, "dblp", lambda *a, **k: [])
    monkeypatch.setitem(providers._PROVIDERS, "datacite", lambda *a, **k: [])
    monkeypatch.setattr(search, "search_crossref", crossref)
    monkeypatch.setattr(search, "search_arxiv", lambda *a, **k: [])
    monkeypatch.setattr(search, "search_semantic_scholar", semantic)
    monkeypatch.delenv("OPENALEX_API_KEY", raising=False)
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    monkeypatch.delenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", raising=False)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    search.search_literature_for_project(root, research_query_plan=plan, include_online=True,
                                         query=None if grouped else queries[1]["query"],
                                         fetch_policy_mode="resolve_only", enrich_code_sources=False)

    assert openalex_calls == [queries[0]["query"]]
    assert semantic_calls == [queries[0]["query"]]
    assert crossref_calls == [row["query"] for row in queries]
    report = json.loads((root / "references/literature_provider_report.json").read_text(encoding="utf-8"))
    assert report["source_mode"] == ("research_query_plan" if grouped else "live_providers")
    assert report["status"] == "success_with_items"
    assert report["partial_provider_failure"] is True
    assert [row["status"] for row in report["queries"]] == ["rate_limited", "success_with_items", "rate_limited"]
    assert all(row["partial_provider_failure"] for row in report["queries"])
    traces = [next(p for p in row["providers"] if p["provider"] == "openalex") for row in report["queries"]]
    assert [row["status"] for row in traces] == ["rate_limited", "deferred_rate_limit", "deferred_rate_limit"]
    assert traces[0]["retry_after_seconds"] == 1800
    assert traces[0]["next_action"] == traces[1]["next_action"] == "wait_for_retry_after"
    assert 0 < traces[1]["retry_after_seconds"] <= 1800
    assert traces[0]["retry_not_before_utc"].endswith("Z")
    assert len({row["retry_not_before_utc"] for row in traces}) == 1
    assert {row["rate_limit_reason"] for row in traces} == {"daily_budget"}
    assert "untrusted-provider-message" not in json.dumps(report)
    execution = next(row for row in report["provider_execution"]["providers"] if row["provider"] == "openalex")
    assert execution["statuses"] == {"deferred_rate_limit": 2, "rate_limited": 1}
    semantic_traces = [next(p for p in row["providers"] if p["provider"] == "semantic_scholar") for row in report["queries"]]
    assert [row["status"] for row in semantic_traces] == ["rate_limited", "deferred_rate_limit", "deferred_rate_limit"]
    assert all(row["retry_after_seconds"] is None for row in semantic_traces)
    assert {row["next_action"] for row in semantic_traces} == {"check_provider_rate_limit"}
    manifest = json.loads((root / "references/paper_fetch_manifest.json").read_text(encoding="utf-8"))
    assert manifest["attempted_count"] == 0


@pytest.mark.parametrize("retry_after", [None, "2"])
def test_legacy_provider_backoff_respects_deadline_and_is_not_shared_between_runs(monkeypatch, retry_after):
    clock = [10.0]
    attempts = []

    def semantic(query, **kwargs):
        attempts.append(query)
        if len(attempts) == 1:
            headers = {"Retry-After": retry_after} if retry_after is not None else {}
            raise HTTPError("https://api.semanticscholar.org/graph/v1/paper/search", 429, "limited", headers, None)
        return []

    monkeypatch.setattr(providers, "monotonic", lambda: clock[0])
    monkeypatch.setattr(search, "search_semantic_scholar", semantic)
    monkeypatch.setattr(search, "search_crossref", lambda *a, **k: [])
    monkeypatch.setattr(search, "search_arxiv", lambda *a, **k: [])
    monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
    run = {}
    def query(text, backoffs):
        return search.search_free_literature_with_outcome(text, provider_backoffs=backoffs)

    assert query("first", run)["status"] == "rate_limited"
    clock[0] += 1
    second = query("second", run)
    assert second["status"] == "rate_limited"
    assert second["providers"][0]["status"] == "deferred_rate_limit"
    assert second["providers"][0]["retry_after_seconds"] == (1 if retry_after else None)
    clock[0] += 1
    assert query("third", run)["providers"][0]["status"] == ("success_empty" if retry_after else "deferred_rate_limit")
    assert query("new run", {})["providers"][0]["status"] == "success_empty"
    assert attempts == (["first", "third", "new run"] if retry_after else ["first", "new run"])
