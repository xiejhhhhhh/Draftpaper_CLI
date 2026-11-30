import json
from copy import deepcopy

import pytest

from draftpaper_cli import literature_review_model
from draftpaper_cli.literature_merge import rebuild_literature_index
from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records
from draftpaper_cli.literature_review_html import render_literature_review
from draftpaper_cli.literature_transactions import verify_literature_commit
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


METHODS = "Compared held-out observations under the same data split."
LIMITS = "The result does not establish transfer to a new cohort."
WORK_ID = "doi:10.1000/held-out"


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Evidence-based literature reading", field="science").path
    write_reference_outputs(root, [{
        "title": "Study of held-out observations",
        "doi": "10.1000/held-out",
        "abstract": "We analyze samples with distinct training and test partitions.",
        "reference_origin": "manual",
        "screening_summary": {"methods": METHODS, "limitations": LIMITS},
    }])
    return root


def _review_files(root):
    return {relative: (root / relative).read_bytes() for relative in (
        "references/review/index.html", "references/review/model.json",
        "references/literature_summaries/index.html", "references/literature_items.json",
        "references/literature_work_registry.json", "references/literature_output_manifest.json",
    )}


def _remove_method(model):
    model["items"][0]["content"].pop("methods")
    model["generation"] = literature_review_model.model_fingerprint(model)
    return model


def test_rehashed_review_cannot_silently_lose_a_saved_method(tmp_path):
    root = _project(tmp_path)
    before = _review_files(root)
    candidate = _remove_method(json.loads(before["references/review/model.json"]))
    with pytest.raises(ValueError, match=r"doi:10.1000/held-out.*methods"):
        render_literature_review(root / "references", candidate)
    assert _review_files(root) == before


def test_failed_content_publication_keeps_both_views_and_the_committed_library(tmp_path, monkeypatch):
    root = _project(tmp_path)
    before = _review_files(root)
    commit = verify_literature_commit(root)
    build = literature_review_model.build_review_model_from_snapshot
    monkeypatch.setattr(literature_review_model, "build_review_model_from_snapshot", lambda *args, **kwargs: _remove_method(build(*args, **kwargs)))
    with pytest.raises(ValueError, match=r"doi:10.1000/held-out.*methods"):
        rebuild_literature_index(root)
    assert _review_files(root) == before
    assert verify_literature_commit(root) == commit


def test_candidate_cannot_use_its_own_restricted_flag_to_justify_content_loss(tmp_path):
    root = _project(tmp_path)
    before = _review_files(root)
    candidate = json.loads(before["references/review/model.json"])
    row = candidate["items"][0]
    row["states"]["analysis"] = "blocked"
    row["content"] = {}
    row["abstract"] = {"en": "", "zh-CN": ""}
    candidate["generation"] = literature_review_model.model_fingerprint(candidate)
    with pytest.raises(ValueError, match="doi:10.1000/held-out"):
        render_literature_review(root / "references", candidate)
    assert _review_files(root) == before


def test_forged_exclusion_cannot_move_analysis_out_of_the_reading_table(tmp_path, monkeypatch):
    root = _project(tmp_path)
    before = _review_files(root)
    build = literature_review_model.build_review_model_from_snapshot

    def hide_in_exclusions(*args, **kwargs):
        model = build(*args, **kwargs)
        model["items"][0]["admission_suggestion"] = "exclude"
        model["generation"] = literature_review_model.model_fingerprint(model)
        return model

    candidate = json.loads(before["references/review/model.json"])
    candidate["items"][0]["admission_suggestion"] = "exclude"
    candidate["generation"] = literature_review_model.model_fingerprint(candidate)
    with pytest.raises(ValueError, match="admission_suggestion"):
        render_literature_review(root / "references", candidate)
    monkeypatch.setattr(literature_review_model, "build_review_model_from_snapshot", hide_in_exclusions)
    with pytest.raises(ValueError, match=r"doi:10.1000/held-out.*admission_suggestion"):
        rebuild_literature_index(root)
    assert _review_files(root) == before


