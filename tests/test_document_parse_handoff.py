from __future__ import annotations

import json

import pytest

from draftpaper_cli.document_identity import resolve_work_identity
from draftpaper_cli.document_parse_binding import bind_document_parse
from draftpaper_cli.mineru_adapter import _cached_parse, _request_fingerprint, parse_literature_document
from draftpaper_cli.project_scaffold import create_project


def _project(tmp_path, **updates):
    root = create_project(root=tmp_path, idea="Safe document binding", field="science").path
    items = [
        {"title": "Canonical research on multimodal galaxy morphology", "doi": "10.1000/canonical", "work_id": "doi:10.1000/canonical", "authors": ["A. Author"], **updates},
        {"title": "Ecological diversity of tropical forest ecosystems", "doi": "10.1000/ecology", "work_id": "doi:10.1000/ecology", "authors": ["B. Author"]},
    ]
    (root / "references/literature_items.json").write_text(json.dumps(items), encoding="utf-8")
    return root


def test_a_doi_in_the_reference_list_does_not_determine_document_identity(tmp_path):
    root = _project(tmp_path)
    result = resolve_work_identity(root, "Canonical research on multimodal galaxy morphology\nA. Author\nAbstract\nOur galaxy morphology study.\nReferences\nOther work. DOI: 10.1000/ecology", input_document_id="sha256:pdf")
    assert result["work_id"] == "doi:10.1000/canonical"
    assert result["status"] == "bound"


def test_reference_list_only_match_stays_unresolved(tmp_path):
    root = _project(tmp_path)
    result = resolve_work_identity(root, "An unrelated research article about language processing\nAbstract\nResults.\nReferences\nDOI: 10.1000/ecology", input_document_id="sha256:pdf")
    assert result["status"] == "unresolved"


def test_explicit_work_id_cannot_override_a_conflicting_document(tmp_path):
    root = _project(tmp_path)
    result = resolve_work_identity(root, "Ecological diversity of tropical forest ecosystems\nB. Author\nDOI: 10.1000/ecology\nAbstract\nForest diversity.", input_document_id="sha256:pdf", explicit_work_id="doi:10.1000/canonical")
    assert result["status"] == "identity_conflict"
    assert result["work_id"] != "doi:10.1000/canonical"


@pytest.mark.parametrize("explicit", [None, "doi:10.1000/canonical"])
def test_unregistered_primary_doi_cannot_bind_by_matching_title(tmp_path, explicit):
    root = _project(tmp_path)
    before = (root / "references/literature_items.json").read_bytes()
    text = "Canonical research on multimodal galaxy morphology\nDOI: 10.1000/unregistered\nAbstract\nA different article."
    result = resolve_work_identity(root, text, input_document_id="sha256:other-pdf", explicit_work_id=explicit)
    assert result["status"] == "identity_conflict"
    assert result["work_id"] != "doi:10.1000/canonical"
    assert (root / "references/literature_items.json").read_bytes() == before


def test_matching_doi_does_not_hide_a_second_contradictory_primary_identifier(tmp_path):
    root = _project(tmp_path)
    result = resolve_work_identity(
        root,
        "Canonical research on multimodal galaxy morphology\nDOI: 10.1000/canonical\nDOI: 10.1000/unregistered\nAbstract\nNeeds identity review.",
        input_document_id="sha256:ambiguous-pdf",
    )
    assert result["status"] == "identity_conflict"


def test_retain_only_document_is_not_read_or_uploaded(tmp_path, monkeypatch):
    root = _project(tmp_path, current_project_use="retain_only")
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4 retained attachment")

    def forbidden(*args, **kwargs):
        pytest.fail("retain_only document body must not be extracted")

    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages", forbidden)
    monkeypatch.setattr("draftpaper_cli.mineru_adapter._extract_pdf_text_from_path", forbidden)
    result = parse_literature_document(root, pdf, work_id="doi:10.1000/canonical", parser="mineru", remote_consent="allow_once", document_class="published-public")
    assert result["status"] == "skipped"
    assert result["reason"] == "retain_only"
    assert result["receipt"]["remote_upload"] is False


def _receipt(version):
    return {"input_sha256": "sha256:same-pdf", "document_id": "sha256:same-pdf", "work_id": "doi:10.1000/canonical", "parser": "pypdf", "parser_version": version, "route": "pypdf", "status": "parsed"}


