"""Re-observe OpenAlex metadata without re-keying a legacy work or its evidence."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any
from urllib.parse import urlsplit

from .literature_identity import IDENTIFIER_FIELDS, canonical_work_id, normalize_openalex_work_id, observed_openalex_work_id
from .literature_research_queries import is_non_paper_observation


_LocatorKey = tuple[str, str, tuple[str, ...], str]
OpenAlexRediscovery = tuple[str, dict[str, Any]]


def _locator_key(item: dict[str, Any]) -> _LocatorKey | None:
    if str(item.get("source_provider") or item.get("source") or "") != "openalex":
        return None
    if (item.get("document_version") or item.get("arxiv_version") or item.get("doi_normalized")
            or any(item.get(field) for field in IDENTIFIER_FIELDS if field != "openalex_id")
            or is_non_paper_observation(item)):
        return None
    location = str(item.get("url") or "").strip()
    try:
        url = urlsplit(location)
        if url.scheme not in ("https", "http") or not url.hostname or not url.path.strip("/") or url.username or url.password:
            return None
    except ValueError:
        return None
    raw_authors = item.get("authors")
    if not isinstance(raw_authors, list) or not all(isinstance(author, str) and author.strip() for author in raw_authors):
        return None
    authors = tuple(" ".join(author.casefold().split()) for author in raw_authors)
    title = " ".join(str(item.get("title") or "").casefold().split())
    year = str(item.get("year") or "").strip()
    return (location, title, authors, year) if title and authors and re.fullmatch(r"[0-9]{4}", year) else None


def _known_openalex_ids(item: dict[str, Any]) -> set[str]:
    values = [item.get("openalex_id")]
    values.extend(row.get("openalex_id") for row in item.get("source_records") or []
                  if isinstance(row, dict) and row.get("provider") == "openalex")
    return {native_id for raw in values if (native_id := normalize_openalex_work_id(raw))}


def partition_openalex_rediscoveries(
    candidates: list[dict[str, Any]], baseline: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[OpenAlexRediscovery], list[dict[str, str]]]:
    """Set aside repeat observations for metadata-only publication, before any fetch."""
    legacy: dict[_LocatorKey, list[dict[str, Any]]] = defaultdict(list)
    owners: dict[str, set[str]] = defaultdict(set)
    owner_count: Counter[str] = Counter()
    for item in baseline:
        key = canonical_work_id(item)
        owner_count[key] += 1
        if key.startswith("title:") and (locator := _locator_key(item)):
            legacy[locator].append(item)
        for native_id in _known_openalex_ids(item):
            owners[native_id].add(key)
    if not legacy:
        return candidates, [], []
    observations = [
        (item, native_id, _locator_key(item) if native_id and not item.get("reference_origin") else None)
        for item in candidates if isinstance(item, dict)
        for native_id in (observed_openalex_work_id(item),)
    ]
    by_locator: dict[_LocatorKey, set[str]] = defaultdict(set)
    by_identifier: dict[str, set[_LocatorKey]] = defaultdict(set)
    conflicted: set[str] = set()
    for item, native_id, locator in observations:
        if native_id and (locator is None or item.get("provider_observation_conflict")
                          or canonical_work_id(item) != f"openalex_id:{native_id}"):
            conflicted.add(native_id)
        if locator:
            by_locator[locator].add(native_id)
            by_identifier[native_id].add(locator)

    pending: list[OpenAlexRediscovery] = []
    unmatched: list[dict[str, Any]] = []
    diagnostics: list[dict[str, str]] = []
    for item, native_id, locator in observations:
        if locator is None or not (matches := legacy.get(locator)):
            unmatched.append(item)
            continue
        target = canonical_work_id(matches[0]) if len(matches) == 1 else ""
        if (not target or owner_count[target] != 1 or native_id in conflicted
                or len(by_locator[locator]) != 1 or len(by_identifier[native_id]) != 1
                or bool(_known_openalex_ids(matches[0]) - {native_id}) or bool(owners[native_id] - {target})):
            details = {"openalex_id": native_id, "work_id": target, "status": "deferred_conflict"}
            if details not in diagnostics:
                diagnostics.append(details)
        else:
            pending.append((target, item))
    return unmatched, pending, diagnostics


def apply_openalex_rediscoveries(
    baseline: list[dict[str, Any]], observations: list[OpenAlexRediscovery],
) -> list[dict[str, str]]:
    if not observations:
        return []
    # The library may have changed between discovery and the write lock.
    _, current, _ = partition_openalex_rediscoveries([item for _, item in observations], baseline)
    approved = {(key, observed_openalex_work_id(item)) for key, item in current}
    baseline_by_key = {canonical_work_id(item): item for item in baseline}
    outcomes = {}
    for key, item in observations:
        native_id = observed_openalex_work_id(item)
        if (key, native_id) in outcomes:
            continue
        status = "deferred_baseline_changed"
        if (key, native_id) in approved:
            target = baseline_by_key[key]
            sources = list(target.get("source_records") or [])
            record = {"source_type": "online_search", "provider": "openalex", "openalex_id": native_id,
                      "binding_basis": "exact_provider_landing_title_authors_year"}
            if record not in sources:
                target["source_records"] = [*sources, record]
                status = "source_record_added"
            else:
                status = "source_record_reused"
        outcomes[key, native_id] = {"work_id": key, "openalex_id": native_id, "status": status}
    return list(outcomes.values())
