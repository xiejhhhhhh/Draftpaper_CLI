import hashlib
import json

import pytest

from draftpaper_cli.document_parse_binding import bind_document_parse
from draftpaper_cli.literature_read_policy import document_body_read_issue
from draftpaper_cli.literature_repository import (
    project_registry_items,
    read_shared_literature_snapshot,
    replace_literature_records,
)
from draftpaper_cli.literature_transactions import literature_transaction
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def _write_readable_shared_pdf(path, title, doi, *, arxiv_stamp=""):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    lines = [title, "A. Author", f"doi: {doi}", "Abstract",
             "This synthetic benchmark examines reproducible data and classification.",
             "Methods", "We evaluate a fixed split and report held-out classification metrics.",
             "Results", "The synthetic experiment supports a bounded methodological example.",
             "Discussion", "This fixture is not an actual research result or external baseline."]
    if arxiv_stamp:
        lines.append(arxiv_stamp)
    stream = DecodedStreamObject()
    stream.set_data(("BT /F1 10 Tf 40 750 Td\n" + "\n".join(
        f"({line}) Tj 0 -16 Td" for line in lines) + "\nET").encode("ascii"))
    page[NameObject("/Contents")] = stream
    writer.write(path)


_PENDING_TITLE = "Galaxy morphology from Euclid optical images"
_PENDING_DOI = "10.1000/pending-local-euclid"


def _pending_pdf_project(tmp_path, *, doi=_PENDING_DOI, document_doi=None, stamp=""):
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch

    project = create_project(root=tmp_path / "projects", idea="Euclid galaxy morphology", field="astronomy").path
    (project / "references/query_contract.json").write_text(json.dumps({
        "schema_version": "dpl.literature_query.v3", "entity_anchors": ["Euclid", "galaxy morphology"],
        "discipline_hypotheses": ["astronomy"],
    }), encoding="utf-8")
    metadata = {"title": _PENDING_TITLE, "doi": doi, "authors": ["A. Author"], "year": "2025",
                "source": "crossref", "source_type": "online_search"}
    active, manifest = enrich_with_paper_fetch(project, [metadata], fetch_policy_mode="resolve_only")
    assert active == [] and manifest["attempted_count"] == 0
    write_reference_outputs(project, active, search_queries={"paper_fetch_pipeline": manifest})
    pdf = tmp_path / "selected.pdf"
    _write_readable_shared_pdf(pdf, _PENDING_TITLE, document_doi or doi, arxiv_stamp=stamp)
    return project, pdf, f"doi:{doi}"


def _map_pending(project, pdf, work):
    from draftpaper_cli.literature_local_attachments import register_local_attachment

    return register_local_attachment(project, work_id=work, path=pdf,
                                     expected_content_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())


def test_pending_local_pdf_becomes_readable_only_after_explicit_verified_parse(tmp_path):
    from draftpaper_cli.literature_sources import _registered_pdf_paths
    from draftpaper_cli.mineru_adapter import parse_literature_document

    root, pdf, work = _pending_pdf_project(tmp_path)
    before_bib = (root / "references/library.bib").read_bytes()
    mapped = _map_pending(root, pdf, work)
    assert mapped["status"] == "registered" and mapped["parsed"] is False
    assert mapped["binding_state"] == "awaiting_document_verification"
    registry = (root / "references/literature_source_registry.json").read_bytes()
    manifest = json.loads((root / "references/literature_output_manifest.json").read_bytes())
    assert manifest["source_registry_sha256"] == "sha256:" + hashlib.sha256(registry).hexdigest()
    assert project_registry_items(root) == [] and _registered_pdf_paths(root) == []
    assert (root / "references/library.bib").read_bytes() == before_bib

    parsed = parse_literature_document(root, pdf, work_id=work, parser="pypdf", remote_consent="deny")
    assert parsed["binding"]["status"] == "bound" and parsed["receipt"]["remote_upload"] is False
    record, = project_registry_items(root)
    assert record["work_id"] == work
    assert {entry["source_type"] for entry in record["source_records"]} == {"online_search", "local_import"}
    assert not record.get("user_confirmed")
    assert read_shared_literature_snapshot(root, scope="confirmed")["items"] == []
    row, = read_shared_literature_snapshot(root, evidence_work_ids={work}, required_parse_capabilities={"text"})["items"]
    assert row["attachment_state"] == "content_verified" and row["evidence_passages"]
    assert not row.get("abstract") and row["local_abstract_status"] == "awaiting_material"
    assert {entry["section"] for entry in row["evidence_passages"]} <= {"methods", "results", "discussion"}
    assert all(entry["text"] != _PENDING_TITLE for entry in row["evidence_passages"])
    assert row["verified_pdf_links"] == [{"kind": "local", "href": pdf.as_uri()}]
    again = parse_literature_document(root, pdf, work_id=work, parser="pypdf", remote_consent="deny")
    assert again["status"] == "cached" and again["receipt_path"] == parsed["receipt_path"]
    assert len(project_registry_items(root)[0]["document_parses"]) == 1


