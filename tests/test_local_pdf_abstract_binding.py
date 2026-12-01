from __future__ import annotations

import hashlib
import json

import pytest

from draftpaper_cli.literature_sources import collect_local_folder_source
from draftpaper_cli.paper_fetch_adapter import _apply_payload_value
from draftpaper_cli.references import analyze_reference_item, has_readable_evidence, normalize_reference_item


TITLE = "A controlled comparison of estuary water measurements"
DOI = "10.1000/estuary-abstract"
ABSTRACT = (
    "We measured estuary water quality at four independent locations and compared the field measurements "
    "with a calibration procedure on a separate set of observations. The paper reports uncertainty for each site's measurements."
)


def _pdf(path, lines):
    pdf = pytest.importorskip("pypdf")
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = pdf.PdfWriter()
    page = writer.add_blank_page(width=792, height=612)
    name = NameObject
    page[name("/Resources")] = DictionaryObject({
        name("/Font"): DictionaryObject({
            name("/F1"): DictionaryObject({name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"),
                                           name("/BaseFont"): name("/Helvetica"), name("/Encoding"): name("/WinAnsiEncoding")}),
        }),
    })
    content = DecodedStreamObject()
    escaped = [value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for value in lines]
    content.set_data(("BT /F1 9 Tf 42 550 Td 16 TL " + " T* ".join(f"({line}) Tj" for line in escaped) + " ET").encode("ascii"))
    page.replace_contents(content)
    writer.write(path)
    return path


def _import(folder):
    rows, report = collect_local_folder_source({"source_id": "local-fixture", "path": str(folder), "recursive": False})
    item, = rows
    return item, report


