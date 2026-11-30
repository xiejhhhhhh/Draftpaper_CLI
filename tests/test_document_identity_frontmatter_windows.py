"""Generic wrapped-title and explicitly secondary-identifier regressions."""

from __future__ import annotations

import pytest

from draftpaper_cli.document_identity import resolve_work_identity


TITLE = "Reliable Multimodal Observation Through High Throughput Environmental Monitoring"


@pytest.fixture
def library(tmp_path, monkeypatch):
    items = [
        {"title": TITLE, "doi": "10.1000/main", "work_id": "doi:10.1000/main"},
        {"title": "A Separate Public Measurement Dataset", "doi": "10.2000/data",
         "work_id": "doi:10.2000/data"},
    ]
    monkeypatch.setattr("draftpaper_cli.references._load_existing_literature_items", lambda _: items)
    return tmp_path


@pytest.mark.parametrize("text", [
    "Reliable Multimodal Observation Through\nHigh Throughput Environmental Monitoring",
    "Reliable Multimodal Observation Through High-\nThroughput Environmental Monitoring",
    "Reliable Multimodal\nObservation Through High Throughput\nEnvironmental Monitoring",
])
def test_contiguous_wrapped_title_binds_without_a_doi(library, text):
    result = resolve_work_identity(library, text + "\nA. Researcher\nAbstract\nFindings.",
                                   input_document_id="sha256:test")
    assert result["status"] == "bound"
    assert result["work_id"] == "doi:10.1000/main"


@pytest.mark.parametrize("label", [
    "Dataset link:", "Data DOI:", "Supplementary data:", "Supplement:",
    "Supplement link:", "Supplementary information:",
])
def test_labelled_secondary_dataset_doi_is_not_article_identity(library, label):
    result = resolve_work_identity(
        library, TITLE + f"\n{label} https://doi.org/10.2000/data\n"
        "https://doi.org/10.1000/main\nAbstract\nFindings.",
        input_document_id="sha256:test", explicit_work_id="doi:10.1000/main",
    )
    assert result["status"] == "bound"
    assert result["work_id"] == "doi:10.1000/main"


def test_secondary_link_alone_does_not_bind_the_dataset_as_article(library):
    result = resolve_work_identity(library, "An unrelated investigation\nDataset link: "
                                  "https://doi.org/10.2000/data\nAbstract\nText.",
                                  input_document_id="sha256:test")
    assert result["status"] == "unresolved"


def test_primary_doi_of_dataset_itself_still_binds(library):
    result = resolve_work_identity(library, "A Separate Public Measurement Dataset\n"
                                  "Dataset DOI: https://doi.org/10.2000/data\nAbstract\nText.",
                                  input_document_id="sha256:test")
    assert result["status"] == "bound"
    assert result["work_id"] == "doi:10.2000/data"


@pytest.mark.parametrize("doi_line", ["DOI: 10.9999/wrong", "https://doi.org/10.9999/wrong"])
def test_unlabelled_conflicting_primary_doi_still_rejects(library, doi_line):
    result = resolve_work_identity(library, TITLE + "\nDOI: 10.1000/main\n" + doi_line,
                                  input_document_id="sha256:test")
    assert result["status"] == "identity_conflict"


def test_expected_id_does_not_override_a_different_wrapped_title(library):
    result = resolve_work_identity(library, "A Separate Public\nMeasurement Dataset\nAbstract\nText.",
                                  input_document_id="sha256:test", explicit_work_id="doi:10.1000/main")
    assert result["status"] == "identity_conflict"


@pytest.mark.parametrize("heading", ["Abstract\n", "Abstract: Discussion of\n",
                                     "A B S T R A C T\n", "摘要：这段正文引用\n"])
def test_title_in_body_does_not_become_front_matter_identity(library, heading):
    result = resolve_work_identity(library, "An unrelated investigation\n" + heading + TITLE,
                                  input_document_id="sha256:test")
    assert result["status"] == "unresolved"


def test_new_primary_doi_for_title_only_metadata_requires_review(tmp_path, monkeypatch):
    items = [{"title": TITLE, "year": 2025}]
    monkeypatch.setattr("draftpaper_cli.references._load_existing_literature_items", lambda _: items)
    result = resolve_work_identity(tmp_path, TITLE + "\nDOI: 10.9999/new\nAbstract\nText.",
                                  input_document_id="sha256:test")
    assert result["status"] == "identity_pending"