def test_pending_local_pdf_first_page_without_document_sections_is_not_evidence(tmp_path, monkeypatch):
    from draftpaper_cli.mineru_adapter import parse_literature_document

    root, pdf, work = _pending_pdf_project(tmp_path)
    _map_pending(root, pdf, work)
    front = "\n".join([_PENDING_TITLE, f"DOI: {_PENDING_DOI}", "Author affiliation and cover information",
                       "Materials and astronomy methods are listed in this index, not presented as findings."])
    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages", lambda *args, **kwargs: [
        {"page": 1, "text": front, "char_count": len(front)},
    ])
    monkeypatch.setattr("draftpaper_cli.mineru_adapter.assess_extraction_quality", lambda *args, **kwargs: {"status": "passed"})
    result = parse_literature_document(root, pdf, work_id=work, parser="pypdf", remote_consent="deny")
    assert result["status"] == "awaiting_document_review"
    assert result["reason"] == "pending_local_abstract_or_body_missing"
    assert project_registry_items(root) == []


@pytest.mark.parametrize(("doi", "document_doi", "stamp"), [
    (_PENDING_DOI, "10.1000/another-article", ""),
    ("10.48550/arxiv.2501.12345v2", None, "arXiv:2501.12345v1 [astro-ph.GA] 13 Jan 2025"),
])
def test_pending_local_pdf_wrong_identity_or_version_never_enters_bibliography(tmp_path, doi, document_doi, stamp):
    from draftpaper_cli.mineru_adapter import parse_literature_document

    root, pdf, work = _pending_pdf_project(tmp_path, doi=doi, document_doi=document_doi, stamp=stamp)
    before_bib = (root / "references/library.bib").read_bytes()
    _map_pending(root, pdf, work)
    parsed = parse_literature_document(root, pdf, work_id=work, parser="pypdf", remote_consent="deny")
    assert parsed["status"] == "identity_conflict"
    assert parsed["receipt"]["remote_upload"] is False
    assert project_registry_items(root) == []
    assert (root / "references/library.bib").read_bytes() == before_bib


def test_pending_local_pdf_requires_reviewed_exact_file_before_extraction(tmp_path, monkeypatch):
    from draftpaper_cli.mineru_adapter import parse_literature_document

    root, pdf, work = _pending_pdf_project(tmp_path)
    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages",
                        lambda *_: pytest.fail("Pending PDF was extracted without its exact mapping"))
    with pytest.raises(ValueError, match="register-local-attachment"):
        parse_literature_document(root, pdf, work_id=work, parser="pypdf", remote_consent="deny")
    assert project_registry_items(root) == []


