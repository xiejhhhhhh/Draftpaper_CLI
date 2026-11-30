from __future__ import annotations

import json

import pytest

from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot
from draftpaper_cli.literature_transactions import literature_transaction
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


@pytest.mark.parametrize("restriction", ["not_requested", "revoked"])
def test_abstract_derived_notes_do_not_escape_body_permissions(tmp_path, restriction):
    root = create_project(root=tmp_path, idea="Body note permission fixture", field="science").path
    secret = "CONFIDENTIAL synthetic abstract sentence."
    write_reference_outputs(root, [{"title": "Restricted note fixture", "abstract": secret,
                                    "reference_origin": "manual"}])
    original = (root / "references/literature_work_registry.json").read_bytes()
    assert secret in json.dumps(project_registry_items(root))
    if restriction == "revoked":
        from draftpaper_cli.literature_repository import replace_literature_records

        rows = project_registry_items(root)
        rows[0]["access_policy"] = "revoked"
        replace_literature_records(root, rows)
        original = (root / "references/literature_work_registry.json").read_bytes()
    result = read_shared_literature_snapshot(root, evidence_work_ids=set() if restriction == "not_requested" else None)
    assert secret not in json.dumps(result["items"])
    assert (root / "references/literature_work_registry.json").read_bytes() == original
    if restriction == "revoked":
        from draftpaper_cli.references import refresh_reference_outputs

        refresh_reference_outputs(root)
        for relative in ("references/review/index.html", "references/literature_summaries/index.html",
                         "references/literature_review_notes.html", "references/literature_review_notes.md"):
            assert secret not in (root / relative).read_text(encoding="utf-8")


def test_failed_parse_does_not_leave_body_derived_notes_in_projection(tmp_path):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    item = {"work_id": "doi:10.1000/invalid-notes", "evidence_notes": "Unverified source prose",
            "document_parses": [{"status": "failed"}]}
    apply_shared_read_policy(tmp_path, item, {})
    assert not item.get("evidence_notes")
    assert item["basic_analysis_state"] == "stale"


def test_primary_doi_footer_after_abstract_conflicts_with_matching_title(tmp_path, monkeypatch):
    from draftpaper_cli.document_identity import resolve_work_identity

    monkeypatch.setattr("draftpaper_cli.references._load_existing_literature_items", lambda _: [
        {"title": "Selected synthetic paper", "doi": "10.1000/selected"},
    ])
    result = resolve_work_identity(tmp_path, "Selected synthetic paper\nAbstract\n"
                                   "Synthetic findings.\nDOI: 10.9999/different\n",
                                   input_document_id="sha256:synthetic")
    assert result["status"] == "identity_conflict"


@pytest.mark.parametrize("body", ["Prior work 10.9999/different motivates this method.",
                                  "References\nDOI: 10.9999/different"])
def test_narrative_and_reference_dois_after_abstract_do_not_become_primary(tmp_path, monkeypatch, body):
    from draftpaper_cli.document_identity import resolve_work_identity

    monkeypatch.setattr("draftpaper_cli.references._load_existing_literature_items", lambda _: [
        {"title": "Selected synthetic paper", "doi": "10.1000/selected"},
    ])
    result = resolve_work_identity(tmp_path, "Selected synthetic paper\nAbstract\n" + body,
                                   input_document_id="sha256:synthetic")
    assert result["status"] == "bound" and result["work_id"] == "doi:10.1000/selected"


@pytest.mark.parametrize("identifier", [{}, {"arxiv_id": "2401.00001"}])
def test_non_doi_work_stays_in_confirmed_scope_after_official_confirmation(tmp_path, identifier):
    from draftpaper_cli.literature_confirmation import build_literature_confirmation_packet, confirm_literature_corpus
    from tests.test_literature_membership import _activate

    root = create_project(root=tmp_path, idea="Non DOI confirmation fixture", field="science").path
    write_reference_outputs(root, [{"bibtex_key": "Synthetic2024", "title": "A non DOI scientific paper",
                                    "authors": ["A. Author"], "year": "2024", "reference_origin": "manual", **identifier}])
    with literature_transaction(root):
        (root / "references/reference_usage_plan.json").write_text(json.dumps({"entries": [{
            "citation_key": "Synthetic2024", "citation_role": "method_or_tool_background",
            "target_section": "methods", "citation_intent": "Defines synthetic method context",
        }]}), encoding="utf-8")
    work_id = _activate(root)
    prepared = build_literature_confirmation_packet(root)
    confirm_literature_corpus(root, packet_hash=prepared["packet_hash"])
    result = read_shared_literature_snapshot(root, scope="confirmed")
    assert result["status"] == "available"
    assert [row["work_id"] for row in result["items"]] == [work_id]


