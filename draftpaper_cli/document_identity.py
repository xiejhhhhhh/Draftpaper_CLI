"""Conservative PDF-to-reference work identity resolution."""

from __future__ import annotations

import difflib
import hashlib
import re
import unicodedata
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .literature_identity import ARXIV_DOI_PREFIX, ARXIV_TOKEN, canonical_work_id, identity_aliases

DOCUMENT_IDENTITY_POLICY = "frontmatter_primary_identity_verified_input_v4"
ARXIV_VERSION_REVIEW_ISSUES = frozenset({
    "preprint_expected_identity_incomplete", "preprint_version_unverified", "preprint_version_conflict",
})
_ARXIV_STAMP = re.compile(
    rf"arxiv\s*:\s*{ARXIV_TOKEN}(?:\s+\[[a-z][a-z0-9.-]*\]"
    r"(?:\s+(?P<date>[0-9]{1,2}\s+[a-z]{3}\s+[0-9]{4}))?)?", re.I,
)


def document_id(path: str | Path) -> str:
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return f"sha256:{digest}"


def _work_id(item: dict[str, Any]) -> str:
    return canonical_work_id(item)


def reference_work_id(item: dict[str, Any]) -> str:
    return _work_id(item)


def expected_arxiv_attachment(item: Mapping[str, Any]) -> dict[str, str] | None:
    """Read explicit preprint version metadata, not an attachment filename."""
    native = str(item.get("arxiv_id") or "").strip().casefold().removeprefix("arxiv:")
    doi = str(item.get("doi") or "").strip().casefold().removeprefix("https://doi.org/").removeprefix("doi:")
    tokens = [native, doi.removeprefix(ARXIV_DOI_PREFIX) if doi.startswith(ARXIV_DOI_PREFIX) else ""]
    parsed = [match for token in tokens if (match := re.fullmatch(ARXIV_TOKEN, token))]
    versions = {match["arxiv_version"] for match in parsed if match["arxiv_version"]}
    field = str(item.get("arxiv_version") or "").strip().casefold()
    if field:
        versions.add(field)
    if not versions:
        return None
    ids = {match["arxiv_id"] for match in parsed}
    version = next(iter(versions)) if len(versions) == 1 else ""
    return {"arxiv_id": next(iter(ids)) if len(ids) == 1 else "", "arxiv_version": version}


def arxiv_attachment_issue(item: Mapping[str, Any], observed: Any) -> str:
    expected = expected_arxiv_attachment(item)
    if expected is None:
        return ""
    if not expected["arxiv_id"] or not re.fullmatch(r"v[1-9][0-9]*", expected["arxiv_version"]):
        return "preprint_expected_identity_incomplete"
    if not isinstance(observed, Mapping) or not observed.get("arxiv_id") or not observed.get("arxiv_version"):
        return "preprint_version_unverified"
    return "" if observed == expected else "preprint_version_conflict"


def registered_arxiv_work_ids(items: list[dict[str, Any]], content_sha256: str) -> set[str]:
    """Locate version expectations for exact registered bytes, without trusting them as proof."""
    token = content_sha256.removeprefix("sha256:").casefold()
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        return set()
    return {
        _work_id(item) for item in items
        if any(str(item.get(key) or "").removeprefix("sha256:").casefold() == token
               for key in ("local_document_id", "local_file_id"))
        and expected_arxiv_attachment(item) is not None
    }


def _preprint_stamps(front: str, first_page: str) -> set[tuple[str, str]]:
    stamps: set[tuple[str, str]] = set()
    for text, require_date in ((front, False), (first_page[len(front):], True)):
        for line in text.splitlines():
            match = _ARXIV_STAMP.fullmatch(line.strip())
            if match and (not require_date or match["date"]):
                stamps.add((match["arxiv_id"].casefold(), (match["arxiv_version"] or "").casefold()))
    return stamps