@pytest.mark.parametrize(("change", "error"), [
    ("bytes", "bytes changed"),
    ("revoked", "access is restricted"),
    ("remote", "require pypdf"),
    ("consent", "require pypdf"),
    ("discovery", "discovery changed"),
])
def test_pending_local_pdf_rechecks_inputs_and_route_before_extraction(tmp_path, monkeypatch, change, error):
    from draftpaper_cli.literature_sources import _read_registry, _write_registry
    from draftpaper_cli.mineru_adapter import parse_literature_document
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch

    root, pdf, work = _pending_pdf_project(tmp_path)
    _map_pending(root, pdf, work)
    options = {"parser": "pypdf", "remote_consent": "deny"}
    if change == "bytes":
        _write_readable_shared_pdf(pdf, _PENDING_TITLE, "10.1000/changed-file")
    elif change == "revoked":
        with literature_transaction(root):
            registry = _read_registry(root)
            registry["sources"][0]["access_policy"] = "revoked"
            _write_registry(root, registry)
    elif change == "remote":
        options = {"parser": "mineru", "remote_consent": "once"}
    elif change == "consent":
        options["remote_consent"] = "project"
    else:
        active, manifest = enrich_with_paper_fetch(root, [{
            "title": _PENDING_TITLE, "doi": _PENDING_DOI, "year": "2026", "authors": ["A. Author"],
            "source": "crossref", "source_type": "online_search",
        }], fetch_policy_mode="resolve_only")
        assert active == []
        write_reference_outputs(root, active, search_queries={"paper_fetch_pipeline": manifest})
    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages",
                        lambda *_: pytest.fail("Unverified or unauthorized PDF was extracted"))
    with pytest.raises(ValueError, match=error):
        parse_literature_document(root, pdf, work_id=work, **options)
    assert project_registry_items(root) == []


def test_pending_local_pdf_revoked_during_extraction_does_not_publish(tmp_path, monkeypatch):
    from draftpaper_cli import mineru_adapter
    from draftpaper_cli.literature_sources import _read_registry, _write_registry

    root, pdf, work = _pending_pdf_project(tmp_path)
    _map_pending(root, pdf, work)
    prior_bib = (root / "references/library.bib").read_bytes()
    extract = mineru_adapter.extract_pypdf_pages

    def revoke_after_read(snapshot):
        pages = extract(snapshot)
        with literature_transaction(root):
            registry = _read_registry(root)
            registry["sources"][0]["access_policy"] = "revoked"
            _write_registry(root, registry)
        return pages

    monkeypatch.setattr(mineru_adapter, "extract_pypdf_pages", revoke_after_read)
    with pytest.raises(ValueError, match="access is restricted"):
        mineru_adapter.parse_literature_document(root, pdf, work_id=work, parser="pypdf", remote_consent="deny")
    assert project_registry_items(root) == []
    assert (root / "references/library.bib").read_bytes() == prior_bib
    assert _read_registry(root)["sources"][0]["access_policy"] == "revoked"


def test_pending_local_pdf_failed_publication_keeps_mapping_provisional(tmp_path, monkeypatch):
    from draftpaper_cli import literature_repository
    from draftpaper_cli.literature_sources import _registered_pdf_paths
    from draftpaper_cli.mineru_adapter import parse_literature_document

    root, pdf, work = _pending_pdf_project(tmp_path)
    _map_pending(root, pdf, work)
    source_registry = root / "references/literature_source_registry.json"
    before = source_registry.read_bytes()

    def stop(*args, **kwargs):
        raise RuntimeError("simulated publication failure")

    monkeypatch.setattr(literature_repository, "replace_literature_records", stop)
    with pytest.raises(RuntimeError, match="publication failure"):
        parse_literature_document(root, pdf, work_id=work, parser="pypdf", remote_consent="deny")
    assert source_registry.read_bytes() == before
    assert project_registry_items(root) == [] and _registered_pdf_paths(root) == []
    assert read_shared_literature_snapshot(root)["items"] == []