def test_verified_author_replacement_and_actual_permission_change_publish(tmp_path):
    root = _project(tmp_path)
    records = project_registry_items(root)
    revised = "Compared held-out observations with a corrected, blocked split."
    records[0]["screening_summary"]["methods"] = revised
    replace_literature_records(root, records)
    independent = root / "references/review/index.html"
    assert revised in independent.read_text(encoding="utf-8")
    assert LIMITS in independent.read_text(encoding="utf-8")
    records = project_registry_items(root)
    records[0]["current_project_use"] = "retain_only"
    replace_literature_records(root, records)
    for path in (independent, *(root / "references/literature_summaries").glob("*.html")):
        assert revised not in path.read_text(encoding="utf-8")
        assert LIMITS not in path.read_text(encoding="utf-8")
    assert verify_literature_commit(root)["status"] == "complete"


def test_replaced_summary_retires_only_the_retained_stale_bound_field(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import bind_literature_analysis, prepare_analysis_binding
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot

    root = create_project(root=tmp_path, idea="Report provenance", field="science").path
    write_reference_outputs(root, [{
        "title": "Study of held-out observations", "doi": "10.1000/held-out", "reference_origin": "manual",
        "abstract": "Results were evaluated on 12 held-out observations.",
    }])
    analysis = {"scientific_results": {"en": "The report describes 12 held-out observations.",
                                       "zh-CN": "报告描述了十二个留出观测。"}}
    snapshot = read_shared_literature_snapshot(root)
    packet = prepare_analysis_binding(snapshot, work_id=WORK_ID, summary_field="deep_summary", analysis=analysis,
                                      dependencies={"scientific_results": [{"kind": "field", "work_id": WORK_ID, "field": "abstract"}]})
    bind_literature_analysis(root, packet=packet, analysis=analysis)
    records = project_registry_items(root)
    records[0]["abstract"] = "The corrected abstract reports a separate validation cohort."
    records[0]["screening_summary"] = {"methods": METHODS}
    report = replace_literature_records(root, records)["review_publication"]
    assert report["status"] == "passed"
    assert {(row["slot"], row["reason"]) for row in report["changes"] if row["slot"].startswith("content.scientific_results.")} == {
        ("content.scientific_results.en", "analysis_dependency_changed"),
        ("content.scientific_results.zh-CN", "analysis_dependency_changed"),
    }
    assert project_registry_items(root)[0]["deep_summary"]["scientific_results"] == analysis["scientific_results"]
    row = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))["items"][0]
    assert not any(row["content"]["scientific_results"].values())
    assert row["content"]["methods"]["en"] == METHODS
    assert row["states"]["confirmation"] != "confirmed"


def test_stale_background_summary_cannot_justify_losing_a_current_author_note(tmp_path):
    root = _project(tmp_path)
    before = _review_files(root)
    records = project_registry_items(root)
    records[0]["abstract"] = "A revised abstract does not supersede the author notes."
    del records[0]["screening_summary"]["limitations"]
    with pytest.raises(ValueError, match=r"content.limitations.en \(missing_saved_content\)"):
        replace_literature_records(root, records)
    assert _review_files(root) == before


def test_switch_to_stale_background_cannot_remove_the_authors_main_analysis(tmp_path):
    root = _project(tmp_path)
    before = _review_files(root)
    records = project_registry_items(root)
    records[0]["abstract"] = "A revised abstract does not replace an independent author analysis."
    del records[0]["screening_summary"]
    with pytest.raises(ValueError, match=r"content.methods.en \(missing_saved_content\)"):
        replace_literature_records(root, records)
    assert _review_files(root) == before


def test_first_metadata_browse_is_allowed_but_cannot_claim_nonexistent_analysis(tmp_path):
    model = literature_review_model.build_review_model_from_snapshot({
        "schema_version": "dpl.shared_literature_snapshot.v1", "status": "available",
        "project_id": "new-project", "scope": "candidates",
        "items": [{"work_id": "doi:10.1000/metadata", "title": "A title, not a reading"}],
    })
    assert render_literature_review(tmp_path / "preview", model)
    candidate = deepcopy(model)
    candidate["items"][0]["states"]["analysis"] = "available"
    candidate["generation"] = literature_review_model.model_fingerprint(candidate)
    with pytest.raises(ValueError, match=r"doi:10.1000/metadata.*analysis"):
        render_literature_review(tmp_path / "invalid", candidate)
    assert not (tmp_path / "invalid/review/index.html").exists()


