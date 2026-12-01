"""Optional cross-discipline literature provider router.

The router deliberately returns ordinary reference dictionaries so the existing
normalization and evidence gates remain the single source of truth.  Providers
are best-effort discovery inputs; a missing credential, timeout, or malformed
response is recorded as degraded rather than treated as evidence.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic, time
from typing import Any, Callable

from .literature_identity import normalize_openalex_work_id
from .literature_metrics import retrieved_citation_fields
from .literature_provider_planner import PROVIDER_PROFILES, datacite_discovery_expression, plan_provider_ids
from .literature_research_queries import ranked_research_observations, research_work_ids


PROVIDER_MANIFEST: tuple[dict[str, Any], ...] = (
    {"id": "openalex", "disciplines": ["general", "discipline_unknown"], "languages": ["zh-CN", "en"], "roles": PROVIDER_PROFILES["openalex"]["roles"], "identifier_types": ["doi", "openalex_id"], "credential": None, "default_enabled": True},
    {"id": "pubmed", "disciplines": ["medicine", "public_health", "life_science", "ecology", "bioinformatics"], "languages": ["en"], "roles": PROVIDER_PROFILES["pubmed"]["roles"], "identifier_types": ["pmid", "doi"], "credential": None, "default_enabled": False},
    {"id": "europe_pmc", "disciplines": PROVIDER_PROFILES["europe_pmc"]["disciplines"], "languages": ["en"], "roles": PROVIDER_PROFILES["europe_pmc"]["roles"], "identifier_types": ["pmid", "pmcid", "doi"], "credential": None, "default_enabled": False},
    {"id": "dblp", "disciplines": ["computer_science", "machine_learning"], "languages": ["en"], "roles": PROVIDER_PROFILES["dblp"]["roles"], "identifier_types": ["dblp_key", "doi"], "credential": None, "default_enabled": False},
    {"id": "datacite", "disciplines": PROVIDER_PROFILES["datacite"]["disciplines"], "languages": ["en"], "roles": PROVIDER_PROFILES["datacite"]["roles"], "identifier_types": ["doi"], "credential": None, "default_enabled": False},
    {"id": "nasa_ads", "disciplines": ["astronomy", "astrophysics", "physics"], "languages": ["en"], "roles": PROVIDER_PROFILES["nasa_ads"]["roles"], "identifier_types": ["bibcode", "doi", "arxiv"], "credential": "NASA_ADS_API_TOKEN", "default_enabled": False},
)
_OPENALEX_RATE_LIMIT_REASONS = frozenset({
    "daily_budget", "first_dollar", "requests_per_second",
    "broad_boolean_query", "wide_or_filter", "semantic_search",
})
_OPENALEX_ERROR_BODY_LIMIT = 4096


def provider_failure_status(exc: Exception, *, other: str) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in {401, 403}:
            return "auth_required"
        if exc.code == 429:
            return "rate_limited"
    if isinstance(exc, TimeoutError) or isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, TimeoutError):
        return "timeout"
    return other


def provider_status_report() -> dict[str, Any]:
    providers = []
    for manifest in PROVIDER_MANIFEST:
        credential = manifest.get("credential")
        configured = True if not credential else bool(os.getenv(str(credential), "").strip())
        row = {**manifest, "configured": configured, "status": "ready" if configured else "credential_missing"}
        if manifest["id"] == "openalex":
            row.update(credential_mode="api_key" if _openalex_key() else "anonymous", live_availability="not_checked")
        providers.append(row)
    return {"schema_version": "dpl.literature_provider_router.v1", "providers": providers}


@dataclass
class ProviderSearchBackoff:
    resume_at: float = 0.0
    retry_not_before_utc: str | None = None
    rate_limit_reason: str | None = None
    retry_after_seconds: int | None = None

    def defer(self, seconds: int | None, *, reason: str | None = None) -> None:
        self.resume_at = math.inf if seconds is None else monotonic() + seconds
        self.retry_not_before_utc = _retry_deadline_utc(seconds)
        self.rate_limit_reason = reason
        self.retry_after_seconds = seconds

    def pending_delay(self) -> tuple[bool, int | None]:
        remaining = self.resume_at - monotonic()
        if remaining <= 0:
            return False, None
        if math.isinf(remaining):
            return True, None
        delay = math.ceil(remaining)
        return True, min(delay, self.retry_after_seconds) if self.retry_after_seconds is not None else delay

    def observe_limit(
        self, provider: str, exc: Exception, *, credential_mode: str = "",
    ) -> dict[str, Any]:
        seconds = _retry_after_seconds(exc)
        reason = _openalex_rate_limit_reason(exc) if provider == "openalex" else None
        self.defer(seconds, reason=reason)
        return _rate_limit_trace(provider, seconds, credential_mode, backoff=self)

    def deferred_trace(self, provider: str, *, credential_mode: str = "") -> dict[str, Any] | None:
        pending, seconds = self.pending_delay()
        return _rate_limit_trace(provider, seconds, credential_mode, backoff=self) if pending else None


OpenAlexSearchBackoff = ProviderSearchBackoff


def _retry_after_seconds(exc: Exception) -> int | None:
    if not isinstance(exc, urllib.error.HTTPError) or exc.headers is None:
        return None
    value = str(exc.headers.get("Retry-After") or "").strip()
    if not value or len(value) > 64:
        return None
    if value.isascii() and value.isdecimal():
        return int(value) if len(value) <= 9 else None
    try:
        parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is not None:
            return max(0, math.ceil(parsed.timestamp() - time()))
    except (ValueError, OverflowError, OSError):
        pass
    return None


def _openalex_key() -> str:
    return os.getenv("OPENALEX_API_KEY", "").strip()


def _retry_deadline_utc(seconds: int | None) -> str | None:
    if seconds is None:
        return None
    try:
        deadline = datetime.fromtimestamp(math.ceil(time()) + seconds, tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    return deadline.isoformat(timespec="seconds").replace("+00:00", "Z")


def _openalex_rate_limit_reason(exc: Exception) -> str | None:
    if not isinstance(exc, urllib.error.HTTPError) or exc.fp is None:
        return None
    try:
        with exc:
            body = exc.read(_OPENALEX_ERROR_BODY_LIMIT + 1)
        if len(body) > _OPENALEX_ERROR_BODY_LIMIT:
            return None
        payload = json.loads(body)
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        return None
    reason = payload.get("reason") if isinstance(payload, dict) else None
    return reason if isinstance(reason, str) and reason in _OPENALEX_RATE_LIMIT_REASONS else None


def _rate_limit_trace(
    provider: str, seconds: int | None, credential_mode: str, *, backoff: ProviderSearchBackoff,
) -> dict[str, Any]:
    if seconds is not None:
        next_action = "wait_for_retry_after"
    elif provider == "datacite":
        next_action = "check_datacite_rate_limit"
    elif provider == "openalex":
        next_action = "check_openalex_quota" if credential_mode == "api_key" else "wait_or_configure_openalex_api_key"
    else:
        next_action = "check_provider_rate_limit"
    trace: dict[str, Any] = {"retry_after_seconds": seconds, "next_action": next_action}
    if backoff.retry_not_before_utc:
        trace["retry_not_before_utc"] = backoff.retry_not_before_utc
    if backoff.rate_limit_reason:
        trace["rate_limit_reason"] = backoff.rate_limit_reason
    return trace


def _get_json(
    url: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
    timeout: int = 8, authorization: str = "", max_bytes: int | None = None,
) -> Any:
    query = f"?{urllib.parse.urlencode(params or {})}" if params else ""
    request = urllib.request.Request(
        f"{url}{query}",
        headers={"User-Agent": "Draftpaper-loop literature provider router", **(headers or {})},
    )
    if authorization:
        request.add_unredirected_header("Authorization", authorization)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read() if max_bytes is None else response.read(max_bytes + 1)
    if max_bytes is not None and len(data) > max_bytes:
        raise ValueError("Provider metadata response exceeds its byte limit")
    return json.loads(data.decode("utf-8"))


def _abstract_from_inverted_index(index: Any) -> str:
    if not isinstance(index, dict):
        return ""
    words: list[tuple[int, str]] = []
    for token, positions in index.items():
        for position in positions or []:
            try:
                words.append((int(position), str(token)))
            except (TypeError, ValueError):
                continue
    return " ".join(token for _, token in sorted(words))


def _openalex(query: str, limit: int, *, concept_search: str = "", method_search: bool = False) -> list[dict[str, Any]]:
    key = _openalex_key()
    params: dict[str, Any] = {"per-page": min(limit, 25)}
    if not key and (mailto := os.getenv("OPENALEX_MAILTO", "").strip()):
        params["mailto"] = mailto
    if concept_search:
        params["search.title_and_abstract"] = concept_search
        if method_search:
            params["sort"] = "cited_by_count:desc"
    else:
        params["search"] = query
    endpoint = "https://api.openalex.org/works"
    if key:
        payload = _get_json(endpoint, params=params, authorization=f"Bearer {key}")
    else:
        payload = _get_json(endpoint, params=params)
    results = []
    for work in (payload or {}).get("results", []) if isinstance(payload, dict) else []:
        primary = work.get("primary_location") or {}
        source = primary.get("source") or {}
        authors = [str((auth.get("author") or {}).get("display_name") or "") for auth in work.get("authorships", [])]
        native_id = normalize_openalex_work_id(work.get("id"))
        source_record = {"source_type": "online_search", "provider": "openalex", "openalex_id": native_id}
        location = {key: primary[key] for key in ("doi", "version", "is_published") if primary.get(key) is not None}
        results.append(
            {
                "title": work.get("title", ""),
                "authors": [author for author in authors if author],
                "year": work.get("publication_year", ""),
                "doi": str(work.get("doi") or "").removeprefix("https://doi.org/"),
                "openalex_id": native_id,
                "url": str(primary.get("landing_page_url") or (f"https://openalex.org/{native_id.upper()}" if native_id else "")),
                "pdf_url": str((primary.get("pdf") or {}).get("url") or ""),
                "abstract": _abstract_from_inverted_index(work.get("abstract_inverted_index")),
                "publication": str(source.get("display_name") or ""),
                "document_type": str(work.get("type") or ""),
                **retrieved_citation_fields(work.get("cited_by_count"), "openalex", "cited_by_count"),
                "source": "openalex",
                "source_type": "online_search",
                "source_provider": "openalex",
                **({"source_records": [source_record]} if native_id else {}),
                **({"openalex_location": location} if native_id and authors and all(authors) and location else {}),
            }
        )
    return results


def _datacite_author(value: Any) -> str:
    if not isinstance(value, dict):
        return ""
    given, family = value.get("givenName"), value.get("familyName")
    if (value.get("nameType") != "Organizational" and isinstance(given, str) and isinstance(family, str)
            and given.strip() and family.strip()):
        return f"{given.strip()} {family.strip()}"
    name = value.get("name")
    return name.strip() if isinstance(name, str) else ""


def _datacite(_query: str, limit: int, *, concept_search: str = "") -> list[dict[str, Any]]:
    page_size = min(limit, 10)
    if not concept_search or page_size <= 0:
        return []
    payload = _get_json(
        "https://api.datacite.org/dois",
        params={
            "query": concept_search, "resource-type-id": "preprint", "sort": "relevance", "page[size]": page_size,
            "fields[dois]": "doi,types,titles,creators,publicationYear,descriptions,publisher",
        },
        timeout=12, max_bytes=2 * 1024 * 1024,
    )
    records = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        raise ValueError("Expected a DataCite metadata list")
    results: list[dict[str, Any]] = []
    for rank, record in enumerate(records[:page_size], 1):
        attributes = record.get("attributes") if isinstance(record, dict) and record.get("type") == "dois" else None
        if not isinstance(attributes, dict):
            continue
        types = attributes.get("types")
        if not isinstance(types, dict) or types.get("resourceTypeGeneral") != "Preprint":
            continue
        doi = str(attributes.get("doi") or "").strip().lower()
        if doi != str(record.get("id") or "").strip().lower() or not re.fullmatch(r"10\.[0-9]{4,9}/[^\s?#<>\\]+", doi):
            continue
        titles = attributes.get("titles")
        title = next((value["title"].strip() for value in titles if isinstance(value, dict)
                      and isinstance(value.get("title"), str) and value["title"].strip()), "") if isinstance(titles, list) else ""
        if not title:
            continue
        creators = attributes.get("creators")
        authors = [name for value in creators if (name := _datacite_author(value))] if isinstance(creators, list) else []
        descriptions = attributes.get("descriptions")
        abstract = next((value["description"].strip() for value in descriptions if isinstance(value, dict)
                         and value.get("descriptionType") == "Abstract" and isinstance(value.get("description"), str)
                         and value["description"].strip()), "") if isinstance(descriptions, list) else ""
        year = str(attributes.get("publicationYear") or "")
        results.append({
            "title": title, "authors": authors, "year": year if re.fullmatch(r"[0-9]{4}", year) else "",
            "doi": doi, "url": f"https://doi.org/{urllib.parse.quote(doi, safe='/')}", "abstract": abstract,
            "publisher": str(attributes.get("publisher") or ""), "document_type": "preprint",
            "source": "datacite", "source_type": "online_search", "source_provider": "datacite",
            "_provider_response_rank": rank,
        })
    return results


def _pubmed(query: str, limit: int) -> list[dict[str, Any]]:
    search = _get_json(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        params={"db": "pubmed", "term": query, "retmode": "json", "retmax": min(limit, 20)},
    )
    ids = ((search or {}).get("esearchresult") or {}).get("idlist") if isinstance(search, dict) else []
    if not ids:
        return []
    summary = _get_json(
        "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi",
        params={"db": "pubmed", "id": ",".join(ids), "retmode": "json"},
    )
    records = (summary or {}).get("result") if isinstance(summary, dict) else {}
    results = []
    for rank, pmid in enumerate(ids, 1):
        data = records.get(str(pmid), {}) if isinstance(records, dict) else {}
        if not isinstance(data, dict) or not data.get("title"):
            continue
        authors = [str(author.get("name") or "") for author in data.get("authors", []) if isinstance(author, dict)]
        results.append(
            {
                "title": data.get("title", ""),
                "authors": [author for author in authors if author],
                "year": str(data.get("pubdate") or ""),
                "doi": next((str(item.get("value") or "") for item in data.get("articleids", []) if item.get("idtype") == "doi"), ""),
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                "publication": str(data.get("fulljournalname") or data.get("source") or ""),
                **retrieved_citation_fields(None, "pubmed", ""),
                "source": "pubmed",
                "source_type": "online_search",
                "source_provider": "pubmed",
                "pmid": str(pmid),
                "_provider_response_rank": rank,
            }
        )
    return results


def _europe_pmc(query: str, limit: int) -> list[dict[str, Any]]:
    payload = _get_json(
        "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
        params={"query": query, "format": "json", "pageSize": min(limit, 25), "resultType": "core"},
    )
    results = []
    for record in (payload or {}).get("resultList", {}).get("result", []) if isinstance(payload, dict) else []:
        authors = []
        author_list = (record.get("authorList") or {}).get("author", [])
        for author in author_list:
            if isinstance(author, dict):
                authors.append(str(author.get("fullName") or author.get("lastName") or ""))
        results.append(
            {
                "title": record.get("title", ""),
                "authors": [author for author in authors if author],
                "year": record.get("pubYear", ""),
                "doi": str(record.get("doi") or ""),
                "url": f"https://europepmc.org/article/{record.get('source') or 'MED'}/{record.get('id')}" if record.get("id") else "",
                "abstract": str(record.get("abstractText") or ""),
                "publication": str(record.get("journalTitle") or ""),
                **retrieved_citation_fields(record.get("citedByCount"), "europe_pmc", "citedByCount"),
                "source": "europe_pmc",
                "source_type": "online_search",
                "source_provider": "europe_pmc",
                "pmid": str(record.get("pmid") or ""),
                "pmcid": str(record.get("pmcid") or ""),
            }
        )
    return results


def _dblp(query: str, limit: int) -> list[dict[str, Any]]:
    payload = _get_json("https://dblp.org/search/publ/api", params={"q": query, "format": "json", "h": min(limit, 20)})
    hits = (((payload or {}).get("result") or {}).get("hits") or {}).get("hit", []) if isinstance(payload, dict) else []
    results = []
    for rank, hit in enumerate(hits, 1):
        info = hit.get("info") if isinstance(hit, dict) else {}
        if not isinstance(info, dict) or not info.get("title"):
            continue
        authors = [str(author.get("text") or "") for author in (info.get("authors") or {}).get("author", [])] if isinstance(info.get("authors"), dict) else []
        results.append(
            {
                "title": str(info.get("title") or "").rstrip("."),
                "authors": [author for author in authors if author],
                "year": str(info.get("year") or ""),
                "doi": str(info.get("doi") or ""),
                "url": str(info.get("ee") or info.get("url") or ""),
                "publication": str(info.get("venue") or ""),
                **retrieved_citation_fields(None, "dblp", ""),
                "source": "dblp",
                "source_type": "online_search",
                "source_provider": "dblp",
                "_provider_response_rank": rank,
            }
        )
    return results


def _nasa_ads(query: str, limit: int) -> list[dict[str, Any]]:
    token = os.getenv("NASA_ADS_API_TOKEN", "").strip()
    if not token:
        return []
    payload = _get_json(
        "https://api.adsabs.harvard.edu/v1/search/query",
        params={"q": query, "fl": "bibcode,title,author,year,doi,abstract,pub,citation_count,property", "rows": min(limit, 20)},
        headers={"Authorization": f"Bearer {token}"},
    )
    results = []
    for record in ((payload or {}).get("response") or {}).get("docs", []) if isinstance(payload, dict) else []:
        dois = record.get("doi") or []
        if isinstance(dois, str):
            dois = [dois]
        results.append(
            {
                "title": " ".join(record.get("title") or []),
                "authors": record.get("author") or [],
                "year": record.get("year") or "",
                "doi": dois[0] if dois else "",
                "url": f"https://ui.adsabs.harvard.edu/abs/{record.get('bibcode')}/abstract" if record.get("bibcode") else "",
                "abstract": record.get("abstract") or "",
                "publication": record.get("pub") or "",
                **retrieved_citation_fields(record.get("citation_count"), "nasa_ads", "citation_count"),
                "source": "nasa_ads",
                "source_type": "online_search",
                "source_provider": "nasa_ads",
                "bibcode": record.get("bibcode") or "",
            }
        )
    return results


_PROVIDERS: dict[str, Callable[[str, int], list[dict[str, Any]]]] = {
    "openalex": _openalex,
    "pubmed": _pubmed,
    "europe_pmc": _europe_pmc,
    "dblp": _dblp,
    "datacite": _datacite,
    "nasa_ads": _nasa_ads,
}


def search_provider_router(
    query: str,
    *,
    limit: int = 10,
    providers: list[str] | None = None,
    query_contract: dict[str, Any] | None = None,
    openalex_backoff: OpenAlexSearchBackoff | None = None,
    datacite_backoff: ProviderSearchBackoff | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    manifest_ids = [manifest["id"] for manifest in PROVIDER_MANIFEST]
    if providers is not None:
        selected = list(providers)
        decisions = {provider_id: ("planned" if provider_id in selected else "not_selected") for provider_id in manifest_ids}
    elif query_contract:
        selected, decisions = plan_provider_ids(query_contract, manifest_ids)
    else:
        selected = [manifest["id"] for manifest in PROVIDER_MANIFEST if manifest.get("default_enabled")]
        decisions = {provider_id: ("planned" if provider_id in selected else "skipped_default_disabled") for provider_id in manifest_ids}
    items: list[dict[str, Any]] = []
    statuses = []
    research = (query_contract or {}).get("research_provider_query")
    datacite_expression = datacite_discovery_expression(query_contract or {})
    execution_order = [*selected, *(provider_id for provider_id in manifest_ids if provider_id not in selected)]
    for provider_id in execution_order:
        if provider_id not in selected:
            statuses.append({"provider": provider_id, "status": decisions.get(provider_id, "not_selected"), "item_count": 0})
            continue
        if provider_id == "datacite" and not datacite_expression:
            statuses.append({"provider": provider_id, "status": "skipped_non_method_discovery", "item_count": 0})
            continue
        function = _PROVIDERS.get(provider_id)
        if function is None:
            statuses.append({"provider": provider_id, "status": "unknown_provider", "item_count": 0})
            continue
        manifest = next((entry for entry in PROVIDER_MANIFEST if entry["id"] == provider_id), {})
        credential = manifest.get("credential")
        if credential and not os.getenv(str(credential), "").strip():
            statuses.append({"provider": provider_id, "status": "credential_missing", "item_count": 0})
            continue
        concept_search = str(research.get("expression") or "") if provider_id == "openalex" and isinstance(research, dict) else ""
        search_trace: dict[str, Any] = (
            {"query_variant": "declared_concepts", "query_expression": concept_search,
             "sort": "cited_by_count:desc" if research.get("method") else "relevance"}
            if concept_search and isinstance(research, dict) else
            {"query_variant": "declared_query"} if isinstance(research, dict) else {}
        )
        if provider_id == "openalex":
            search_trace["credential_mode"] = "api_key" if _openalex_key() else "anonymous"
        elif provider_id == "datacite":
            search_trace = {"query_variant": "declared_concepts", "query_expression": datacite_expression, "sort": "relevance"}
        backoff = {"openalex": openalex_backoff, "datacite": datacite_backoff}.get(provider_id)
        credential_mode = str(search_trace.get("credential_mode") or "")
        if backoff is not None and (trace := backoff.deferred_trace(provider_id, credential_mode=credential_mode)) is not None:
            statuses.append({
                "provider": provider_id, "status": "deferred_rate_limit", "item_count": 0, **search_trace, **trace,
            })
            continue
        try:
            options: dict[str, Any] = {}
            if concept_search and isinstance(research, dict):
                options = {"concept_search": concept_search, "method_search": bool(research.get("method"))}
            elif provider_id == "datacite":
                options = {"concept_search": datacite_expression}
            found = function(query, min(limit, 20), **options)
            if isinstance(research, dict):
                found = [{**item, "source_provider": provider_id} for item in found[:min(limit, 20)]]
                search_trace["ranked_work_ids"] = research_work_ids(found)
                search_trace["ranked_observations"] = ranked_research_observations(found)
            items.extend(found)
            statuses.append({"provider": provider_id, "status": "loaded" if found else "success_empty", "item_count": len(found), **search_trace})
        except Exception as exc:  # provider failures are a normal degraded mode
            failure = provider_failure_status(exc, other="degraded")
            if failure == "rate_limited" and provider_id in {"openalex", "datacite"}:
                limit_state = backoff if backoff is not None else ProviderSearchBackoff()
                search_trace.update(limit_state.observe_limit(provider_id, exc, credential_mode=credential_mode))
            elif failure == "auth_required" and provider_id == "openalex":
                search_trace["next_action"] = "check_openalex_api_key" if _openalex_key() else "configure_openalex_api_key"
            statuses.append({"provider": provider_id, "status": failure,
                             "item_count": 0, "error_type": type(exc).__name__, **search_trace})
    return items, {
        "schema_version": "dpl.literature_provider_router.v1",
        "query": query,
        "selected_providers": selected,
        "execution_plan": decisions,
        "provider_status": statuses,
        "item_count": len(items),
        "degraded": any(status.get("status") in {
            "degraded", "credential_missing", "auth_required", "rate_limited", "deferred_rate_limit", "timeout",
        } for status in statuses),
    }


def aggregate_provider_runs(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Collapse legacy and specialized router reports into one auditable view."""
    by_provider: dict[str, dict[str, Any]] = {}
    for report in reports:
        if not isinstance(report, dict):
            continue
        rows = report.get("provider_status") or report.get("providers") or []
        for row in rows:
            if not isinstance(row, dict):
                continue
            provider = str(row.get("provider") or row.get("id") or "unknown")
            target = by_provider.setdefault(provider, {"provider": provider, "runs": 0, "statuses": {}, "returned_count": 0})
            status = str(row.get("status") or "unknown")
            target["runs"] += 1
            target["statuses"][status] = int(target["statuses"].get(status, 0)) + 1
            target["returned_count"] += int(row.get("item_count") or 0)
    return {
        "schema_version": "dpl.literature_provider_execution.v2",
        "run_count": len(reports),
        "providers": sorted(by_provider.values(), key=lambda item: item["provider"]),
        "policy": "provider_success_does_not_imply_topic_relevance",
    }