@pytest.mark.parametrize("marker,expected", [
    ("arXiv:2403.01234v1 [cs.CV] 12 Mar 2024", "identity_conflict"),
    ("", "identity_pending"),
])
def test_versioned_pdf_with_wrong_or_missing_stamp_cannot_bind(tmp_path, monkeypatch, marker, expected):
    from draftpaper_cli.literature_local_attachments import register_local_attachment
    from draftpaper_cli.mineru_adapter import parse_literature_document

    title, doi = "Verified observation from a synthetic benchmark", "10.48550/arxiv.2403.01234"
    root = create_project(root=tmp_path / "projects", idea=title, field="research methods").path
    write_reference_outputs(root, [{"title": title, "doi": doi, "arxiv_id": "2403.01234", "arxiv_version": "v2",
                                  "authors": ["A. Author"], "reference_origin": "manual"}])
    work_id = f"doi:{doi}"
    pdf = tmp_path / "unproven.pdf"
    _write_readable_shared_pdf(pdf, title, doi, arxiv_stamp=marker)
    register_local_attachment(root, work_id=work_id, path=pdf,
                              expected_content_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())

    def forbidden(*args, **kwargs):
        pytest.fail("Unverified versioned attachment must not be sent to a remote parser")

    monkeypatch.setattr("draftpaper_cli.mineru_agent_client.parse_with_official_agent", forbidden)
    outcome = parse_literature_document(root, pdf, work_id=work_id, parser="mineru", mineru_route="official-agent",
                                       remote_consent="once", document_class="published-public")
    assert outcome["status"] == expected
    assert outcome["receipt"]["remote_upload"] is False
    diagnostic = json.loads((root / outcome["diagnostic"]).read_text(encoding="utf-8"))
    assert diagnostic["identity"]["status"] == expected
    assert diagnostic["document_id"] == "sha256:" + hashlib.sha256(pdf.read_bytes()).hexdigest()
    row = read_shared_literature_snapshot(root)["items"][0]
    assert not row.get("document_parses")
    assert not row.get("verified_pdf_links")
    assert not row.get("user_confirmed")
    assert pdf.is_file()


def test_same_bytes_stop_being_current_evidence_when_selected_preprint_version_changes(tmp_path):
    from draftpaper_cli.literature_local_attachments import register_local_attachment
    from draftpaper_cli.mineru_adapter import parse_literature_document

    title, doi = "Verified observation from a synthetic benchmark", "10.48550/arxiv.2403.01234"
    root = create_project(root=tmp_path / "projects", idea=title, field="research methods").path
    work_id = f"doi:{doi}"
    write_reference_outputs(root, [{"title": title, "doi": doi, "arxiv_id": "2403.01234", "arxiv_version": "v2",
                                  "authors": ["A. Author"], "reference_origin": "manual"}])
    pdf = tmp_path / "known-v2.pdf"
    _write_readable_shared_pdf(pdf, title, doi, arxiv_stamp="arXiv:2403.01234v2 [cs.CV] 12 Mar 2024")
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    register_local_attachment(root, work_id=work_id, path=pdf, expected_content_sha256=digest)
    kwargs = dict(work_id=work_id, use_mineru=False, parser="pypdf", document_class="published-public")
    parsed = parse_literature_document(root, pdf, **kwargs)
    assert parsed["binding"]["status"] == "bound"
    assert read_shared_literature_snapshot(root)["items"][0]["verified_pdf_links"]
    parsed_file = root / parsed["receipt_path"]
    previous_receipt = parsed_file.read_bytes()
    rows = project_registry_items(root)
    rows[0]["arxiv_version"] = "v3"
    replace_literature_records(root, rows)
    row = read_shared_literature_snapshot(root)["items"][0]
    assert not row.get("verified_pdf_links")
    assert not row.get("evidence_passages")
    assert row["parser_state"] == "verification_required"
    assert "preprint_version_conflict" in row["evidence_issues"]
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert model["items"][0]["pdf_links"] == []
    assert any("预印本版本" in action["zh-CN"] and "preprint version" in action["en"]
               for action in model["items"][0]["pending_actions"])
    assert pdf.as_uri() not in (root / "references/review/index.html").read_text(encoding="utf-8")
    assert parsed_file.read_bytes() == previous_receipt
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == digest
    assert parse_literature_document(root, pdf, **kwargs)["status"] == "identity_conflict"