def _write_reading_plan(root, work_id, material):
    path = root / "qa/reading_plan.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"works": [{"work_id": work_id, "required_material": material}]}), encoding="utf-8")
    return path.relative_to(root).as_posix()


def _submit_reading(root, dependency, *, fields=None):
    from draftpaper_cli.literature_analysis_dependencies import apply_literature_analysis, prepare_literature_analysis

    analysis = {
        "research_question": {"en": "How were independent errors evaluated?", "zh-CN": "独立样本的误差如何评估？"},
        "data_used": {"en": "Separate partitions are described, but no sample count is given.", "zh-CN": "材料说明样本分区独立，但未提供数量。"},
        "methods": {"en": METHODS, "zh-CN": "在相同数据划分下比较留出观测。"},
        "scientific_results": {"en": "The available material does not give numerical estimates.", "zh-CN": "现有材料未给出数值估计。"},
        "limitations": {"en": LIMITS, "zh-CN": "结果不足以证明可迁移到新队列。"},
        "relevance_to_study": {"en": "A split-design reference, not evidence for an effect size.", "zh-CN": "可参考划分设计，不能作为效应量证据。"},
    }
    analysis.update(fields or {})
    request = root / "references/qa_analysis.json"
    request.write_text(json.dumps({"analysis": analysis, "dependencies": {field: [dependency] for field in analysis}}), encoding="utf-8")
    proposal = prepare_literature_analysis(root, work_id=WORK_ID, request_file=str(request))
    apply_literature_analysis(root, proposal_file=proposal["proposal_file"], binding_hash=proposal["binding_hash"])


def test_search_extracts_are_not_a_completed_reading_plan(tmp_path):
    root = create_project(root=tmp_path, idea="Reading coverage", field="science").path
    write_reference_outputs(root, [{
        "title": "A planned reading", "doi": "10.1000/browse",
        "reference_origin": "manual", "abstract": "We evaluated a method for estimating errors from independent observations.",
    }])
    before = _review_files(root)
    plan = _write_reading_plan(root, "doi:10.1000/browse", "abstract")
    with pytest.raises(ValueError, match=r"doi:10.1000/browse"):
        rebuild_literature_index(root, reading_plan=plan)
    assert _review_files(root) == before
    assert b"data-reading-status=\"browse_preview\"" in before["references/review/index.html"]


def test_explicit_bilingual_abstract_analysis_does_not_count_as_fulltext(tmp_path):
    root = _project(tmp_path)
    _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"})
    before_science = project_registry_items(root)
    plan = _write_reading_plan(root, WORK_ID, "abstract")
    report = rebuild_literature_index(root, reading_plan=plan)["review_publication"]["reading"]
    assert report["status"] == "reading_plan_complete"
    assert report["checked_count"] == 1
    assert b"data-reading-status=\"reading_plan_complete\"" in (root / "references/review/index.html").read_bytes()
    before = _review_files(root)
    _write_reading_plan(root, WORK_ID, "fulltext")
    with pytest.raises(ValueError, match="fulltext_material_missing"):
        rebuild_literature_index(root, reading_plan=plan)
    assert _review_files(root) == before
    assert project_registry_items(root) == before_science


