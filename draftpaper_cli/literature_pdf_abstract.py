"""Extract a bounded abstract and keep it tied to the exact local document."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from .document_identity import _preprint_stamps, _title_key, arxiv_attachment_issue, pdf_identity_front_page, primary_pdf_dois
from .literature_attachment_integrity import selected_pdf_content
from .literature_identity import ARXIV_DOI_PREFIX, ARXIV_TOKEN, canonical_work_id, identity_aliases


LOCAL_ABSTRACT_FIELDS = frozenset({"local_abstract_status", "local_abstract_reason", "local_abstract_binding"})
_LOCAL_PDF_SOURCES = frozenset({"local_import", "local_folder", "zotero_attachment"})
_READ_LIMIT = 14000
_ABSTRACT_HEADING = re.compile(
    r"(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:abstract\b|摘要)(?:[ \t]*[:：.\u2013\u2014][ \t]*|[ \t]*(?=\n|$)|[ \t]{2,}(?=\S))"
)
_FLAT_ABSTRACT = re.compile(r"(?<![\w-])(?:Abstract|ABSTRACT)(?:[ \t]*[:.])?[ \t]+(?=[A-Z])|摘要[:：]")
_END_HEADING = re.compile(
    r"(?im)\b(?:key\s*words|subject headings)\s*[:：.]|关键词\s*[:：]|"
    r"\b1\s*\.?\s+introduction\b|"
    r"^[ \t]*(?:#{1,6}[ \t]+|\d+(?:[.\u3001][ \t]*|[ \t]+))?"
    r"(?:introduction|references|bibliography|引言|绪论|参考文献)[ \t]*[.:：]?[ \t]*$"
)


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split())


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _abstract_parts(text: str) -> tuple[str, str, str]:
    sample = unicodedata.normalize("NFKC", text[:_READ_LIMIT]).strip()
    headings = list(_ABSTRACT_HEADING.finditer(sample))
    if not headings and "\n" not in sample:
        headings = list(_FLAT_ABSTRACT.finditer(sample))
    first_end = _END_HEADING.search(sample)
    headings = [heading for heading in headings if first_end is None or heading.start() < first_end.start()]
    if len(headings) != 1:
        return sample[:first_end.start()] if first_end else sample, "", "abstract_heading_missing_or_ambiguous"
    heading = headings[0]
    front = sample[:heading.start()]
    end = _END_HEADING.search(sample, heading.end())
    if end is None:
        return front, "", "abstract_end_not_verified"
    abstract = _clean(re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])", "", sample[heading.end():end.start()]))
    if not (75 <= len(abstract) <= 3500 and re.search(r"[.!?。！？]['\"”’)]?$", abstract)
            and not re.search(r"\ufffd|(?:@\w+\.\w+)|\b(?:corresponding author|author affiliations)\b", abstract, re.I)):
        return front, "", "abstract_text_incomplete"
    return front, abstract, ""


def _doi(value: Any) -> str:
    return str(value or "").strip().casefold().removeprefix("https://doi.org/").removeprefix("doi:")


def _arxiv_id(value: Any) -> tuple[str, str]:
    value = str(value or "").strip().casefold().removeprefix("arxiv:").removeprefix("https://arxiv.org/abs/")
    match = re.fullmatch(ARXIV_TOKEN, value)
    return (match["arxiv_id"], match["arxiv_version"] or "") if match else ("", "")


def _pdf_identity(front: str, first_page: str) -> tuple[str, dict[str, str], str]:
    page = pdf_identity_front_page(unicodedata.normalize("NFKC", first_page[:8000]).strip())
    dois = primary_pdf_dois(page, front_end=len(front.casefold()), explicit_only=True)
    versions = _preprint_stamps(front, page)
    if len(dois) > 1 or len(versions) > 1:
        return "", {}, "pdf_primary_identifier_conflict"
    doi = next(iter(dois), "")
    native, version = next(iter(versions), ("", ""))
    if native and doi and doi not in {ARXIV_DOI_PREFIX + native, ARXIV_DOI_PREFIX + native + version}:
        return "", {}, "pdf_primary_identifier_conflict"
    if (doi.startswith(ARXIV_DOI_PREFIX) or native) and not version:
        return "", {}, "pdf_preprint_version_unverified"
    proof = {"doi": doi} if doi else {}
    if native:
        proof.update(arxiv_id=native, arxiv_version=version)
    return canonical_work_id(proof), proof, "" if proof else "pdf_primary_identifier_missing"


def local_pdf_abstract_fields(
    text: str, *, first_page: str, file_sha256: str, source_id: str,
    metadata: Mapping[str, Any], known_works: list[dict[str, Any]],
) -> dict[str, Any]:
    """Treat filenames/sidecars as hints, never as proof of the PDF's work."""
    front, abstract, abstract_issue = _abstract_parts(text)
    fields: dict[str, Any] = {"work_id": f"document:{file_sha256}", "local_abstract_status": "awaiting_material"}
    if abstract_issue == "abstract_heading_missing_or_ambiguous":
        return {**fields, "local_abstract_reason": abstract_issue}
    work_id, proof, issue = _pdf_identity(front.split("\f", 1)[0], first_page)
    if not issue:
        expected_doi = _doi(metadata.get("doi"))
        native, version = _arxiv_id(metadata.get("arxiv_id"))
        explicit_version = str(metadata.get("arxiv_version") or "").strip().casefold()
        aliases = {work_id}
        if proof.get("arxiv_id"):
            aliases.update({f"arxiv_id:{proof['arxiv_id']}", f"arxiv_id:{proof['arxiv_id']}{proof['arxiv_version']}",
                            "doi:" + ARXIV_DOI_PREFIX + proof["arxiv_id"],
                            "doi:" + ARXIV_DOI_PREFIX + proof["arxiv_id"] + proof["arxiv_version"]})
        if ((expected_doi and f"doi:{expected_doi}" not in aliases)
                or (metadata.get("arxiv_id") and (not native or native != proof.get("arxiv_id")))
                or any(value != proof.get("arxiv_version") for value in (version, explicit_version) if value)):
            issue = "pdf_sidecar_identity_conflict"
        else:
            matches = {canonical_work_id(row): row for row in known_works
                       if (set(identity_aliases(row)) | {canonical_work_id(row)}) & aliases}
            if len(matches) > 1:
                issue = "pdf_reference_identity_ambiguous"
            else:
                existing = next(iter(matches.values()), {})
                expected_titles = {_title_key(str(row["title"])) for row in (metadata, existing) if row.get("title")}
                if any(not title or title not in _title_key(front) for title in expected_titles):
                    issue = "pdf_reference_title_not_verified"
                elif arxiv_attachment_issue(existing, {key: proof[key] for key in ("arxiv_id", "arxiv_version") if key in proof}):
                    issue = "pdf_reference_version_not_verified"
                elif existing and existing.get("doi") and f"doi:{_doi(existing['doi'])}" not in aliases:
                    issue = "pdf_reference_identity_conflict"
                else:
                    fields.update(proof)
                    if existing.get("doi"):
                        fields["doi"] = existing["doi"]
                    fields["work_id"] = canonical_work_id(existing) if existing else work_id
    if issue or abstract_issue or not re.fullmatch(r"[0-9a-f]{64}", file_sha256):
        fields["local_abstract_reason"] = issue or abstract_issue or "pdf_content_not_verified"
        return fields
    if _title_key(abstract) in {_title_key(line) for line in front.splitlines() if line.strip()}:
        fields["local_abstract_reason"] = "abstract_equals_title"
        return fields
    fields.update(abstract=abstract, local_abstract_status="bound", local_abstract_binding={
        "work_id": fields["work_id"], "file_sha256": file_sha256, "source_id": source_id,
        "abstract_sha256": _digest(abstract), "identity": proof, "extraction": "bounded_abstract_section_v1",
    })
    return fields