def test_standalone_bibliography_rebuild_publishes_a_readable_commit(tmp_path, monkeypatch):
    from draftpaper_cli import bibliography
    from tests.test_literature_shared_transactions import _project

    root = _project(tmp_path)
    before = read_shared_literature_snapshot(root)
    monkeypatch.setattr(bibliography, "utc_now", lambda: "2099-01-01T00:00:00+00:00")
    bibliography.build_reference_registry(root)
    after = read_shared_literature_snapshot(root)
    assert after["status"] == "available" and after["commit_id"] != before["commit_id"]
    assert [row["work_id"] for row in after["items"]] == [row["work_id"] for row in before["items"]]


def test_repeated_large_managed_replacements_are_not_a_foreign_writer(tmp_path, monkeypatch):
    from draftpaper_cli import write_set_guard as guard_module
    from draftpaper_cli.command_registry import COMMAND_SPECS
    from draftpaper_cli.state_kernel import atomic_write_bytes

    monkeypatch.setattr(guard_module, "ROLLBACK_FILE_LIMIT", 64)
    path = tmp_path / "references/large.json"
    path.parent.mkdir()
    path.write_bytes(b"original" * 64)
    guard = guard_module.WriteSetGuard(tmp_path, COMMAND_SPECS["rebuild-literature-index"])
    with guard.observe_managed_writes():
        atomic_write_bytes(path, b"first" * 256)
        atomic_write_bytes(path, b"second" * 256)
    report = guard.assess()
    assert report["attributed_write_set"] == ["references/large.json"]
    result = guard.rollback_violations(report)
    assert result["status"] == "rollback_incomplete"  # No oversized preimage backup.
    assert path.read_bytes() == b"second" * 256
    import os

    stamp = path.stat()
    path.write_bytes(b"author" * 256)  # Same size and timestamp as the last owned result.
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    with guard.observe_managed_writes(), pytest.raises(guard_module.BoundaryViolation):
        atomic_write_bytes(path, b"must not overwrite author content")
    assert path.read_bytes() == b"author" * 256


def test_repeated_small_appends_retain_verified_write_ownership(tmp_path, monkeypatch):
    from draftpaper_cli import write_set_guard as guard_module
    from draftpaper_cli.command_registry import COMMAND_SPECS
    from draftpaper_cli.state_kernel import append_jsonl_locked

    monkeypatch.setattr(guard_module, "ROLLBACK_FILE_LIMIT", 128)
    path = tmp_path / "unexpected.jsonl"
    path.write_bytes(b"{}\n")
    guard = guard_module.WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        for index in range(3):
            append_jsonl_locked(path, {"index": index})
    report = guard.assess()
    assert report["attributed_write_set"] == ["unexpected.jsonl"]
    assert guard.rollback_violations(report)["status"] == "rolled_back"
    assert path.read_bytes() == b"{}\n"


def test_corpus_confirmation_reuses_agent_decisions_not_human_rescreening(tmp_path):
    from draftpaper_cli.literature_confirmation import build_literature_confirmation_packet
    from tests.test_literature_membership import _activate, _project

    root = _project(tmp_path)
    _activate(root)
    receipt = root / "references/literature_admission_receipt.json"
    before = receipt.read_bytes()
    build_literature_confirmation_packet(root)
    packet = json.loads((root / "references/literature_confirmation_packet.json").read_bytes())
    assert packet["review_decisions"]["retain_or_exclude_candidates"] == "agent_decision_human_correction_only"
    assert packet["screening_decision_reuse"]["status"] == "valid"
    assert packet["screening_decision_reuse"]["reused_candidate_count"] == 2
    text = (root / "references/literature_confirmation_packet.zh-CN.md").read_text(encoding="utf-8")
    assert "人工仅纠正" in text and "1. 保留、排除或暂缓候选文献。" not in text
    assert not (root / "references/literature_confirmation_receipt.json").exists()
    assert receipt.read_bytes() == before
