import hashlib
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from draftpaper_cli.literature_analysis_dependencies import (
    assess_analysis_binding,
    bind_literature_analysis,
    prepare_analysis_binding,
)
from draftpaper_cli.literature_repository import (
    project_registry_items,
    read_shared_literature_snapshot,
    replace_literature_records,
)
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Shared incremental boundaries", field="science").path
    write_reference_outputs(root, [{"title": "Stable paper", "doi": "10.1000/stable", "abstract": "Stable abstract", "reference_origin": "manual",
                                    "screening_summary": {"limitations": "Keep my note"}}])
    work_id = project_registry_items(root)[0]["work_id"]
    analysis = {"methods": "Title-based overview, not a full-text interpretation"}
    packet = prepare_analysis_binding(read_shared_literature_snapshot(root), work_id=work_id,
                                     summary_field="screening_summary", analysis=analysis,
                                     dependencies={"methods": [{"kind": "field", "work_id": work_id, "field": "title"}]})
    return root, work_id, analysis, packet


def test_unrelated_work_update_does_not_reject_field_proposal(tmp_path):
    root, work_id, analysis, packet = _project(tmp_path)
    rows = project_registry_items(root)
    rows.append({"title": "New unrelated paper", "doi": "10.1000/new", "abstract": "New topic"})
    replace_literature_records(root, rows)
    result = bind_literature_analysis(root, packet=packet, analysis=analysis)
    assert result["status"] == "bound" and result["scientific_confirmation"] == "unchanged"
    item = next(row for row in project_registry_items(root) if row["work_id"] == work_id)
    assert item["screening_summary"]["methods"] == analysis["methods"]
    assert item["screening_summary"]["limitations"] == "Keep my note"


def test_revoked_target_refuses_prepared_analysis_even_if_title_is_unchanged(tmp_path):
    root, _, analysis, packet = _project(tmp_path)
    rows = project_registry_items(root)
    rows[0]["current_project_use"] = "retain_only"
    replace_literature_records(root, rows)
    before = project_registry_items(root)
    with pytest.raises(ValueError, match="[Rr]estrict|[Ss]tale|[Ii]nvalid"):
        bind_literature_analysis(root, packet=packet, analysis=analysis)
    assert project_registry_items(root) == before


def test_not_requested_target_cannot_be_assessed_as_current_analysis(tmp_path):
    root, _, analysis, packet = _project(tmp_path)
    metadata = read_shared_literature_snapshot(root, evidence_work_ids=set())
    assert assess_analysis_binding(metadata, packet, analysis=analysis)["status"] != "current"


def test_same_base_analysis_gap_has_one_authoritative_acceptance(tmp_path, monkeypatch):
    import draftpaper_cli.literature_repository as repository

    root, work_id, analysis, packet = _project(tmp_path)
    second = prepare_analysis_binding(
        read_shared_literature_snapshot(root), work_id=work_id,
        summary_field="screening_summary", analysis=analysis,
        dependencies={"methods": [{"kind": "field", "work_id": work_id, "field": "title"}]},
    )
    assert second == packet
    committed = []
    original_replace = repository.replace_literature_records

    def counted_replace(project, items):
        committed.append(project)
        return original_replace(project, items)

    monkeypatch.setattr(repository, "replace_literature_records", counted_replace)
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(bind_literature_analysis, root, packet=value, analysis=analysis)
                 for value in (packet, second)]
        results = [future.result(timeout=60) for future in calls]
    assert len(committed) == 1
    assert sum(bool(result.get("idempotent")) for result in results) == 1
    assert all(result["scientific_confirmation"] == "unchanged" for result in results)
    item = project_registry_items(root)[0]
    assert item["analysis_bindings"]["screening_summary"] == [packet]
    assert item["screening_summary"]["limitations"] == "Keep my note"

    teaching = root / "guidance/learning/literature/teaching-goals.json"
    teaching.parent.mkdir(parents=True)
    teaching.write_text(json.dumps({"work_id": work_id, "goals": ["beginner", "advanced"]}), encoding="utf-8")
    assert project_registry_items(root)[0] == item
    rows = project_registry_items(root)
    rows[0]["screening_summary"]["methods"] = "Later author correction"
    original_replace(root, rows)
    before = (root / "references/literature_work_registry.json").read_bytes()
    with pytest.raises(ValueError, match="changed"):
        bind_literature_analysis(root, packet=packet, analysis=analysis)
    assert (root / "references/literature_work_registry.json").read_bytes() == before
    assert project_registry_items(root)[0]["screening_summary"]["methods"] == "Later author correction"