def valid_local_pdf_abstract(item: Mapping[str, Any]) -> bool:
    receipt = item.get("local_abstract_binding")
    if not isinstance(receipt, Mapping):
        return False
    content = str(selected_pdf_content(item) or "").removeprefix("sha256:").casefold()
    text = _clean(item.get("abstract"))
    identity = receipt.get("identity")
    if not isinstance(identity, Mapping):
        return False
    dois = {identity["doi"]} if identity.get("doi") else set()
    if native := identity.get("arxiv_id"):
        item_id, version = _arxiv_id(item.get("arxiv_id"))
        arxiv_dois = {ARXIV_DOI_PREFIX + native, ARXIV_DOI_PREFIX + native + str(identity.get("arxiv_version") or "")}
        if ((item_id != native and not (not item_id and _doi(item.get("doi")) in arxiv_dois))
                or any(value != identity.get("arxiv_version") for value in (version, item.get("arxiv_version")) if value)):
            return False
        if item.get("doi"):
            dois.update(arxiv_dois)
    if dois and _doi(item.get("doi")) not in dois:
        return False
    return bool(
        item.get("local_abstract_status") == "bound" and text and item.get("work_id")
        and isinstance(receipt.get("source_id"), str) and receipt.get("source_id")
        and receipt.get("extraction") == "bounded_abstract_section_v1"
        and (identity.get("doi") or identity.get("arxiv_id"))
        and receipt.get("work_id") == item["work_id"]
        and re.fullmatch(r"[0-9a-f]{64}", content) and receipt.get("file_sha256") == content
        and receipt.get("abstract_sha256") == _digest(text)
        and any(isinstance(row, Mapping) and row.get("source_id") == receipt.get("source_id")
                and row.get("source_type") in _LOCAL_PDF_SOURCES
                and str(row.get("file_id") or "").removeprefix("sha256:").casefold() == content
                for row in item.get("source_records") or [])
    )