def test_rechecking_same_pdf_can_restore_local_link_without_retiring_legacy_receipt(tmp_path):
    from draftpaper_cli.literature_local_attachments import register_local_attachment
    from draftpaper_cli.mineru_adapter import parse_literature_document

    title, doi = "A versioned synthetic benchmark for repeated observation", "10.48550/arxiv.2403.01234"
    root = create_project(root=tmp_path / "projects", idea=title, field="research methods").path
    work_id = f"doi:{doi}"
    write_reference_outputs(root, [{"title": title, "doi": doi, "arxiv_id": "2403.01234",
                                  "authors": ["A. Author"], "reference_origin": "manual"}])
    pdf = tmp_path / "same.pdf"
    _write_readable_shared_pdf(pdf, title, doi, arxiv_stamp="arXiv:2403.01234v2 [cs.CV] 12 Mar 2024")
    register_local_attachment(root, work_id=work_id, path=pdf,
                              expected_content_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())
    options = {"work_id": work_id, "use_mineru": False, "parser": "pypdf", "document_class": "published-public"}
    first = parse_literature_document(root, pdf, **options)
    assert first["binding"]["status"] == "bound"
    old_receipt = root / first["receipt_path"]
    saved_bytes = old_receipt.read_bytes()
    rows = project_registry_items(root)
    rows[0]["arxiv_version"] = "v2"
    replace_literature_records(root, rows)
    assert not read_shared_literature_snapshot(root)["items"][0].get("verified_pdf_links")
    repaired = parse_literature_document(root, pdf, **options)
    assert repaired["binding"]["status"] == "bound"
    assert repaired["receipt_path"] != first["receipt_path"]
    row = read_shared_literature_snapshot(root)["items"][0]
    assert row["verified_pdf_links"] == [{"kind": "local", "href": pdf.as_uri()}]
    assert len(row["document_parses"]) == 1
    assert row["evidence_passages"]
    assert old_receipt.read_bytes() == saved_bytes
    assert len(project_registry_items(root)[0]["document_parses"]) == 2


def test_registered_versioned_pdf_without_readable_title_cannot_be_uploaded_without_work_id(tmp_path, monkeypatch):
    from draftpaper_cli.literature_local_attachments import register_local_attachment
    from draftpaper_cli.mineru_adapter import parse_literature_document

    root = create_project(root=tmp_path / "projects", idea="Fixture for exact local source", field="research methods").path
    doi = "10.48550/arxiv.2403.01234"
    write_reference_outputs(root, [{"title": "Selected preprint with explicit revision", "doi": doi,
                                  "arxiv_id": "2403.01234", "arxiv_version": "v2", "reference_origin": "manual"}])
    pdf = tmp_path / "wrong.pdf"
    _write_readable_shared_pdf(pdf, "This is another document entirely", "10.1000/another-document")
    register_local_attachment(root, work_id=f"doi:{doi}", path=pdf,
                              expected_content_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())

    def forbidden(*args, **kwargs):
        pytest.fail("Do not upload a versioned registered attachment just because work_id was omitted")

    monkeypatch.setattr("draftpaper_cli.mineru_agent_client.parse_with_official_agent", forbidden)
    result = parse_literature_document(root, pdf, parser="mineru", mineru_route="official-agent",
                                      remote_consent="once", document_class="published-public")
    assert result["status"] == "identity_pending"
    assert result["receipt"]["identity_reason"] == "preprint_version_unverified"
    assert result["receipt"]["remote_upload"] is False