def test_planned_fulltext_revalidates_current_parse_and_passage_bytes(tmp_path):
    from draftpaper_cli.document_parse_binding import bind_document_parse, parse_storage_key
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot

    root = _project(tmp_path)
    content = "sha256:" + "a" * 64
    bind_document_parse(root, receipt={"work_id": WORK_ID, "input_sha256": content, "parser": "pypdf",
                                       "parser_version": "test", "status": "parsed", "identity_status": "bound"},
                        normalized={"work_id": WORK_ID, "quality": {"status": "passed"}},
                        passages=[{"page": 2, "text": "Separate partitions isolate the held-out observations."}])
    parse = read_shared_literature_snapshot(root)["items"][0]["document_parses"][0]
    _submit_reading(root, {"kind": "passage", "work_id": WORK_ID, "parse_key": parse_storage_key(parse), "passage_index": 0})
    plan = _write_reading_plan(root, WORK_ID, "fulltext")
    report = rebuild_literature_index(root, reading_plan=plan)["review_publication"]["reading"]
    assert report["works"] == [{"work_id": WORK_ID, "required_material": "fulltext", "checked_material": "fulltext"}]
    (root / parse["passages_output"]).write_text('{"page": 2, "text": "Different bytes"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="fulltext_material_missing"):
        rebuild_literature_index(root, reading_plan=plan)
    after = rebuild_literature_index(root)["review_publication"]["reading"]
    assert after["status"] == "reading_coverage_blocked"
    assert after["plan_sha256"] == report["plan_sha256"]
    assert after["issues"][0]["reason"] == "fulltext_material_missing"


def test_ordinary_rebuild_rechecks_recorded_reading_without_the_original_input_file(tmp_path):
    root = _project(tmp_path)
    _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"})
    path = _write_reading_plan(root, WORK_ID, "abstract")
    first = rebuild_literature_index(root, reading_plan=path)["review_publication"]["reading"]
    batch = "references/review/reading_batch.json"
    original_batch = (root / batch).read_bytes()
    (root / path).unlink()
    repeated = rebuild_literature_index(root)["review_publication"]["reading"]
    repeated_again = rebuild_literature_index(root)["review_publication"]["reading"]
    assert repeated["status"] == "reading_plan_complete"
    assert repeated["plan_version"] == first["plan_version"] == 1
    assert repeated["plan_sha256"] == first["plan_sha256"]
    assert repeated_again == repeated and (root / batch).read_bytes() == original_batch
    assert any(row["path"] == batch for row in verify_literature_commit(root)["artifacts"])
    manifest = json.loads((root / "references/literature_output_manifest.json").read_bytes())
    assert any(row["path"] == batch for row in manifest["artifacts"])
    for page in ("references/review/index.html", "references/literature_summaries/index.html"):
        assert b'data-reading-status="reading_plan_complete"' in (root / page).read_bytes()


@pytest.mark.parametrize(("damage", "message"), [
    ("missing", "reading batch is missing"),
    ("changed", "reading batch changed after commit"),
])
def test_reading_batch_damage_never_downgrades_the_workbench_to_browse(tmp_path, damage, message):
    root = _project(tmp_path)
    path = _write_reading_plan(root, WORK_ID, "abstract")
    rebuild_literature_index(root, reading_plan=path, record_reading_plan=True)
    before = _review_files(root)
    batch = root / "references/review/reading_batch.json"
    if damage == "missing":
        batch.unlink()
    else:
        batch.write_bytes(batch.read_bytes() + b"\n")
    with pytest.raises(ValueError, match=message):
        rebuild_literature_index(root)
    assert _review_files(root) == before


def test_recording_incomplete_reading_does_not_block_incremental_analysis(tmp_path):
    root = _project(tmp_path)
    path = _write_reading_plan(root, WORK_ID, "abstract")
    registered = rebuild_literature_index(root, reading_plan=path,
                                         record_reading_plan=True)["review_publication"]["reading"]
    assert registered["status"] == "reading_coverage_blocked" and registered["checked_count"] == 0
    repeated = rebuild_literature_index(root)["review_publication"]["reading"]
    assert repeated["status"] == "reading_coverage_blocked"
    assert repeated["plan_sha256"] == registered["plan_sha256"]
    assert b'data-reading-status="reading_coverage_blocked"' in (root / "references/review/index.html").read_bytes()

    _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"})
    rebuilt = rebuild_literature_index(root)["review_publication"]["reading"]
    assert rebuilt["status"] == "reading_plan_complete" and rebuilt["checked_count"] == 1
    assert rebuilt["plan_sha256"] == registered["plan_sha256"]


def test_a_smaller_reading_set_cannot_hide_incomplete_works_without_an_explained_revision(tmp_path):
    root = _project(tmp_path)
    _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"})
    deferred = "doi:10.1000/deferred-reading"
    write_reference_outputs(root, [{
        "title": "A separate study still waiting for analysis", "doi": "10.1000/deferred-reading",
        "abstract": "A different study with no submitted analysis.", "reference_origin": "manual",
    }])
    path = _write_reading_plan(root, WORK_ID, "abstract")
    works = [{"work_id": WORK_ID, "required_material": "abstract"},
             {"work_id": deferred, "required_material": "fulltext"}]
    (root / path).write_text(json.dumps({"works": works}), encoding="utf-8")
    first = rebuild_literature_index(root, reading_plan=path, record_reading_plan=True)["review_publication"]["reading"]
    assert first["checked_count"] == 1 and first["planned_count"] == 2

    (root / path).write_text(json.dumps({"works": works[:1]}), encoding="utf-8")
    with pytest.raises(ValueError, match="reason"):
        rebuild_literature_index(root, reading_plan=path)
    assert rebuild_literature_index(root)["review_publication"]["reading"]["plan_sha256"] == first["plan_sha256"]

    (root / path).write_text(json.dumps({"works": works[:1], "reason": "Moved the second work to a separate full-text review."}),
                            encoding="utf-8")
    second = rebuild_literature_index(root, reading_plan=path)["review_publication"]["reading"]
    assert second["status"] == "reading_plan_complete" and second["plan_version"] == 2
    assert second["previous_plan_sha256"] == first["plan_sha256"]
    assert second["plan_changes"]["removed"] == [deferred]
    saved = json.loads((root / "references/review/reading_batch.json").read_bytes())
    assert saved["versions"][0]["plan_sha256"] == first["plan_sha256"]
    assert {row["work_id"] for row in saved["versions"][0]["works"]} == {WORK_ID, deferred}


def test_saved_plan_is_rechecked_on_authoritative_source_revocation(tmp_path):
    root = _project(tmp_path)
    _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"})
    path = _write_reading_plan(root, WORK_ID, "abstract")
    first = rebuild_literature_index(root, reading_plan=path)["review_publication"]["reading"]
    rows = project_registry_items(root)
    rows[0]["current_project_use"] = "retain_only"
    replace_literature_records(root, rows)
    after = rebuild_literature_index(root)["review_publication"]["reading"]
    assert after["status"] == "reading_coverage_blocked" and after["checked_count"] == 0
    assert after["plan_sha256"] == first["plan_sha256"]
    for page in ("references/review/index.html", "references/literature_summaries/index.html"):
        contents = (root / page).read_bytes()
        assert b'data-reading-status="reading_coverage_blocked"' in contents
        assert METHODS.encode() not in contents and b'reading_plan_complete' not in contents


def test_default_search_with_code_leads_keeps_both_saved_reading_views(tmp_path):
    from draftpaper_cli.literature_search import search_literature_for_project

    root = _project(tmp_path)
    _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"})
    path = _write_reading_plan(root, WORK_ID, "abstract")
    first = rebuild_literature_index(root, reading_plan=path)["review_publication"]["reading"]
    seed = root / "qa/search.json"
    seed.write_text(json.dumps([{
        "title": "Independent observations in an offline search",
        "doi": "10.1000/code-leads",
        "abstract": "Code for this example is linked at https://github.com/example/observations.",
        "reference_origin": "manual",
    }]), encoding="utf-8")
    result = search_literature_for_project(root, from_json=seed, include_online=False,
                                           fetch_policy_mode="resolve_only")
    assert result["code_source_enrichment"]["status"] == "written"
    assert result["review_publication"]["reading"]["plan_sha256"] == first["plan_sha256"]
    assert result["review_publication"]["reading"]["status"] == "reading_plan_complete"
    for page in ("references/review/index.html", "references/literature_summaries/index.html"):
        assert b'data-reading-status="reading_plan_complete"' in (root / page).read_bytes()
    assert verify_literature_commit(root)["status"] == "complete"


def _custom_reference_library(tmp_path, *, complete=False):
    root = create_project(root=tmp_path, idea="Author evidence for independent observations", field="science").path
    write_reference_outputs(root, [{
        "title": "Study of held-out observations", "authors": ["A. Example"], "year": 2025,
        "doi": "10.1000/held-out", "publication": "Example Journal", "citation_count": 13,
        "abstract": "We analyze samples with distinct training and test partitions.",
        "evidence_notes": "Original author note on the split.", "reference_origin": "manual",
    }])
    if complete:
        _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"})
    plan = _write_reading_plan(root, WORK_ID, "abstract")
    reading = rebuild_literature_index(root, reading_plan=plan,
                                       record_reading_plan=not complete)["review_publication"]["reading"]
    return root, reading


def _custom_input(root, payload):
    path = root / "qa/custom_reference.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_custom_evidence_note_preserves_reading_score_permissions_and_prior_notes(tmp_path):
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot
    from draftpaper_cli.manuscript_revision import add_custom_reference

    root, reading = _custom_reference_library(tmp_path, complete=True)
    original, = project_registry_items(root)
    bib = root / "references/library.bib"
    before_entry = bib.read_text(encoding="utf-8").split("@", 1)[1]
    result = add_custom_reference(root, _custom_input(root, {
        "citation_key": original["bibtex_key"], "title": original["title"],
        "authors": original["authors"], "year": original["year"], "evidence_only": True,
        "evidence_notes": "Supplemental note for the methods section.", "search_contexts": ["methods"],
    }))
    assert result["status"] == "evidence_registered"
    assert result["review_publication"]["reading"] == reading
    assert bib.read_text(encoding="utf-8").split("@", 1)[1] == before_entry
    current, = project_registry_items(root)
    for field in ("work_id", "abstract", "screening_summary", "analysis_bindings", "source_records", "score_status",
                  "citation_count", "citation_weight", "current_project_use"):
        assert current.get(field) == original.get(field)
    for note in ("Original author note", "Supplemental note"):
        assert note in current["evidence_notes"]
    assert set(original["search_contexts"]) < set(current["search_contexts"])
    assert "methods" in current["search_contexts"]
    for page in ("references/review/index.html", "references/literature_summaries/index.html"):
        assert b'data-reading-status="reading_plan_complete"' in (root / page).read_bytes()
    assert read_shared_literature_snapshot(root)["items"][0]["work_id"] == WORK_ID
    assert read_shared_literature_snapshot(root, scope="confirmed")["items"] == []


def test_custom_reference_joins_authoritative_library_without_changing_saved_scope(tmp_path):
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot
    from draftpaper_cli.manuscript_revision import add_custom_reference

    root, reading = _custom_reference_library(tmp_path)
    result = add_custom_reference(root, _custom_input(root, {
        "citation_key": "IndependentProceedings", "title": "Another set of observations",
        "authors": ["B. Example"], "year": 2025, "entry_type": "inproceedings",
        "booktitle": "Example Conference", "publisher": "Example Society", "pages": "33--41",
        "doi": "10.1000/additional", "evidence_notes": "Consider as limited comparison background.",
    }))
    assert result["status"] == "added"
    assert result["review_publication"]["reading"] == reading
    shared = read_shared_literature_snapshot(root)
    assert {row["work_id"] for row in shared["items"]} == {WORK_ID, "doi:10.1000/additional"}
    bib = (root / "references/library.bib").read_text(encoding="utf-8")
    for field in ("@inproceedings{IndependentProceedings", "booktitle = {Example Conference}",
                  "publisher = {Example Society}", "pages = {33--41}"):
        assert field in bib
    for page in ("references/review/index.html", "references/literature_summaries/index.html"):
        html = (root / page).read_bytes()
        assert b'data-reading-status="reading_coverage_blocked"' in html
        assert b"Another set of observations" in html
    assert verify_literature_commit(root)["status"] == "complete"


def test_custom_evidence_cannot_bind_a_conflicting_work_to_an_existing_key(tmp_path):
    from draftpaper_cli.manuscript_revision import ManuscriptRevisionError, add_custom_reference

    root, _ = _custom_reference_library(tmp_path)
    original, = project_registry_items(root)
    before = _review_files(root)
    with pytest.raises(ManuscriptRevisionError, match="conflict"):
        add_custom_reference(root, _custom_input(root, {
            "citation_key": original["bibtex_key"], "title": original["title"],
            "authors": original["authors"], "year": original["year"], "doi": "10.1000/other-work",
            "evidence_only": True, "evidence_notes": "This note came from a different work.",
        }))
    assert _review_files(root) == before


def test_custom_addition_does_not_resign_a_damaged_reading_batch(tmp_path):
    from draftpaper_cli.manuscript_revision import add_custom_reference

    root, _ = _custom_reference_library(tmp_path)
    batch = root / "references/review/reading_batch.json"
    batch.write_bytes(batch.read_bytes() + b"\n")
    before = _review_files(root)
    with pytest.raises(ValueError, match="integrity changed"):
        add_custom_reference(root, _custom_input(root, {
            "citation_key": "Independent2026", "title": "Another set of observations",
            "authors": ["B. Example"], "year": 2026, "evidence_notes": "Additional evidence.",
        }))
    assert _review_files(root) == before


def test_custom_addition_rolls_back_both_pages_and_audit_marker_on_failed_commit(tmp_path, monkeypatch):
    from draftpaper_cli import literature_transactions
    from draftpaper_cli.manuscript_revision import add_custom_reference

    root, _ = _custom_reference_library(tmp_path)
    marker = root / "citation_audit/stale_marker.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('{"reason": "Previous audit state"}\n', encoding="utf-8")
    before = _review_files(root)
    original_state = (root / "project.json").read_bytes(), marker.read_bytes()
    commit = verify_literature_commit(root)

    def fail_publish(*args, **kwargs):
        raise OSError("simulated failure before commit")

    monkeypatch.setattr(literature_transactions, "_publish", fail_publish)
    with pytest.raises(OSError, match="simulated failure"):
        add_custom_reference(root, _custom_input(root, {
            "citation_key": "Independent2026", "title": "Another set of observations",
            "authors": ["B. Example"], "year": 2026, "evidence_notes": "Additional evidence.",
        }))
    assert _review_files(root) == before
    assert ((root / "project.json").read_bytes(), marker.read_bytes()) == original_state
    assert verify_literature_commit(root) == commit


def test_reading_plan_cli_reports_failed_work_without_using_outside_files(tmp_path, capsys):
    from draftpaper_cli.cli import _main_without_passport_refresh

    root = _project(tmp_path)
    plan = _write_reading_plan(root, WORK_ID, "abstract")
    argv = ["rebuild-literature-index", "--project", str(root), "--reading-plan"]
    assert _main_without_passport_refresh([*argv, plan]) != 0
    failure = json.loads(capsys.readouterr().err)
    assert failure["review_publication"]["status"] == "reading_coverage_blocked"
    assert any(row["work_id"] == WORK_ID and row["slot"] == "content.methods"
               for row in failure["review_publication"]["issues"])
    assert _main_without_passport_refresh([*argv, plan, "--record-reading-plan"]) == 0
    reading = json.loads(capsys.readouterr().out)["review_publication"]["reading"]
    assert reading["status"] == "reading_coverage_blocked" and reading["plan_version"] == 1
    assert _main_without_passport_refresh([*argv, str(tmp_path / "private.json")]) != 0
    assert "project-relative" in capsys.readouterr().err


@pytest.mark.parametrize(("en", "zh"), [
    ("English interpretation pending; see the original.", "中文解读待补充；请查看原文。"),
    ("Methods pending; see the original.", "方法待补充；请查看原文。"),
])
def test_bilingual_placeholders_are_not_a_completed_reading(tmp_path, en, zh):
    root = _project(tmp_path)
    _submit_reading(root, {"kind": "field", "work_id": WORK_ID, "field": "abstract"}, fields={
        "methods": {"en": en, "zh-CN": zh},
    })
    plan = _write_reading_plan(root, WORK_ID, "abstract")
    with pytest.raises(ValueError, match=r"content.methods.*reading_language_missing"):
        rebuild_literature_index(root, reading_plan=plan)


@pytest.mark.parametrize("interrupt_rollback", [False, True])
def test_failed_rebuild_does_not_restore_an_already_withdrawn_source(tmp_path, monkeypatch, interrupt_rollback):
    from draftpaper_cli import literature_transactions
    from draftpaper_cli.literature_html import LOCALES, _detail_html
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot
    from draftpaper_cli.literature_transactions import literature_transaction

    root = _project(tmp_path)
    withdrawn_work = "doi:10.1000/withdrawn"
    withdrawn_note = "These now restricted methods used private measurements."
    write_reference_outputs(root, [{
        "title": "Study with source-controlled access", "doi": "10.1000/withdrawn", "reference_origin": "manual",
        "screening_summary": {"methods": withdrawn_note},
        "source_records": [{"source_id": "licensed-study", "source_type": "local_import"}],
    }])
    before = _review_files(root)
    assert withdrawn_note.encode() in before["references/review/index.html"]
    assert METHODS.encode() in before["references/review/index.html"]
    legacy = root / "references/literature_summaries/01_legacy_detail.html"
    item = next(row for row in project_registry_items(root) if row["work_id"] == withdrawn_work)
    with literature_transaction(root):
        legacy.write_text(_detail_html(item, legacy.name, LOCALES, {}, "", ""), encoding="utf-8")
    assert 'name="draftpaper-snapshot-hash"' not in legacy.read_text(encoding="utf-8")
    assert withdrawn_note in legacy.read_text(encoding="utf-8")
    with literature_transaction(root):
        (root / "references/literature_source_registry.json").write_text(json.dumps({
            "schema_version": "dpl.literature_source_registry.v1",
            "sources": [{"source_id": "licensed-study", "retention_policy": "retain_only"}],
        }), encoding="utf-8")
    snapshot = read_shared_literature_snapshot(root)
    restricted = next(row for row in snapshot["items"] if row["work_id"] == withdrawn_work)
    assert restricted["evidence_access"] == "metadata_only"

    build = literature_review_model.build_review_model_from_snapshot

    def incomplete(*args, **kwargs):
        model = build(*args, **kwargs)
        row = next(row for row in model["items"] if row["work_id"] == "doi:10.1000/held-out")
        row["content"].pop("methods")
        model["generation"] = literature_review_model.model_fingerprint(model)
        return model

    monkeypatch.setattr(literature_review_model, "build_review_model_from_snapshot", incomplete)
    if interrupt_rollback:
        with monkeypatch.context() as fault:
            def interrupt(*args, **kwargs):
                raise OSError("interrupted during redaction")

            fault.setattr("draftpaper_cli.literature_review_html.review_redaction_overrides", interrupt)
            with pytest.raises(OSError, match="interrupted during redaction"):
                rebuild_literature_index(root)
            assert literature_transactions._journal(root)["status"] == "applying"
        with literature_transaction(root):
            pass
    else:
        with pytest.raises(ValueError, match=r"doi:10.1000/held-out.*methods"):
            rebuild_literature_index(root)
    assert (root / "references/literature_items.json").read_bytes() == before["references/literature_items.json"]
    page = (root / "references/review/index.html").read_text(encoding="utf-8")
    assert METHODS in page
    assert withdrawn_note not in page
    for path in (root / "references/literature_summaries").glob("*.html"):
        assert withdrawn_note not in path.read_text(encoding="utf-8")
    assert withdrawn_note not in (root / "references/review/model.json").read_text(encoding="utf-8")
    assert verify_literature_commit(root)["status"] == "complete"


def test_removed_work_retires_its_owned_detail_without_touching_an_author_page(tmp_path):
    root = _project(tmp_path)
    removed_work = "doi:10.1000/old-detail"
    removed_note = "A former detail page contains this saved interpretation."
    write_reference_outputs(root, [{
        "title": "A paper later removed", "doi": "10.1000/old-detail", "reference_origin": "manual",
        "screening_summary": {"methods": removed_note},
    }])
    summary_dir = root / "references/literature_summaries"
    old_details = [path for path in summary_dir.glob("*.html") if removed_note in path.read_text(encoding="utf-8")]
    assert len(old_details) == 1
    author = summary_dir / "author-notes.html"
    author.write_text("<p>My own notes.</p>", encoding="utf-8")
    replace_literature_records(root, [item for item in project_registry_items(root) if item["work_id"] != removed_work])
    assert author.read_text(encoding="utf-8") == "<p>My own notes.</p>"
    assert not old_details[0].exists() or removed_note not in old_details[0].read_text(encoding="utf-8")
    assert all(removed_note not in path.read_text(encoding="utf-8") for path in summary_dir.glob("*.html"))
    assert verify_literature_commit(root)["status"] == "complete"