def test_local_import_keeps_only_bounded_abstract_with_work_and_pdf_hash(tmp_path):
    pdf = _pdf(tmp_path / "paper.pdf", [TITLE, "A. Example", f"DOI: {DOI}", "Abstract", ABSTRACT,
                                       "Keywords: estuary", "1. Introduction", "UNRELATED INTRODUCTION TEXT"])
    item, report = _import(tmp_path)
    assert item["abstract"] == ABSTRACT
    assert not item.get("pdf_text_excerpt")
    assert item["work_id"] == f"doi:{DOI}"
    assert item["local_abstract_status"] == "bound"
    assert item["current_project_use"] == "retain_only"
    binding = item["local_abstract_binding"]
    assert binding["work_id"] == item["work_id"]
    assert binding["file_sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert binding["abstract_sha256"] == hashlib.sha256(ABSTRACT.encode()).hexdigest()
    assert report["abstract_bound_count"] == 1


@pytest.mark.parametrize("fault", ["missing_boundary", "no_abstract", "title_only", "sidecar_conflict", "reference_doi", "other_version"])
def test_unproven_local_material_is_retained_without_a_fabricated_abstract(tmp_path, fault):
    text = [TITLE, "A. Example", f"DOI: {DOI}", "Abstract", ABSTRACT, "Keywords: estuary"]
    sidecar = {"title": TITLE}
    if fault == "missing_boundary":
        text.pop()
    elif fault == "no_abstract":
        text[3:] = ["1. Introduction", ABSTRACT]
    elif fault == "title_only":
        text.pop(2)
    elif fault == "sidecar_conflict":
        sidecar["doi"] = "10.1000/different-work"
    elif fault == "reference_doi":
        text.pop(2)
        text.append("A cited article is DOI: 10.1000/not-this-paper")
    elif fault == "other_version":
        text[2] = "arXiv:2501.01234v1 [astro-ph.IM] 20 Jan 2025"
        sidecar["arxiv_id"] = "2501.01234v2"
    _pdf(tmp_path / "paper.pdf", text)
    (tmp_path / "paper.json").write_text(json.dumps(sidecar), encoding="utf-8")
    item, report = _import(tmp_path)
    assert item["local_abstract_status"] == "awaiting_material"
    assert not item.get("abstract") and not item.get("pdf_text_excerpt") and not item.get("local_abstract_binding")
    assert item["retained"] and report["abstract_awaiting_material_count"] == 1
    if fault in {"sidecar_conflict", "reference_doi", "other_version", "title_only"}:
        assert not item.get("doi")


@pytest.mark.parametrize("origin_fields", [
    {"source": "local_folder", "pdf_read_status": "full_read"},
    {"source": "crossref", "source_type": "online_search|local_import", "pdf_read_status": "full_read"},
    {"source": "crossref", "source_records": [{"source_type": "local_import"}], "pdf_read_status": "full_read"},
    {"source": "local_folder", "pdf_read_status": "quick_read", "abstract": ""},
])
def test_legacy_prefix_does_not_reenter_readable_analysis_or_be_replaced_with_title(origin_fields):
    front = ("Unrelated proceedings and author affiliations. " * 30).strip()
    row = {"title": TITLE, "doi": DOI, "abstract": front[:1200], "pdf_text_excerpt": front,
           "retained": True, **origin_fields}
    original_abstract = row["abstract"]
    item = normalize_reference_item(row, 0)
    assert not has_readable_evidence(item)
    assert not item.get("abstract") and not item.get("pdf_text_excerpt")
    assert item["local_abstract_status"] == "awaiting_material"
    assert analyze_reference_item(item) == {"read_status": "awaiting_material"}
    assert row["abstract"] == original_abstract


def test_fulltext_with_no_explicit_abstract_does_not_replace_a_known_abstract():
    payload = {"metadata": {"title": TITLE}, "markdown": "Authors and affiliations.\n\n## Introduction\n" + ABSTRACT}
    with_abstract = _apply_payload_value({"title": TITLE, "abstract": ABSTRACT}, payload)
    without_abstract = _apply_payload_value({"title": TITLE}, payload)
    assert with_abstract["abstract"] == ABSTRACT
    assert not without_abstract.get("abstract")


def test_local_abstract_does_not_overwrite_independent_metadata_or_follow_another_attachment(tmp_path):
    from draftpaper_cli.references import normalize_reference_items

    _pdf(tmp_path / "paper.pdf", [TITLE, f"DOI: {DOI}", "Abstract", ABSTRACT, "Keywords: estuary"])
    item, _ = _import(tmp_path)
    provider = {"title": TITLE, "doi": DOI, "abstract": "Independent provider metadata abstract."}
    combined, = normalize_reference_items([provider, item])
    assert combined["abstract"] == provider["abstract"]
    assert not combined.get("local_abstract_binding")
    with_other_file, = normalize_reference_items([{**provider, "abstract": "", "local_document_id": "e" * 64}, item])
    assert not with_other_file["abstract"]
    assert not with_other_file.get("local_abstract_binding")


def test_changed_attachment_retracts_only_bound_abstract_from_read_projection(tmp_path):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    pdf = _pdf(tmp_path / "paper.pdf", [TITLE, f"DOI: {DOI}", "Abstract", ABSTRACT, "Keywords: estuary"])
    item, _ = _import(tmp_path)
    record = {**item, "current_project_use": "", "evidence_notes": "Archived analysis must not travel with an old version."}
    sources = {"local-fixture": {"source_type": "local_folder", "path": str(tmp_path)}}
    current = dict(record)
    apply_shared_read_policy(tmp_path, current, sources)
    assert current["abstract"] == ABSTRACT
    pdf.write_bytes(b"%PDF-1.4 Replacement file after initial binding")
    stale = dict(record)
    apply_shared_read_policy(tmp_path, stale, sources)
    assert stale["attachment_state"] == "content_changed"
    assert stale["local_abstract_status"] == "awaiting_material"
    assert "abstract" not in stale and "evidence_notes" not in stale
    assert record["abstract"] == ABSTRACT


@pytest.mark.parametrize("case", ["header", "doi_footer", "replacement_during_parse"])
def test_reviewed_local_attachment_recovers_abstract_without_replacing_bibliography(tmp_path, monkeypatch, case):
    from draftpaper_cli import mineru_adapter
    from draftpaper_cli.literature_local_attachments import register_local_attachment
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path / "projects", idea="Estuary water quality", field="remote sensing").path
    work_id = f"doi:{DOI}"
    write_reference_outputs(root, [{"title": TITLE, "doi": DOI, "reference_origin": "manual"}])
    front = [TITLE, "A. Example", "Abstract", ABSTRACT, "Keywords: estuary"]
    front.insert(len(front) if case == "doi_footer" else 2, f"DOI: {DOI}")
    tail = ["1. Introduction", "Methods", ABSTRACT, "Results", ABSTRACT]
    pdf = _pdf(tmp_path / "paper.pdf", [*front, *tail])
    reviewed = pdf.read_bytes()
    register_local_attachment(root, work_id=work_id, path=pdf, expected_content_sha256=hashlib.sha256(reviewed).hexdigest())
    if case == "replacement_during_parse":
        alternate = _pdf(tmp_path / "alternate.pdf", [
            value.replace("four independent locations", "nine unrelated locations") for value in [*front, *tail]
        ]).read_bytes()
        extract = mineru_adapter.extract_pypdf_pages

        def extract_during_replacement(path):
            pdf.write_bytes(alternate)
            try:
                return extract(path)
            finally:
                pdf.write_bytes(reviewed)

        monkeypatch.setattr(mineru_adapter, "extract_pypdf_pages", extract_during_replacement)
    result = mineru_adapter.parse_literature_document(root, pdf, use_mineru=False, parser="pypdf",
                                                      work_id=work_id, remote_consent="deny")
    assert result["binding"]["status"] == "bound"
    row, = project_registry_items(root)
    assert row["work_id"] == work_id and row["abstract"] == ABSTRACT
    assert row["local_abstract_binding"]["file_sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()


def test_legacy_local_prefix_cannot_pass_method_scope_or_emit_citation_evidence(tmp_path):
    from draftpaper_cli.literature_research_queries import METHOD, research_scope_assessment
    from draftpaper_cli.references import citation_evidence_rows

    front = ("We developed an estuary remote sensing algorithm and report temporal evaluation metrics. " * 20).strip()
    row = {"title": "Estuary remote sensing algorithm assessment", "source": "local_folder", "pdf_read_status": "quick_read",
           "abstract": front[:1200], "pdf_text_excerpt": front, "retained": True, "research_query_ids": ["method"],
           "evidence_passages": [{"section": "unknown", "text": front[:1200]}]}
    method = {"query_id": "method", "purpose": METHOD, "anchors": [["estuary"], ["remote sensing"]]}
    result = research_scope_assessment(row, {"research_queries": [method]})
    assert result["status"] == "pending_material" and not result["purpose"]
    assert citation_evidence_rows([normalize_reference_item(row, 0)]) == []