def _title_key(text: str) -> str:
    """Compare formatting-independent titles, not arbitrary body passages."""
    return "".join(char for char in unicodedata.normalize("NFKC", text).casefold() if char.isalnum())


def _front_title_windows(front: str) -> list[str]:
    lines = [line.strip() for line in front.splitlines()[:30] if line.strip()]
    return [
        _title_key(" ".join(lines[start:start + width]))
        for start in range(len(lines))
        for width in range(1, min(6, len(lines) - start) + 1)
    ]


def _secondary_doi_prefix(prefix: str) -> bool:
    """Only an explicit local resource label establishes a secondary DOI."""
    return bool(re.fullmatch(
        r"\s*(?:dataset|data|supplement(?:ary|al)?(?:\s+(?:data|material|information))?|"
        r"supporting\s+information|code|software)"
        r"\s*(?:link|doi|url|repository)?\s*[:：]\s*(?:https?://(?:dx\.)?doi\.org/)?",
        prefix, flags=re.I,
    ))


def pdf_identity_front_page(text: str) -> str:
    return re.split(
        r"(?im)^\s*(?:\d+[.\s]+)?(?:references|bibliography|参考文献)\s*[:.]?\s*$",
        text.split("\f", 1)[0][:8000], maxsplit=1,
    )[0]


def primary_pdf_dois(
    text: str, *, front_end: int, title_dois: set[str] | None = None, explicit_only: bool = False,
) -> set[str]:
    """Allow primary identifier lines/footers, not post-abstract narrative citations."""
    observed: set[str] = set()
    text = text.casefold()
    for identifier in re.finditer(r"\b10\.\d{4,9}/[-._;()/:a-z0-9]+", text, flags=re.I):
        doi = identifier.group().rstrip(".,;")
        prefix = text[text.rfind("\n", 0, identifier.start()) + 1:identifier.start()]
        if explicit_only or identifier.start() >= front_end:
            suffix = text[identifier.end():].partition("\n")[0].strip(" \t\r.,;")
            labelled = re.fullmatch(r"\s*doi\s*[:：]?\s*(?:https?://(?:dx\.)?doi\.org/)?", prefix)
            standalone = re.fullmatch(r"\s*(?:https?://(?:dx\.)?doi\.org/)?", prefix)
            if (explicit_only and suffix) or not (labelled or standalone and not suffix):
                continue
        if (title_dois and doi in title_dois) or not _secondary_doi_prefix(prefix):
            observed.add(doi)
    return observed