def test_learn_consumer_receipt_does_not_trigger_core_feedback_loop(tmp_path):
    root, _, _, _ = _project(tmp_path)
    before = read_shared_literature_snapshot(root)
    canonical = root / "references/literature_work_registry.json"
    original = canonical.read_bytes()
    receipt = root / "guidance_reviews/literature-consumption.json"
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps({"input_commit": before["commit_id"], "status": "consumed"}), encoding="utf-8")
    after = read_shared_literature_snapshot(root)
    assert (after["commit_id"], after["registry_hash"], after["snapshot_hash"]) == (before["commit_id"], before["registry_hash"], before["snapshot_hash"])
    assert canonical.read_bytes() == original
    assert after["membership"] == before["membership"]


def test_shared_project_relocation_preserves_work_and_evidence_identity(tmp_path):
    from draftpaper_cli.document_parse_binding import bind_document_parse

    root, work_id, _, _ = _project(tmp_path)
    bind_document_parse(root, receipt={"input_sha256": "sha256:" + "c" * 64, "work_id": work_id,
                                     "parser": "relocation-fixture", "parser_version": "1",
                                     "status": "parsed", "identity_status": "bound"},
                        normalized={"work_id": work_id},
                        passages=[{"page": 1, "text": "Synthetic relocation evidence"}])
    before = read_shared_literature_snapshot(root)
    relocated = root.with_name(root.name + "-relocated")
    root.rename(relocated)
    after = read_shared_literature_snapshot(relocated)
    assert after["project_id"] == before["project_id"]
    assert after["registry_hash"] == before["registry_hash"]
    assert after["items"][0]["work_id"] == work_id
    assert after["items"][0]["screening_summary"] == before["items"][0]["screening_summary"]
    assert after["items"][0]["evidence_passages"] == before["items"][0]["evidence_passages"]
    assert after["items"][0]["document_parses"] == before["items"][0]["document_parses"]


def test_shared_base_analysis_reuse_does_not_regenerate_equivalent_output(tmp_path, monkeypatch):
    from draftpaper_cli import mineru_adapter, paper_fetch_adapter, references
    from draftpaper_cli.document_parse_binding import bind_document_parse, parse_storage_key
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    root, work_id, _, _ = _project(tmp_path)
    bind_document_parse(
        root,
        receipt={"input_sha256": "sha256:" + "d" * 64, "work_id": work_id,
                 "parser": "reuse-fixture", "parser_version": "1", "status": "parsed",
                 "identity_status": "bound"},
        normalized={"work_id": work_id},
        passages=[{"page": 1, "text": "Synthetic evidence describing the verified method"}],
    )
    snapshot = read_shared_literature_snapshot(root)
    analysis = {"methods": "The existing evidence supports this method description"}
    packet = prepare_analysis_binding(
        snapshot, work_id=work_id, summary_field="screening_summary", analysis=analysis,
        dependencies={"methods": [{"kind": "passage", "work_id": work_id,
                                  "parse_key": parse_storage_key(snapshot["items"][0]["document_parses"][0]),
                                  "passage_index": 0}]},
    )
    bind_literature_analysis(root, packet=packet, analysis=analysis)
    before = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
              for path in root.rglob("*") if path.is_file()}
    calls = {"fetch": 0, "parse": 0, "basic_analysis": 0}

    def forbid(name):
        def unexpected(*args, **kwargs):
            calls[name] += 1
            raise AssertionError(f"Shared reading must not execute {name}")
        return unexpected

    monkeypatch.setattr(paper_fetch_adapter, "enrich_with_paper_fetch", forbid("fetch"))
    monkeypatch.setattr(mineru_adapter, "parse_literature_document", forbid("parse"))
    monkeypatch.setattr(references, "analyze_reference_item", forbid("basic_analysis"))
    for _ in range(2):
        shared = read_shared_literature_snapshot(root, evidence_work_ids={work_id})
        item = shared["items"][0]
        assert item["analysis_field_states"]["screening_summary"]["methods"]["status"] == "current"
        assert item["basic_analysis_state"] == "current"
        assert item["screening_summary"]["methods"] == analysis["methods"]
        model = build_review_model_from_snapshot(shared)
        assert model["items"][0]["states"]["analysis"] == "available"
        assert model["items"][0]["states"]["deep_reading"] == "not_established"
    after = {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in root.rglob("*") if path.is_file()}
    assert calls == {"fetch": 0, "parse": 0, "basic_analysis": 0}
    assert after == before