def test_identity_policy_changes_material_request_cache_identity(tmp_path, monkeypatch):
    from draftpaper_cli import mineru_adapter

    monkeypatch.setattr(mineru_adapter, "load_context_policy", lambda _: {})
    monkeypatch.setattr(mineru_adapter, "_query_anchors", lambda _: [])
    options = dict(use_mineru=False, parser="pypdf", mineru_route="off", purpose="full",
                   remote_consent="deny", document_class="published-public", custom_endpoint=None)
    monkeypatch.setattr(mineru_adapter, "DOCUMENT_IDENTITY_POLICY", "policy-a", raising=False)
    first = mineru_adapter._parse_request_options(tmp_path, **options)
    monkeypatch.setattr(mineru_adapter, "DOCUMENT_IDENTITY_POLICY", "policy-b", raising=False)
    second = mineru_adapter._parse_request_options(tmp_path, **options)
    assert first != second
    assert first["document_identity_policy"] == "policy-a"


@pytest.fixture
def preprint(tmp_path, monkeypatch):
    record = {"title": TITLE, "doi": "10.48550/arxiv.2403.01234", "arxiv_id": "2403.01234", "arxiv_version": "v2"}
    monkeypatch.setattr("draftpaper_cli.references._load_existing_literature_items", lambda _: [record])
    return tmp_path, record


@pytest.mark.parametrize("marker", [
    "arXiv:2403.01234v1 [cs.CV] 12 Mar 2024",
    "arXiv:2403.01235v2 [cs.CV] 12 Mar 2024",
])
def test_same_frontmatter_title_does_not_bind_wrong_arxiv_identifier_or_version(preprint, marker):
    path, _ = preprint
    result = resolve_work_identity(path, f"{TITLE}\nAbstract\nText.\n{marker}",
                                   input_document_id="sha256:other-version")
    assert result["status"] == "identity_conflict"
    assert result["reason"] == "preprint_version_conflict"


def test_cited_marker_cannot_prove_an_expected_preprint_version(preprint):
    path, _ = preprint
    result = resolve_work_identity(
        path, f"{TITLE}\nAbstract\nRelated work includes arXiv:2403.01234v2.\n"
        "References\narXiv:2403.01234v2 [cs.CV] 12 Mar 2024",
        input_document_id="sha256:unverified",
    )
    assert result["status"] == "identity_pending"
    assert result["reason"] == "preprint_version_unverified"


def test_matching_arxiv_stamp_proves_exact_pdf_version(preprint):
    path, _ = preprint
    result = resolve_work_identity(
        path, f"{TITLE}\nAbstract\nText.\narXiv:2403.01234v2 [cs.CV] 12 Mar 2024",
        input_document_id="sha256:matching-version",
    )
    assert result["status"] == "bound"
    assert result["arxiv_attachment_identity"] == {"arxiv_id": "2403.01234", "arxiv_version": "v2"}


def test_ambiguous_pdf_stamps_do_not_select_one_matching_version(preprint):
    path, _ = preprint
    result = resolve_work_identity(
        path, f"{TITLE}\narXiv:2403.01234v2 [cs.CV] 12 Mar 2024\n"
        "arXiv:2403.01234v1 [cs.CV] 8 Mar 2024\nAbstract\nText.",
        input_document_id="sha256:ambiguous-version",
    )
    assert result["status"] == "identity_conflict"
    assert result["reason"] == "conflicting_preprint_stamps"


def test_parse_reuse_fingerprint_changes_with_selected_preprint_version(preprint, monkeypatch):
    from draftpaper_cli.mineru_adapter import _work_identity_fingerprint

    path, item = preprint
    monkeypatch.setattr("draftpaper_cli.mineru_adapter._load_existing_literature_items", lambda _: [item])
    first = _work_identity_fingerprint(path, "doi:10.48550/arxiv.2403.01234")
    item["arxiv_version"] = "v3"
    assert _work_identity_fingerprint(path, "doi:10.48550/arxiv.2403.01234") != first
