import json

import pytest

from draftpaper_cli.document_parse_binding import bind_document_parse, parse_storage_key
from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot, replace_literature_records
from draftpaper_cli.literature_transactions import literature_transaction
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Field-scoped literature analysis", field="science").path
    write_reference_outputs(root, [{"title": "A scientific method", "doi": "10.1000/analysis", "reference_origin": "manual", "abstract": "Original abstract", "screening_summary": {"limitations": "Keep the author's note"}}])
    return root, project_registry_items(root)[0]["work_id"]


def _bind(root, work_id):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding

    analysis = {"methods": "Title-based explanation", "research_question": "Abstract-based explanation"}
    packet = prepare_analysis_binding(read_shared_literature_snapshot(root), work_id=work_id, summary_field="screening_summary", analysis=analysis,
                                      dependencies={"methods": [{"kind": "field", "work_id": work_id, "field": "title"}], "research_question": [{"kind": "field", "work_id": work_id, "field": "abstract"}]})
    return bind_literature_analysis(root, packet=packet, analysis=analysis)


def test_core_binding_and_reader_hide_only_changed_analysis_field(tmp_path):
    root, work_id = _project(tmp_path)
    _bind(root, work_id)
    rows = project_registry_items(root)
    assert rows[0]["screening_summary"]["limitations"] == "Keep the author's note"
    rows[0]["abstract"] = "Revised abstract"
    replace_literature_records(root, rows)
    canonical = root / "references/literature_work_registry.json"
    before = canonical.read_bytes()
    result = read_shared_literature_snapshot(root)["items"][0]
    assert result["screening_summary"]["methods"] == "Title-based explanation"
    assert "research_question" not in result["screening_summary"]
    assert result["analysis_field_states"]["screening_summary"]["research_question"]["reason"] == "input_field_changed"
    assert canonical.read_bytes() == before
    assert project_registry_items(root)[0]["screening_summary"]["research_question"] == "Abstract-based explanation"
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert model["items"][0]["states"]["analysis"] == "stale"
    actions = model["items"][0]["pending_actions"]
    assert any("研究问题" in row["zh-CN"] and "Research question" in row["en"] for row in actions)
    assert "Abstract-based explanation" not in (root / "references/review/index.html").read_text(encoding="utf-8")