def test_distinct_parser_versions_do_not_overwrite_evidence(tmp_path):
    root = _project(tmp_path)
    first = bind_document_parse(root, receipt=_receipt("4.0"), normalized={"document_id": "sha256:same-pdf", "work_id": "doi:10.1000/canonical"}, passages=[{"page": 1, "text": "Original evidence"}])
    before = (root / first["normalized_output"]).read_bytes()
    second = bind_document_parse(root, receipt=_receipt("5.0"), normalized={"document_id": "sha256:same-pdf", "work_id": "doi:10.1000/canonical", "new_parser": True}, passages=[{"page": 1, "text": "Updated evidence"}])
    assert first["normalized_output"] != second["normalized_output"]
    assert (root / first["normalized_output"]).read_bytes() == before
    items = json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))
    assert len(items[0]["document_parses"]) == 2
    assert items[0]["basic_analysis_state"] == "pending"
    assert items[0].get("current_project_use") != "confirmed"


def test_conflicting_parse_identities_cannot_mutate_the_library(tmp_path):
    root = _project(tmp_path)
    path = root / "references/literature_items.json"
    before = path.read_bytes()
    result = bind_document_parse(root, receipt=_receipt("4.0"), normalized={"document_id": "sha256:same-pdf", "work_id": "doi:10.1000/ecology"}, passages=[{"text": "Wrong document"}])
    assert result["status"] == "identity_conflict"
    assert path.read_bytes() == before


def test_legacy_parse_status_does_not_prove_requested_preprint_version(tmp_path):
    work = "doi:10.48550/arxiv.2403.01234"
    root = _project(tmp_path, doi="10.48550/arxiv.2403.01234", work_id=work,
                    arxiv_id="2403.01234", arxiv_version="v2")
    path = root / "references/literature_items.json"
    before = path.read_bytes()
    result = bind_document_parse(
        root, receipt={**_receipt("5.0"), "work_id": work, "identity_status": "bound"},
        normalized={"document_id": "sha256:same-pdf", "work_id": work}, passages=[{"text": "Unknown version evidence"}],
    )
    assert result["status"] == "identity_pending"
    assert result["reason"] == "preprint_version_unverified"
    assert path.read_bytes() == before


def test_parser_version_and_config_are_part_of_the_cache_key():
    base = {"parser": "pypdf", "route": "pypdf", "purpose": "evidence"}
    old = _request_fingerprint("pdf", **base, parser_version="4.0", parser_config={"max_chars": 100})
    assert old != _request_fingerprint("pdf", **base, parser_version="5.0", parser_config={"max_chars": 100})
    assert old != _request_fingerprint("pdf", **base, parser_version="4.0", parser_config={"max_chars": 200})


def test_old_or_unverified_cache_cannot_be_reused_as_current_evidence(tmp_path):
    output_root = tmp_path / "references/document_parses/pdf"
    output_root.mkdir(parents=True)
    (output_root / "parse_receipt.json").write_text(json.dumps({"request_fingerprint": "known", "status": "parsed"}), encoding="utf-8")
    (output_root / "normalized_document.json").write_text(json.dumps({"work_id": "doi:10.1000/wrong", "pages": []}), encoding="utf-8")
    assert _cached_parse(tmp_path, output_root, fingerprint="known") is None


def test_low_quality_parse_is_not_promoted_to_ready_evidence(tmp_path):
    root = _project(tmp_path)
    receipt = {**_receipt("4.0"), "quality": {"status": "upgrade_recommended"}}
    result = bind_document_parse(root, receipt=receipt, normalized={"document_id": "sha256:same-pdf", "work_id": "doi:10.1000/canonical"}, passages=[{"text": "Fragmented unreliable evidence"}])
    assert result["status"] == "bound"
    items = json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))
    assert items[0]["candidate_state"] != "evidence_ready"
    assert items[0]["parser_state"] == "low_quality"
    assert items[0]["evidence_passages"] == []


@pytest.mark.parametrize("status", ["failed", "running", "unknown", {"claimed": "parsed"}])
def test_unusable_parse_receipt_is_not_bound_or_published(tmp_path, status):
    root = _project(tmp_path)
    library = root / "references/literature_items.json"
    before = library.read_bytes()
    receipt = {**_receipt("failed-version"), "status": status}
    result = bind_document_parse(
        root, receipt=receipt,
        normalized={"work_id": "doi:10.1000/canonical", "quality": {"status": "passed"}},
        passages=[{"text": "Must not become ready evidence"}],
    )
    assert result["status"] == "skipped"
    assert result["reason"] == "parse_receipt_not_usable"
    assert result["passage_count"] == 0
    assert library.read_bytes() == before
    assert not (root / "references/document_parses").exists()


