from __future__ import annotations

import io
import json
import urllib.request
from pathlib import Path

import pytest

from draftpaper_cli import references
from draftpaper_cli.literature_html import _quarantine_html
from draftpaper_cli.literature_merge import apply_literature_merge
from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot
from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch, request_literature_fulltext
from draftpaper_cli.project_scaffold import create_project


DOI = "10.1000/galaxy-scope"
TITLE = "Galaxy morphology from Euclid optical images"
ABSTRACT = "We measure galaxy morphology and redshift with optical images in a Euclid astronomy survey."
CONTRACT = {
    "schema_version": "dpl.literature_query.v3",
    "entity_anchors": ["Euclid", "galaxy morphology"],
    "discipline_anchors": [],
    "method_anchors": [],
    "generic_terms": [],
    "optional_terms": [],
    "discipline_hypotheses": ["astronomy"],
}


def _project(tmp_path):
    project = create_project(root=tmp_path, idea="Euclid galaxy morphology", field="astronomy").path
    (project / "references/query_contract.json").write_text(json.dumps(CONTRACT), encoding="utf-8")
    return project


def _paper(**values):
    return {
        "title": TITLE, "doi": DOI, "authors": ["A. Researcher"], "year": "2025",
        "source": "crossref", "source_type": "online_search", **values,
    }


@pytest.mark.parametrize("locator", [
    {"pdf_url": "https://example.invalid/candidate.pdf"},
    {"pdf_path": "unregistered-candidate.pdf"},
])
def test_projection_and_rebuild_do_not_read_pdf_locators(tmp_path, monkeypatch, locator):
    project = _project(tmp_path)
    accesses = []

    def urlopen(*args, **kwargs):
        accesses.append("network")
        return io.BytesIO(b"test transport, no real PDF")

    def local(path, **kwargs):
        accesses.append("local")
        return "Unregistered quick-read text"

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(references, "_extract_pdf_text_from_path", local)
    monkeypatch.setattr(references, "_extract_pdf_text_from_bytes", lambda *args, **kwargs: "Unbound remote text")

    references.write_reference_outputs(project, [_paper(abstract=ABSTRACT, reference_origin="manual", **locator)])
    references.refresh_reference_outputs(project)

    assert not accesses
    row, = json.loads((project / "references/literature_items.json").read_text(encoding="utf-8"))
    assert row["abstract"] == ABSTRACT and not row.get("pdf_text_excerpt")
    assert not row.get("document_parses")


def test_identity_only_match_without_readable_material_is_a_visible_pending_candidate(tmp_path):
    project = _project(tmp_path)
    active, manifest = enrich_with_paper_fetch(project, [_paper()], fetch_policy_mode="resolve_only")
    assert active == []
    assert manifest["attempted_count"] == 0
    assert manifest["active_count"] == 0
    assert manifest["identity_status_counts"] == {"resolved_exact": 1}
    report = json.loads((project / "references/quarantined_literature_candidates.json").read_text(encoding="utf-8"))
    held, = report["items"]
    assert held["doi"] == DOI
    assert held["postfetch_state"] == "review_required"
    assert held["citation_eligibility"] == "not_eligible_pending_review"
    assert held["postfetch_relevance"]["reason_codes"] == ["readable_material_missing"]

    result = references.write_reference_outputs(project, active, search_queries={"paper_fetch_pipeline": manifest})
    assert result["item_count"] == 0
    detail = (project / "references/literature_summaries/index.html").read_text(encoding="utf-8")
    assert TITLE in detail and DOI in detail
    assert "Identity checked; readable material missing" in detail
    assert "\u8eab\u4efd\u5df2\u6838\u9a8c\uff0c\u4ecd\u7f3a\u53ef\u8bfb\u6750\u6599" in detail


def test_sparse_default_rediscovery_does_not_remove_previously_readable_reference(tmp_path):
    project = _project(tmp_path)
    baseline = references.write_reference_outputs(project, [_paper(abstract=ABSTRACT)])
    assert baseline["item_count"] == 1
    active, manifest = enrich_with_paper_fetch(project, [_paper()], fetch_policy_mode="resolve_only")
    assert active == []
    assert manifest["quarantined_work_ids"] == []
    result = references.write_reference_outputs(project, active, search_queries={"paper_fetch_pipeline": manifest})
    assert result["item_count"] == 1
    saved, = json.loads((project / "references/literature_items.json").read_text(encoding="utf-8"))
    assert saved["doi"] == DOI and saved["abstract"] == ABSTRACT