def resolve_work_identity(
    project: str | Path, text: str, *, input_document_id: str, explicit_work_id: str | None = None,
    pending_work: dict[str, Any] | None = None,
) -> dict[str, Any]:
    from .references import _load_existing_literature_items

    items = _load_existing_literature_items(Path(project) / "references")
    if pending_work is not None:
        if _work_id(pending_work) != explicit_work_id or any(_work_id(item) == explicit_work_id for item in items):
            raise ValueError("Pending document must match one work outside the current registry")
        items.append(pending_work)
    input_hash = input_document_id.removeprefix("sha256:").casefold()
    registered_preprints = registered_arxiv_work_ids(items, input_hash)
    # Only front matter can establish identity. A DOI in cited references
    # describes another work, not the document being parsed.
    identifier_front = pdf_identity_front_page(str(text or ""))
    front = re.split(
        r"(?im)^\s*(?:a\s*b\s*s\s*t\s*r\s*a\s*c\s*t\b|摘要)"
        r"(?:\s*[:：.]|\s*$|\s+)", identifier_front, maxsplit=1,
    )[0]

    def known_dois(item: dict[str, Any]) -> set[str]:
        return {alias.removeprefix("doi:").rstrip(".,;") for alias in identity_aliases(item) if alias.startswith("doi:")}

    first_lines = _front_title_windows(front)
    candidates: list[tuple[float, dict[str, Any]]] = []
    for item in items:
        title = _title_key(str(item.get("title") or ""))
        if not title or not first_lines:
            continue
        score = max(difflib.SequenceMatcher(None, title[:300], observed[:300]).ratio() for observed in first_lines)
        candidates.append((score, item))
    candidates.sort(key=lambda value: value[0], reverse=True)
    match = candidates[0][1] if candidates and candidates[0][0] >= 0.82 and (len(candidates) == 1 or candidates[0][0] - candidates[1][0] >= 0.08) else None
    title_dois = known_dois(match) if match else set()
    observed_dois = primary_pdf_dois(identifier_front, front_end=len(front.casefold()), title_dois=title_dois)
    doi_matches = [item for item in items if observed_dois & known_dois(item)]
    doi_match = doi_matches[0] if len(doi_matches) == 1 else None
    identified = match or doi_match
    if registered_preprints and (
            len(registered_preprints) != 1 or identified and _work_id(identified) not in registered_preprints
            or explicit_work_id and explicit_work_id not in registered_preprints):
        return {"work_id": f"document:{input_hash}", "status": "identity_conflict", "confidence": 0.0,
                "reason": "registered_preprint_identity_conflict", "expected_work_ids": sorted(registered_preprints)}
    if identified and (explicit_work_id and _work_id(identified) != explicit_work_id or match and doi_match and _work_id(match) != _work_id(doi_match)):
        return {"work_id": f"document:{input_document_id.removeprefix('sha256:')}", "status": "identity_conflict", "confidence": 0.0, "reason": "front_matter_conflicts_with_expected_identity", "expected_work_id": explicit_work_id, "observed_work_id": _work_id(identified)}
    if identified and observed_dois and not known_dois(identified):
        return {"work_id": _work_id(identified), "status": "identity_pending", "confidence": 0.0, "reason": "primary_doi_requires_reference_metadata_verification", "observed_dois": sorted(observed_dois)}
    if identified and known_dois(identified) and observed_dois - known_dois(identified):
        return {"work_id": f"document:{input_document_id.removeprefix('sha256:')}", "status": "identity_conflict", "confidence": 0.0, "reason": "primary_doi_conflicts_with_selected_reference", "expected_work_id": explicit_work_id or _work_id(identified), "observed_dois": sorted(observed_dois)}
    if pending_work is not None and (doi_match is None or _work_id(doi_match) != explicit_work_id):
        return {"work_id": explicit_work_id, "status": "identity_pending", "confidence": 0.0,
                "reason": "pending_work_requires_primary_doi_in_material"}
    if identified:
        identity = {"work_id": _work_id(identified), "status": "bound", "confidence": round(candidates[0][0], 4) if match else 1.0, "reason": "front_matter_title" if match else "front_matter_doi"}
        if expected_arxiv_attachment(identified) is None:
            return identity
        stamps = _preprint_stamps(front, identifier_front)
        if len(stamps) > 1:
            return {**identity, "status": "identity_conflict", "confidence": 0.0, "reason": "conflicting_preprint_stamps"}
        proof = dict(zip(("arxiv_id", "arxiv_version"), next(iter(stamps)), strict=True)) if stamps else {}
        issue = arxiv_attachment_issue(identified, proof)
        if issue:
            return {**identity, "status": "identity_conflict" if issue == "preprint_version_conflict" else "identity_pending",
                    "confidence": 0.0, "reason": issue, "arxiv_attachment_identity": proof}
        return {**identity, "arxiv_attachment_identity": proof}
    selected_work = explicit_work_id or next(iter(registered_preprints), None)
    if selected_work:
        item = next((value for value in items if _work_id(value) == selected_work), {})
        reason = arxiv_attachment_issue(item, None) or "explicit_work_id_requires_document_verification"
        return {"work_id": selected_work, "status": "identity_pending", "confidence": 0.0, "reason": reason}
    return {"work_id": f"document:{input_document_id.removeprefix('sha256:')}", "status": "unresolved", "confidence": round(candidates[0][0], 4) if candidates else 0.0, "reason": "no_high_confidence_reference_match"}