def test_old_prepared_analysis_is_rejected_without_overwriting_author_content(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding

    root, work_id = _project(tmp_path)
    analysis = {"methods": "Stale proposal"}
    packet = prepare_analysis_binding(read_shared_literature_snapshot(root), work_id=work_id, summary_field="screening_summary", analysis=analysis,
                                      dependencies={"methods": [{"kind": "field", "work_id": work_id, "field": "abstract"}]})
    rows = project_registry_items(root)
    rows[0]["abstract"] = "New abstract"
    replace_literature_records(root, rows)
    before = project_registry_items(root)
    with pytest.raises(ValueError, match="[Ss]tale|[Ii]nvalid"):
        bind_literature_analysis(root, packet=packet, analysis=analysis)
    assert project_registry_items(root) == before


@pytest.mark.parametrize("new_current_pdf", [False, True])
def test_source_withdrawal_preserves_only_analysis_proven_by_allowed_parse(tmp_path, new_current_pdf):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding

    root, work_id = _project(tmp_path)
    rows = project_registry_items(root)
    content_hash = "sha256:" + "a" * 64
    rows[0]["source_records"] = [{"source_id": name, "file_id": content_hash} for name in ("first", "second")]
    replace_literature_records(root, rows)
    sources = {"schema_version": "dpl.literature_source_registry.v1", "sources": [{"source_id": name, "retention_policy": "user_curated_preserve"} for name in ("first", "second")]}
    path = root / "references/literature_source_registry.json"
    with literature_transaction(root):
        path.write_text(json.dumps(sources), encoding="utf-8")
    bind_document_parse(root, receipt={"input_sha256": content_hash, "work_id": work_id, "parser": "pypdf", "parser_version": "1", "status": "parsed", "identity_status": "bound"}, normalized={"work_id": work_id}, passages=[{"page": 1, "text": "Trusted method paragraph"}])
    snapshot = read_shared_literature_snapshot(root)
    receipt = snapshot["items"][0]["document_parses"][0]
    analysis = {"methods": "Explanation from the trusted paragraph", "research_question": "Explanation from the abstract"}
    packet = prepare_analysis_binding(snapshot, work_id=work_id, summary_field="screening_summary", analysis=analysis,
                                      dependencies={"methods": [{"kind": "passage", "work_id": work_id, "parse_key": parse_storage_key(receipt), "passage_index": 0}], "research_question": [{"kind": "field", "work_id": work_id, "field": "abstract"}]})
    bind_literature_analysis(root, packet=packet, analysis=analysis)
    if new_current_pdf:
        rows = project_registry_items(root)
        rows[0]["last_document_parse_receipt"] = {"input_sha256": "sha256:" + "b" * 64}
        replace_literature_records(root, rows)
    sources["sources"][0]["retention_policy"] = "revoked"
    with literature_transaction(root):
        path.write_text(json.dumps(sources), encoding="utf-8")
    result = read_shared_literature_snapshot(root)["items"][0]
    assert result.get("screening_summary", {}) == ({} if new_current_pdf else {"methods": "Explanation from the trusted paragraph"})
    assert result["analysis_field_states"]["screening_summary"]["methods"]["status"] == ("stale" if new_current_pdf else "current")
    assert result["analysis_field_states"]["screening_summary"]["research_question"]["status"] == "stale"


def test_partial_rebinding_preserves_other_bound_fields_and_manual_notes(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding

    root, work_id = _project(tmp_path)
    _bind(root, work_id)
    analysis = {"methods": "Updated method explanation"}
    packet = prepare_analysis_binding(read_shared_literature_snapshot(root), work_id=work_id, summary_field="screening_summary", analysis=analysis,
                                      dependencies={"methods": [{"kind": "field", "work_id": work_id, "field": "title"}]})
    bind_literature_analysis(root, packet=packet, analysis=analysis)
    result = read_shared_literature_snapshot(root)["items"][0]
    assert result["screening_summary"] == {"methods": "Updated method explanation", "research_question": "Abstract-based explanation", "limitations": "Keep the author's note"}
    assert all(row["status"] == "current" for row in result["analysis_field_states"]["screening_summary"].values())


def test_empty_active_scope_does_not_verify_all_candidate_pdf_bodies(tmp_path, monkeypatch):
    root, _ = _project(tmp_path)
    calls = []
    monkeypatch.setattr("draftpaper_cli.literature_read_policy.apply_shared_read_policy", lambda root, item, sources: calls.append(item["work_id"]))
    result = read_shared_literature_snapshot(root, scope="active")
    assert result["status"] == "awaiting_admission" and not result["items"]
    assert calls == []


def test_prepared_analysis_does_not_overwrite_later_author_edit(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding

    root, work_id = _project(tmp_path)
    analysis = {"limitations": "Suggested replacement"}
    packet = prepare_analysis_binding(read_shared_literature_snapshot(root), work_id=work_id,
                                      summary_field="screening_summary", analysis=analysis,
                                      dependencies={"limitations": [{"kind": "field", "work_id": work_id, "field": "title"}]})
    rows = project_registry_items(root)
    rows[0]["screening_summary"]["limitations"] = "Later author revision"
    replace_literature_records(root, rows)
    before = project_registry_items(root)
    with pytest.raises(ValueError, match="[Ss]tale|[Cc]onflict|[Cc]hanged"):
        bind_literature_analysis(root, packet=packet, analysis=analysis)
    assert project_registry_items(root) == before


def test_new_automatic_summary_is_bound_but_manual_summary_is_not_upgraded(tmp_path):
    root = create_project(root=tmp_path, idea="Generated summaries with actual dependencies", field="science").path
    write_reference_outputs(root, [
        {"title": "Generated paper", "doi": "10.1000/generated", "reference_origin": "manual",
         "abstract": "Our objective is to investigate classification. The method uses a small model."},
        {"title": "Manual paper", "doi": "10.1000/manual", "reference_origin": "manual",
         "deep_summary": {"methods": "Keep the handwritten explanation"}},
    ])
    rows = {row["doi"]: row for row in project_registry_items(root)}
    generated = rows["10.1000/generated"]
    assert generated.get("analysis_bindings", {}).get("deep_summary")
    assert not rows["10.1000/manual"].get("analysis_bindings")
    assert rows["10.1000/manual"]["deep_summary"]["methods"] == "Keep the handwritten explanation"
    generated["abstract"] = "Revised objective and new method statement."
    replace_literature_records(root, list(rows.values()))
    result = {row["doi"]: row for row in read_shared_literature_snapshot(root)["items"]}
    assert "methods" not in result["10.1000/generated"].get("deep_summary", {})
    assert result["10.1000/generated"]["analysis_field_states"]["deep_summary"]["methods"]["status"] == "stale"
    assert result["10.1000/manual"]["deep_summary"]["methods"] == "Keep the handwritten explanation"


def test_stale_screening_replacement_never_falls_back_to_older_deep_summary(tmp_path):
    root, work_id = _project(tmp_path)
    _bind(root, work_id)
    rows = project_registry_items(root)
    rows[0]["title"] = "Changed title"
    rows[0]["abstract"] = "Changed abstract"
    rows[0]["deep_summary"] = {"methods": "OBSOLETE DEEP EXPLANATION"}
    replace_literature_records(root, rows)
    html = (root / "references/review/index.html").read_text(encoding="utf-8")
    assert "OBSOLETE DEEP EXPLANATION" not in html
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert model["items"][0]["states"]["analysis"] == "stale"


def test_explicit_rebinding_of_hidden_stale_field_preserves_other_author_fields(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding

    root, work_id = _project(tmp_path)
    _bind(root, work_id)
    rows = project_registry_items(root)
    rows[0]["abstract"] = "Revised abstract with a new question"
    replace_literature_records(root, rows)
    snapshot = read_shared_literature_snapshot(root)
    assert "research_question" not in snapshot["items"][0]["screening_summary"]
    analysis = {"research_question": "Explicitly reviewed revised question"}
    packet = prepare_analysis_binding(snapshot, work_id=work_id, summary_field="screening_summary", analysis=analysis,
                                      dependencies={"research_question": [{"kind": "field", "work_id": work_id, "field": "abstract"}]})
    bind_literature_analysis(root, packet=packet, analysis=analysis)
    item = read_shared_literature_snapshot(root)["items"][0]
    assert item["screening_summary"]["research_question"] == analysis["research_question"]
    assert item["screening_summary"]["methods"] == "Title-based explanation"
    assert item["screening_summary"]["limitations"] == "Keep the author's note"


def test_reapplying_same_unchanged_analysis_is_idempotent(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding

    root, work_id = _project(tmp_path)
    analysis = {"methods": "A reviewed explanation"}
    packet = prepare_analysis_binding(read_shared_literature_snapshot(root), work_id=work_id,
                                      summary_field="screening_summary", analysis=analysis,
                                      dependencies={"methods": [{"kind": "field", "work_id": work_id, "field": "title"}]})
    bind_literature_analysis(root, packet=packet, analysis=analysis)
    before = project_registry_items(root)
    result = bind_literature_analysis(root, packet=packet, analysis=analysis)
    assert result["status"] == "bound" and result["idempotent"] is True
    assert project_registry_items(root) == before


@pytest.mark.parametrize("cross_work", [False, True])
def test_analysis_preparation_reads_only_requested_work_and_its_dependencies(tmp_path, monkeypatch, cross_work):
    from draftpaper_cli import literature_read_policy
    from draftpaper_cli.literature_analysis_dependencies import prepare_literature_analysis

    root, work_id = _project(tmp_path)
    rows = project_registry_items(root)
    rows.extend([
        {"title": "Another method", "doi": "10.1000/other", "abstract": "Other abstract"},
        {"title": "Unrelated paper", "doi": "10.1000/unrelated", "abstract": "Unrelated abstract"},
    ])
    replace_literature_records(root, rows)
    identities = {row["doi"]: row["work_id"] for row in project_registry_items(root)}
    dependency_id = identities["10.1000/other"] if cross_work else work_id
    request = root / "analysis_request.json"
    request.write_text(json.dumps({"analysis": {"methods": "Reviewed method"}, "dependencies": {
        "methods": [{"kind": "field", "work_id": dependency_id, "field": "abstract"}],
    }}), encoding="utf-8")
    calls = []
    original = literature_read_policy.apply_shared_read_policy

    def tracked(project, item, sources, **kwargs):
        calls.append(item["work_id"])
        return original(project, item, sources, **kwargs)

    monkeypatch.setattr(literature_read_policy, "apply_shared_read_policy", tracked)
    prepared = prepare_literature_analysis(root, work_id=work_id, request_file=str(request))
    assert prepared["status"] == "prepared"
    assert set(calls) == {work_id, dependency_id}


def test_selected_evidence_read_keeps_collection_metadata_without_other_bodies(tmp_path):
    root, work_id = _project(tmp_path)
    rows = project_registry_items(root)
    rows.append({"title": "Unselected paper", "doi": "10.1000/unselected", "abstract": "Do not load this body"})
    replace_literature_records(root, rows)
    snapshot = read_shared_literature_snapshot(root, evidence_work_ids={work_id})
    assert len(snapshot["items"]) == 2
    unselected = next(item for item in snapshot["items"] if item["work_id"] != work_id)
    assert unselected["title"] == "Unselected paper"
    assert "abstract" not in unselected and "document_parses" not in unselected
    assert unselected["evidence_access"] == "not_requested"
    with pytest.raises(ValueError, match="[Uu]nknown|[Ss]election|[Ss]cope"):
        read_shared_literature_snapshot(root, evidence_work_ids={"doi:10.1000/missing"})