def test_material_pending_index_does_not_display_a_url_as_a_doi(tmp_path):
    invalid_identifier = "https://example.invalid/item?token=qa-secret-marker"
    (tmp_path / "quarantined_literature_candidates.json").write_text(json.dumps({"items": [{
        "title": "Public metadata title", "doi": invalid_identifier, "postfetch_state": "review_required",
        "postfetch_relevance": {"reason_codes": ["readable_material_missing"]},
    }]}), encoding="utf-8")

    html = _quarantine_html(tmp_path)

    assert "Public metadata title" in html
    assert "qa-secret-marker" not in html


def _discover_material_pending(project, *items, mode="resolve_then_fetch_on_demand"):
    # Exhaust automatic acquisition without turning off explicit requests.
    (project / "references/literature_fetch_policy.json").write_text(
        json.dumps({"mode": mode, "max_fulltext_candidates": 0}), encoding="utf-8",
    )
    active, manifest = enrich_with_paper_fetch(project, list(items))
    assert active == [] and manifest["attempted_count"] == 0
    references.write_reference_outputs(project, active, search_queries={"paper_fetch_pipeline": manifest})


def _matching_article(command, *, document_doi=DOI, **_):
    output = Path(command[command.index("--output") + 1])
    identity_line = f"DOI: {document_doi}\n" if document_doi else ""
    output.write_text(json.dumps({
        "markdown": f"# {TITLE}\n{identity_line}\n# Methods\n{ABSTRACT}",
        "article": {"metadata": {"doi": DOI, "title": TITLE, "authors": ["A. Researcher"], "year": "2025"}},
    }), encoding="utf-8")
    return {"returncode": 0}


def test_identity_checked_pending_work_can_acquire_without_entering_library_before_review(tmp_path):
    project = _project(tmp_path)
    _discover_material_pending(project, _paper())
    work_id = f"doi:{DOI}"
    requests = []

    def runner(command, **kwargs):
        requests.append(command[command.index("--query") + 1])
        return _matching_article(command)

    denied = request_literature_fulltext(project, work_id=work_id, runner=runner)
    assert denied["status"] == "awaiting_permission"
    assert requests == [] and project_registry_items(project) == []
    empty_bib = (project / "references/library.bib").read_bytes()

    proposed = request_literature_fulltext(project, work_id=work_id, runner=runner, allow_network=True,
                                          document_class="published-public")
    reused = request_literature_fulltext(project, work_id=work_id, runner=runner)
    assert proposed["status"] == reused["status"] == "awaiting_binding"
    assert proposed["merge_preview"]["packet_hash"] == reused["merge_preview"]["packet_hash"]
    assert requests == [DOI]
    assert project_registry_items(project) == []
    assert (project / "references/library.bib").read_bytes() == empty_bib

    applied = apply_literature_merge(project, packet_hash=proposed["merge_preview"]["packet_hash"])
    assert applied["status"] == "applied" and applied["item_count"] == 1
    row, = project_registry_items(project)
    assert row["work_id"] == work_id
    assert row["postfetch_state"] == "accepted_active"
    assert ABSTRACT in row["pdf_text_excerpt"]
    assert not row.get("user_confirmed")
    assert read_shared_literature_snapshot(project, scope="confirmed")["items"] == []
    detail = (project / "references/literature_summaries/index.html").read_text(encoding="utf-8")
    assert '<section id="pending-material">' not in detail
    assert requests == [DOI]


@pytest.mark.parametrize("document_doi", ["10.1000/unrelated", None], ids=["wrong-doi", "missing-doi"])
def test_pending_work_requires_exact_document_body_doi(tmp_path, document_doi):
    project = _project(tmp_path)
    _discover_material_pending(project, _paper())
    result = request_literature_fulltext(
        project, work_id=f"doi:{DOI}", allow_network=True, document_class="published-public",
        runner=lambda command, **kwargs: _matching_article(command, document_doi=document_doi),
    )
    assert result["status"] == "awaiting_review"
    assert not result.get("merge_preview")
    assert project_registry_items(project) == []