def test_registering_versioned_work_invalidates_preexisting_unbound_document_cache(tmp_path):
    from draftpaper_cli.literature_local_attachments import register_local_attachment
    from draftpaper_cli.mineru_adapter import parse_literature_document

    root = create_project(root=tmp_path / "projects", idea="Registration after standalone parse", field="research methods").path
    doi = "10.48550/arxiv.2403.01234"
    write_reference_outputs(root, [{"title": "Selected preprint with explicit revision", "doi": doi,
                                  "arxiv_id": "2403.01234", "arxiv_version": "v2", "reference_origin": "manual"}])
    pdf = tmp_path / "earlier-unbound.pdf"
    _write_readable_shared_pdf(pdf, "This is a completely different document", "10.1000/other")
    options = {"use_mineru": False, "parser": "pypdf", "document_class": "published-public"}
    previous = parse_literature_document(root, pdf, **options)
    assert previous["binding"]["status"] == "unresolved"
    assert previous["receipt"]["work_id"].startswith("document:")
    receipt = root / previous["receipt_path"]
    old_bytes = receipt.read_bytes()
    register_local_attachment(root, work_id=f"doi:{doi}", path=pdf,
                              expected_content_sha256=hashlib.sha256(pdf.read_bytes()).hexdigest())

    result = parse_literature_document(root, pdf, **options)
    assert result["status"] == "identity_pending"
    assert result["receipt"]["identity_reason"] == "preprint_version_unverified"
    assert not read_shared_literature_snapshot(root)["items"][0].get("verified_pdf_links")
    assert receipt.read_bytes() == old_bytes


def test_local_attachment_preserves_online_scores_for_shared_work(tmp_path, monkeypatch):
    import socket

    from draftpaper_cli import mineru_adapter
    from draftpaper_cli.literature_merge import sync_literature_sources
    from draftpaper_cli.literature_sources import register_literature_source

    network_calls = []

    def no_network(*args, **kwargs):
        network_calls.append(1)
        raise AssertionError("Local literature integration must not access the network")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)
    title, doi = "A shared classification benchmark", "10.1000/shared-local-score"
    root = create_project(root=tmp_path / "projects", idea=title, field="science").path
    write_reference_outputs(root, [{
        "title": title, "authors": ["A. Author"], "doi": doi,
        "abstract": "A synthetic benchmark for data and classification methods.",
        "source": "openalex", "reference_origin": "supplemental_external",
        "retained": True, "selection_policy": "user_curated_preserve",
        "source_records": [{"source_type": "online_search", "provider": "openalex"}],
    }])
    rows = project_registry_items(root)
    scores = {"citation_weight": 0.73, "relevance_score": 0.81, "journal_score": 0.67}
    rows[0].update({**scores, "score_status": dict.fromkeys(scores, "computed"),
                    "score_provenance": {"policy_id": "fixture-policy", "context_hash": "fixture-context"},
                    "score_context_hash": "fixture-context", "current_project_use": "method_reference",
                    "deep_summary": {"methods": "User-reviewed method summary",
                                     "limitations": "Preserve this human-authored limitation"}})
    replace_literature_records(root, rows)
    baseline = project_registry_items(root)[0]
    work_id = baseline["work_id"]
    note = root / "guidance/learning/literature/user-note.md"
    note.parent.mkdir(parents=True)
    note.write_text("Keep my learning note", encoding="utf-8")
    folder = tmp_path / "local-papers"
    folder.mkdir()
    pdf = folder / "benchmark.pdf"
    _write_readable_shared_pdf(pdf, title, doi)
    pdf.with_suffix(".json").write_text(json.dumps({
        "title": title, "doi": doi, "authors": ["A. Author"]}), encoding="utf-8")
    pdf_hash = hashlib.sha256(pdf.read_bytes()).hexdigest()
    register_literature_source(root, source_type="local_folder", path=folder)
    preview = sync_literature_sources(root)
    assert preview["proposed_count"] == 1 and preview["incoming_count"] == 1
    sync_literature_sources(root, apply=True, packet_hash=preview["packet_hash"])
    merged = project_registry_items(root)
    assert len(merged) == 1 and merged[0]["work_id"] == work_id
    for field in (*scores, "score_status", "score_provenance", "score_context_hash", "deep_summary"):
        assert merged[0][field] == baseline[field]
    assert all(record in merged[0]["source_records"] for record in baseline["source_records"])
    assert any(record.get("source_type") == "local_import" for record in merged[0]["source_records"])

    extraction_calls = []
    extract = mineru_adapter.extract_pypdf_pages

    def counted_extract(*args, **kwargs):
        extraction_calls.append(1)
        return extract(*args, **kwargs)

    monkeypatch.setattr(mineru_adapter, "extract_pypdf_pages", counted_extract)
    options = {"use_mineru": False, "parser": "pypdf", "remote_consent": "deny", "work_id": work_id}
    parsed = mineru_adapter.parse_literature_document(root, pdf, **options)
    assert parsed["status"] == "parsed" and parsed["binding"]["status"] == "bound"
    assert parsed["receipt"]["quality"]["status"] == "passed"
    assert not parsed["receipt"]["remote_upload"]
    cached = mineru_adapter.parse_literature_document(root, pdf, **options)
    assert cached["status"] == "cached" and len(extraction_calls) == 1
    shared = read_shared_literature_snapshot(root, evidence_work_ids={work_id},
                                              required_parse_capabilities={"text"})
    assert len(shared["items"]) == 1
    row = shared["items"][0]
    assert row["attachment_state"] == "content_verified"
    assert row["evidence_passages"] and row["parse_requirement_state"]["status"] == "satisfied"
    for field in (*scores, "score_status", "score_provenance", "score_context_hash"):
        assert row[field] == baseline[field]
    current = project_registry_items(root)[0]
    assert current["deep_summary"] == baseline["deep_summary"]
    assert len(current["document_parses"]) == 1
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert model["counts"]["total"] == 1
    assert {"online_search", "local_import"} <= set(model["items"][0]["source_types"])
    for field, value in scores.items():
        assert model["items"][0]["scores"][field] == {"value": value, "status": "computed"}
    for relative in ("references/review/index.html", "references/literature_summaries/index.html"):
        html = (root / relative).read_text(encoding="utf-8")
        assert title in html
        assert all(str(value) in html for value in scores.values())
        assert "online_search" in html and "local_import" in html
    assert not (root / "references/literature_confirmation_receipt.json").exists()
    assert note.read_text(encoding="utf-8") == "Keep my learning note"
    assert hashlib.sha256(pdf.read_bytes()).hexdigest() == pdf_hash
    assert not network_calls


