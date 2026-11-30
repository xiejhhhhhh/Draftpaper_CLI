"""Stable, source-independent identities for literature works and attachments."""

from __future__ import annotations

import re
from typing import Any


IDENTIFIER_FIELDS = ("doi", "pmid", "pmcid", "arxiv_id", "bibcode", "openalex_id")
ARXIV_DOI_PREFIX = "10.48550/arxiv."
ARXIV_TOKEN = r"(?P<arxiv_id>[0-9]{4}\.[0-9]{4,5}|[a-z.-]+/[0-9]{7})(?P<arxiv_version>v[1-9][0-9]*)?"
_OPENALEX_WORK_ID = re.compile(r"(?:https://openalex\.org/)?(?:works/)?(w[1-9][0-9]{0,18})", re.ASCII)


def normalize_openalex_work_id(value: Any) -> str:
    """Return the short work ID, not an author ID or a generic locator."""
    match = _OPENALEX_WORK_ID.fullmatch(value.strip().lower()) if isinstance(value, str) else None
    return match[1] if match else ""


def observed_openalex_work_id(item: dict[str, Any]) -> str:
    native_id = normalize_openalex_work_id(item.get("openalex_id"))
    if native_id and any(
        isinstance(row, dict) and row.get("provider") == "openalex"
        and normalize_openalex_work_id(row.get("openalex_id")) == native_id
        for row in item.get("source_records") or []
    ):
        return native_id
    return ""


def _clean_identifier(value: Any) -> str:
    cleaned = str(value or "").strip().casefold()
    cleaned = re.sub(r"^(https?://(doi\.org/|arxiv\.org/abs/))", "", cleaned)
    return re.sub(r"\s+", "", cleaned)


def _clean_identity_text(value: Any) -> str:
    return re.sub(r"[^\w]+", " ", str(value or "").casefold(), flags=re.UNICODE).strip()


def canonical_work_id(item: dict[str, Any]) -> str:
    """Return a deterministic work identity, excluding local file identity."""
    explicit = str(item.get("work_id") or item.get("canonical_work_id") or "").strip()
    if explicit:
        return explicit
    for field in IDENTIFIER_FIELDS:
        value = _clean_identifier(item.get(field))
        if value:
            return f"{field}:{value}"
    title = _clean_identity_text(item.get("title"))
    authors = item.get("authors") or []
    first_author = _clean_identity_text(authors[0] if authors else "")
    year = str(item.get("year") or "").strip()
    return f"title:{title}|author:{first_author}|year:{year}" if title else ""


def identity_strength(item: dict[str, Any]) -> str:
    if str(item.get("work_id") or item.get("canonical_work_id") or "").strip():
        return "explicit"
    for field in IDENTIFIER_FIELDS:
        if _clean_identifier(item.get(field)):
            return field
    if str(item.get("title") or "").strip():
        return "title_author_year"
    return "unresolved"


def identity_aliases(item: dict[str, Any]) -> list[str]:
    """Return identifiers that can explain a merge without changing the work ID."""
    aliases: list[str] = []
    for field in IDENTIFIER_FIELDS:
        value = _clean_identifier(item.get(field))
        if value:
            aliases.append(f"{field}:{value}")
    local_id = str(item.get("local_document_id") or item.get("local_file_id") or "").strip()
    if local_id:
        aliases.append(f"local_artifact:{local_id}")
    return aliases