def _legacy_prefix(item: Mapping[str, Any]) -> bool:
    excerpt = _clean(item.get("pdf_text_excerpt"))
    if not excerpt:
        return False
    origins = {part.strip() for key in ("source", "source_type", "reference_origin")
               for part in str(item.get(key) or "").split("|")}
    origins.update(str(row.get("source_type") or "") for row in item.get("source_records") or []
                   if isinstance(row, Mapping))
    if not origins & _LOCAL_PDF_SOURCES:
        return False
    abstract = _clean(item.get("abstract"))
    if not abstract:
        return item.get("pdf_read_status") == "quick_read"
    return abstract == excerpt or _clean(excerpt[:1200]) == abstract


def without_unverified_pdf_abstract(item: dict[str, Any]) -> dict[str, Any]:
    """Hide identifiable legacy copies on read without modifying the stored row."""
    legacy = _legacy_prefix(item)
    bound = item.get("local_abstract_status") == "bound" or bool(item.get("local_abstract_binding"))
    pending = item.get("local_abstract_status") == "awaiting_material" and not item.get("abstract")
    if not (legacy or pending or bound and not valid_local_pdf_abstract(item)):
        return item
    result = dict(item)
    result.pop("local_abstract_binding", None)
    result.update(abstract="", pdf_text_excerpt="", local_abstract_status="awaiting_material")
    if legacy and _clean(item.get("abstract")).startswith(_clean(item.get("evidence_notes"))):
        result["evidence_notes"] = ""
    result["local_abstract_reason"] = (
        "legacy_pdf_prefix_not_abstract" if legacy else "local_abstract_binding_invalid" if bound
        else item.get("local_abstract_reason") or "abstract_material_missing"
    )
    return result


def local_abstract_pending(item: Mapping[str, Any]) -> bool:
    row = without_unverified_pdf_abstract(dict(item))
    return not row.get("abstract") and row.get("local_abstract_status") == "awaiting_material"