def _shared_work(tmp_path):
    root = create_project(root=tmp_path, idea="Shared source permissions", field="science").path
    write_reference_outputs(root, [{"title": "Shared source evidence", "doi": "10.1000/source-policy", "reference_origin": "manual"}])
    rows = project_registry_items(root)
    rows[0].update({
        "current_project_use": "method_reference",
        "source_records": [
            {"source_id": "first", "source_type": "local_import", "file_id": "a" * 64},
            {"source_id": "second", "source_type": "local_import", "file_id": "a" * 64},
        ],
    })
    replace_literature_records(root, rows)
    _sources(root, first="user_curated_preserve", second="user_curated_preserve")
    return root, rows[0]["work_id"]


def _sources(root, *, first, second):
    with literature_transaction(root):
        (root / "references/literature_source_registry.json").write_text(json.dumps({
            "schema_version": "dpl.literature_source_registry.v1",
            "source_count": 2,
            "sources": [
                {"source_id": "first", "retention_policy": first},
                {"source_id": "second", "retention_policy": second},
            ],
        }), encoding="utf-8")


def _bind(root, work_id):
    return bind_document_parse(root, receipt={
        "input_sha256": "sha256:" + "a" * 64,
        "document_id": "sha256:" + "a" * 64,
        "work_id": work_id,
        "parser": "pypdf",
        "parser_version": "1",
        "status": "parsed",
        "identity_status": "bound",
    }, normalized={"work_id": work_id}, passages=[{"text": "Verified shared passage", "page": 1}])


def test_parse_receipt_records_only_matching_source_content(tmp_path):
    root, work_id = _shared_work(tmp_path)
    rows = project_registry_items(root)
    rows[0]["source_records"][1]["file_id"] = "b" * 64
    replace_literature_records(root, rows)
    _bind(root, work_id)
    receipt = project_registry_items(root)[0]["document_parses"][0]
    assert receipt.get("source_bindings") == [{"source_id": "first", "file_id": "sha256:" + "a" * 64}]