@pytest.mark.parametrize(("work_id", "mode", "status"), [
    ("doi:10.1000/not-discovered", "resolve_then_fetch_on_demand", "work_unavailable"),
    (f"doi:{DOI}", "resolve_only", "awaiting_permission"),
])
def test_pending_work_respects_discovery_and_project_fetch_policy(tmp_path, work_id, mode, status):
    project = _project(tmp_path)
    _discover_material_pending(project, _paper(), mode=mode)

    def forbidden(*args, **kwargs):
        pytest.fail("An unavailable or policy-restricted work must not dispatch")

    response = request_literature_fulltext(project, work_id=work_id, allow_network=True,
                                          document_class="published-public", runner=forbidden)
    assert response["status"] == status
    assert project_registry_items(project) == []


def test_pending_material_apply_rechecks_current_discovery_receipt(tmp_path):
    project = _project(tmp_path)
    _discover_material_pending(project, _paper())
    result = request_literature_fulltext(project, work_id=f"doi:{DOI}", allow_network=True,
                                        document_class="published-public", runner=_matching_article)
    assert result["status"] == "awaiting_binding"

    _discover_material_pending(project, {**_paper(), "year": "2026"})

    with pytest.raises(ValueError, match="Pending discovery candidate changed"):
        apply_literature_merge(project, packet_hash=result["merge_preview"]["packet_hash"])
    assert project_registry_items(project) == []


def test_pending_material_addition_updates_compatible_snapshot_without_reranking_old_work(tmp_path):
    project = _project(tmp_path)
    original_doi = "10.1000/archived-work"
    original_id = f"doi:{original_doi}"
    references.write_reference_outputs(project, [{
        **_paper(abstract=ABSTRACT, reference_origin="manual"),
        "doi": original_doi, "title": "Independent archive of Euclid galaxy morphology",
        "manual_note": "This author note belongs to the earlier work.",
    }])
    baseline, = project_registry_items(project)
    _discover_material_pending(project, _paper())
    result = request_literature_fulltext(project, work_id=f"doi:{DOI}", allow_network=True,
                                        document_class="published-public", runner=_matching_article)
    assert result["status"] == "awaiting_binding"
    apply_literature_merge(project, packet_hash=result["merge_preview"]["packet_hash"])
    summary = json.loads((project / "references/literature_snapshot.json").read_text(encoding="utf-8"))
    assert set(summary["work_ids"]) == {original_id, f"doi:{DOI}"}
    assert set(summary["active_work_ids"]) == set(summary["work_ids"])
    original = next(row for row in project_registry_items(project) if row["work_id"] == original_id)
    for field in ("manual_note", "score_status", "score_provenance", "citation_weight", "journal_score"):
        assert original[field] == baseline[field]
    assert read_shared_literature_snapshot(project, scope="confirmed")["items"] == []


@pytest.mark.parametrize("conflicting_year", [False, True], ids=["same-work", "conflicting-work"])
def test_pending_material_request_distinguishes_duplicate_observations_from_identity_conflicts(
    tmp_path, conflicting_year,
):
    project = _project(tmp_path)
    first = _paper(search_context="idea", search_query="Euclid optical morphology",
                   source_records=[{"source_type": "online_search", "provider": "crossref"}])
    second = _paper(search_context="methods", search_query="Euclid morphology methods",
                    source_records=[{"source_type": "online_search", "provider": "openalex"}])
    if conflicting_year:
        second["year"] = "2024"
    _discover_material_pending(project, first, second)
    requests = []

    def runner(command, **kwargs):
        requests.append(command[command.index("--query") + 1])
        return _matching_article(command)

    result = request_literature_fulltext(project, work_id=f"doi:{DOI}", allow_network=True,
                                        document_class="published-public", runner=runner)
    assert project_registry_items(project) == []
    if conflicting_year:
        assert result["status"] == "work_unavailable" and not requests
        return

    assert result["status"] == "awaiting_binding" and requests == [DOI]
    apply_literature_merge(project, packet_hash=result["merge_preview"]["packet_hash"])
    row, = project_registry_items(project)
    assert row["work_id"] == f"doi:{DOI}"
    assert {"idea", "methods"} <= set(row["search_contexts"])
    assert set(row["search_queries"]) == {"Euclid optical morphology", "Euclid morphology methods"}
    assert {record["provider"] for record in row["source_records"]} == {"crossref", "openalex"}