def test_changed_remote_consent_rechecks_route_instead_of_reusing_denied_fallback(tmp_path, monkeypatch):
    from draftpaper_cli.remote_parser_consent import record_consent

    root = _project(tmp_path)
    pdf = tmp_path / "consent-paper.pdf"
    pdf.write_bytes(b"%PDF-1.4 small consent fixture")
    text = "Canonical research on multimodal galaxy morphology\nDOI: 10.1000/canonical\nAbstract\nMethods and results."
    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages", lambda _: [{"page": 1, "text": text, "char_count": len(text)}])
    monkeypatch.setattr("draftpaper_cli.mineru_adapter._extract_pdf_text_from_path", lambda *args, **kwargs: text)
    calls = []

    def remote(*args, **kwargs):
        calls.append(True)
        return {"status": "parsed", "markdown": "# Canonical research on multimodal galaxy morphology\n\n## Methods\nMeasured features.\n\n## Results\nValidated morphology.", "route": "official-agent"}

    monkeypatch.setattr("draftpaper_cli.mineru_agent_client.parse_with_official_agent", remote)
    record_consent(root, decision="deny", service="official-agent")
    options = {"work_id": "doi:10.1000/canonical", "parser": "mineru", "mineru_route": "official-agent", "document_class": "published-public"}
    denied = parse_literature_document(root, pdf, **options)
    assert denied["receipt"]["remote_upload"] is False
    assert calls == []
    record_consent(root, decision="project", service="official-agent")
    allowed = parse_literature_document(root, pdf, **options)
    assert calls == [True]
    assert allowed["receipt"]["remote_upload"] is True
    assert allowed["receipt"]["request_fingerprint"] != denied["receipt"]["request_fingerprint"]
    cached = parse_literature_document(root, pdf, **options)
    assert cached["status"] == "cached"
    assert calls == [True]


@pytest.mark.parametrize("restriction", ["metadata_only", "quarantined", "source_revoked"])
def test_parser_honors_shared_body_restrictions_before_extraction(tmp_path, monkeypatch, restriction):
    updates = {"evidence_access": "metadata_only"} if restriction == "metadata_only" else {"candidate_state": "quarantined"} if restriction == "quarantined" else {"source_records": [{"source_type": "local_import", "source_id": "blocked-source"}]}
    root = _project(tmp_path, **updates)
    if restriction == "source_revoked":
        (root / "references/literature_source_registry.json").write_text(json.dumps({"schema_version": "dpl.literature_source_registry.v1", "sources": [{"source_id": "blocked-source", "retention_policy": "revoked"}]}), encoding="utf-8")
    pdf = tmp_path / "restricted.pdf"
    pdf.write_bytes(b"%PDF-1.4 restricted material")

    def forbidden(*args, **kwargs):
        pytest.fail("Restricted body must not be extracted or uploaded")

    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages", forbidden)
    monkeypatch.setattr("draftpaper_cli.mineru_agent_client.parse_with_official_agent", forbidden)
    result = parse_literature_document(root, pdf, work_id="doi:10.1000/canonical", parser="mineru", remote_consent="project", document_class="published-public")
    assert result["status"] == "skipped"
    assert result["reason"] == "body_access_restricted"
    assert result["receipt"]["remote_upload"] is False


@pytest.mark.parametrize("change", ["identity_discovered", "revoked_during_extraction"])
def test_parser_rechecks_resolved_work_permissions_before_remote_upload(tmp_path, monkeypatch, change):
    root = _project(tmp_path, source_records=[{"source_type": "local_import", "source_id": "changing-source"}])
    registry = root / "references/literature_source_registry.json"

    def revoke():
        registry.write_text(json.dumps({"schema_version": "dpl.literature_source_registry.v1", "sources": [{"source_id": "changing-source", "retention_policy": "revoked"}]}), encoding="utf-8")

    if change == "identity_discovered":
        revoke()
    text = "Canonical research on multimodal galaxy morphology\nDOI: 10.1000/canonical\nAbstract\nMethods and results."

    def extract(_):
        if change == "revoked_during_extraction":
            revoke()
        return [{"page": 1, "text": text, "char_count": len(text)}]

    def forbidden(*args, **kwargs):
        pytest.fail("A newly resolved or newly revoked work cannot be uploaded")

    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages", extract)
    monkeypatch.setattr("draftpaper_cli.mineru_adapter._extract_pdf_text_from_path", lambda *args, **kwargs: text)
    monkeypatch.setattr("draftpaper_cli.mineru_agent_client.parse_with_official_agent", forbidden)
    pdf = tmp_path / "resolved.pdf"
    pdf.write_bytes(b"%PDF-1.4 resolved work")
    result = parse_literature_document(root, pdf, work_id=None if change == "identity_discovered" else "doi:10.1000/canonical", parser="mineru", mineru_route="official-agent", remote_consent="project", document_class="published-public")
    assert result["status"] == "skipped"
    assert result["reason"] == "body_access_restricted"
    assert result["receipt"]["remote_upload"] is False