def test_revoked_source_requires_proven_remaining_derivation(tmp_path):
    root, work_id = _shared_work(tmp_path)
    _bind(root, work_id)
    rows = project_registry_items(root)
    rows[0].update({"abstract": "UNATTRIBUTED ABSTRACT", "screening_summary": {"methods": "UNATTRIBUTED METHOD"}})
    replace_literature_records(root, rows)
    notes = root / "guidance/user-notes.md"
    notes.parent.mkdir(exist_ok=True)
    notes.write_text("Keep my notes", encoding="utf-8")
    _sources(root, first="revoked", second="user_curated_preserve")
    authority = root / "references/literature_work_registry.json"
    before = authority.read_bytes()
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert shared.get("evidence_passages") == [{"text": "Verified shared passage", "page": 1}]
    assert shared.get("document_parses")
    assert "UNATTRIBUTED" not in json.dumps(shared)
    assert shared.get("basic_analysis_state") == "stale"
    assert authority.read_bytes() == before
    assert notes.read_text(encoding="utf-8") == "Keep my notes"


@pytest.mark.parametrize("mismatch", ["legacy", "other_content", "missing_source", "both_revoked"])
def test_unproven_alternative_source_cannot_restore_body(tmp_path, mismatch):
    root, work_id = _shared_work(tmp_path)
    _bind(root, work_id)
    rows = project_registry_items(root)
    if mismatch == "legacy":
        rows[0]["document_parses"][0].pop("source_bindings", None)
    elif mismatch == "other_content":
        rows[0]["source_records"][1]["file_id"] = "b" * 64
    elif mismatch == "missing_source":
        rows[0]["source_records"][1]["source_id"] = "not-registered"
    replace_literature_records(root, rows)
    _sources(root, first="revoked", second="revoked" if mismatch == "both_revoked" else "user_curated_preserve")
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert not shared.get("evidence_passages")
    assert not shared.get("document_parses")
    assert shared["evidence_access"] == "metadata_only"


def test_work_restriction_cannot_be_overridden_by_remaining_source(tmp_path):
    root, work_id = _shared_work(tmp_path)
    _bind(root, work_id)
    rows = project_registry_items(root)
    rows[0]["evidence_access"] = "metadata_only"
    replace_literature_records(root, rows)
    _sources(root, first="revoked", second="user_curated_preserve")
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert not shared.get("evidence_passages")
    assert not shared.get("document_parses")


def test_parser_may_use_matching_allowed_source_but_not_other_content(tmp_path):
    root, work_id = _shared_work(tmp_path)
    _sources(root, first="revoked", second="user_curated_preserve")
    assert document_body_read_issue(root, work_id=work_id, input_hash="a" * 64) is None
    assert document_body_read_issue(root, work_id=work_id, input_hash="b" * 64)["status"] == "skipped"


def test_explicit_core_rebinding_adds_proven_source_without_reparsing(tmp_path):
    root, work_id = _shared_work(tmp_path)
    rows = project_registry_items(root)
    rows[0]["source_records"][1]["file_id"] = "b" * 64
    replace_literature_records(root, rows)
    bound = _bind(root, work_id)
    evidence_file = root / bound["normalized_output"]
    evidence_bytes = evidence_file.read_bytes()
    rows = project_registry_items(root)
    rows[0]["source_records"][1]["file_id"] = "a" * 64
    replace_literature_records(root, rows)
    _sources(root, first="revoked", second="user_curated_preserve")
    assert not read_shared_literature_snapshot(root)["items"][0].get("evidence_passages")
    _bind(root, work_id)
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert shared.get("evidence_passages") == [{"text": "Verified shared passage", "page": 1}]
    assert len(shared["document_parses"]) == 1
    assert evidence_file.read_bytes() == evidence_bytes
