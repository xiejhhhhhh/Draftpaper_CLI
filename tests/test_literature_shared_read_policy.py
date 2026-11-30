import json

import pytest

from draftpaper_cli.document_parse_binding import bind_document_parse
from draftpaper_cli.literature_repository import read_shared_literature_snapshot, replace_literature_records
from draftpaper_cli.literature_transactions import literature_transaction
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Scoped shared reading", field="science").path
    write_reference_outputs(root, [{"title": "Shared scientific evidence", "doi": "10.1000/reader", "reference_origin": "manual", "abstract": "Known abstract"}])
    return root


def test_active_scope_is_not_the_search_candidates(tmp_path):
    root = _project(tmp_path)
    assert read_shared_literature_snapshot(root)["items"]
    assert read_shared_literature_snapshot(root, scope="active")["items"] == []


def test_explicit_active_membership_does_not_imply_confirmation(tmp_path):
    from draftpaper_cli.literature_admission import activate_literature_corpus, build_literature_admission_packet

    root = _project(tmp_path)
    row = read_shared_literature_snapshot(root)["items"][0]
    prepared = build_literature_admission_packet(root)
    decisions = root / "decisions.json"
    decisions.write_text(json.dumps({"schema_version": "dpl.literature_admission_decisions.v1", "packet_hash": prepared["packet_hash"], "decisions": [{"citation_key": row["bibtex_key"], "decision": "accept", "gate_override": True, "reason": "Explicitly admitted with a documented project role"}]}), encoding="utf-8")
    activate_literature_corpus(root, packet_hash=prepared["packet_hash"], decision_file=str(decisions))
    active = read_shared_literature_snapshot(root, scope="active")
    assert [item["work_id"] for item in active["items"]] == [row["work_id"]]
    assert active.get("confirmation_status") != "confirmed"


@pytest.mark.parametrize("policy", [{"current_project_use": "retain_only"}, {"evidence_access": "metadata_only"}, {"candidate_state": "excluded"}])
def test_shared_reader_never_exposes_body_under_record_restrictions(tmp_path, policy):
    root = _project(tmp_path)
    row = read_shared_literature_snapshot(root)["items"][0]
    row.update({"abstract": "SECRET ABSTRACT", "pdf_text_excerpt": "SECRET EXCERPT", "screening_summary": {"methods": "SECRET METHOD"}, **policy})
    replace_literature_records(root, [row])
    read = read_shared_literature_snapshot(root)["items"][0]
    assert read["title"] == row["title"]
    assert "SECRET" not in json.dumps(read)
    assert read["evidence_access"] == "metadata_only"


def test_source_policy_revocation_applies_at_read_time(tmp_path):
    root = _project(tmp_path)
    row = read_shared_literature_snapshot(root)["items"][0]
    row.update({"current_project_use": "method_reference", "abstract": "SECRET ABSTRACT", "screening_summary": {"methods": "SECRET METHOD"}, "source_records": [{"source_type": "local_import", "source_id": "restricted", "file_id": "pdf-one"}]})
    replace_literature_records(root, [row])
    with literature_transaction(root):
        (root / "references/literature_source_registry.json").write_text(json.dumps({"schema_version": "dpl.literature_source_registry.v1", "source_count": 1, "sources": [{"source_id": "restricted", "retention_policy": "retain_only"}]}), encoding="utf-8")
    result = read_shared_literature_snapshot(root)
    assert result["items"][0]["evidence_access"] == "metadata_only"
    assert "SECRET" not in json.dumps(result["items"])


def test_shared_reader_rechecks_parse_evidence_instead_of_trusting_a_path(tmp_path):
    root = _project(tmp_path)
    work_id = read_shared_literature_snapshot(root)["items"][0]["work_id"]
    receipt = {"input_sha256": "sha256:pdf", "document_id": "sha256:pdf", "work_id": work_id, "parser": "pypdf", "parser_version": "1", "status": "parsed", "identity_status": "bound"}
    bound = bind_document_parse(root, receipt=receipt, normalized={"document_id": "sha256:pdf", "work_id": work_id}, passages=[{"text": "Trusted evidence", "page": 1}])
    before = read_shared_literature_snapshot(root)["items"][0]
    assert before["evidence_passages"][0]["text"] == "Trusted evidence"
    (root / bound["normalized_output"]).write_text("{}", encoding="utf-8")
    after = read_shared_literature_snapshot(root)["items"][0]
    assert not after.get("evidence_passages")
    assert not after.get("document_parses")
    assert after["parser_state"] == "integrity_failed"
    assert after.get("evidence_issues")


def test_read_only_shared_snapshot_does_not_fetch_parse_or_rewrite(tmp_path, monkeypatch):
    root = _project(tmp_path)
    guarded = [root / "project.json", root / "references/literature_work_registry.json", root / "references/literature_items.json", root / "references/literature_commit.json"]
    before = {path: path.read_bytes() for path in guarded}

    def forbidden(*args, **kwargs):
        pytest.fail("Read-only shared access cannot fetch or parse")

    monkeypatch.setattr("draftpaper_cli.paper_fetch_adapter.enrich_with_paper_fetch", forbidden)
    monkeypatch.setattr("draftpaper_cli.mineru_adapter.parse_literature_document", forbidden)
    read_shared_literature_snapshot(root)
    assert all(path.read_bytes() == content for path, content in before.items())


def test_shared_reader_uses_verified_passage_file_not_a_conflicting_embedded_copy(tmp_path):
    root = _project(tmp_path)
    work_id = read_shared_literature_snapshot(root)["items"][0]["work_id"]
    receipt = {"input_sha256": "sha256:bound-pdf", "document_id": "sha256:bound-pdf", "work_id": work_id, "parser": "pypdf", "parser_version": "1", "status": "parsed", "identity_status": "bound"}
    bind_document_parse(root, receipt=receipt, normalized={"document_id": "sha256:bound-pdf", "work_id": work_id}, passages=[{"text": "Verified file passage", "page": 1}])
    from draftpaper_cli.literature_repository import project_registry_items

    rows = project_registry_items(root)
    rows[0]["evidence_passages"] = [{"text": "Unbound embedded claim", "page": 1}]
    replace_literature_records(root, rows)
    read = read_shared_literature_snapshot(root)["items"][0]
    assert read["evidence_passages"] == [{"text": "Verified file passage", "page": 1}]


def test_invalid_parse_does_not_leave_its_excerpt_or_latest_receipt_trusted(tmp_path):
    root = _project(tmp_path)
    work_id = read_shared_literature_snapshot(root)["items"][0]["work_id"]
    receipt = {"input_sha256": "sha256:excerpt-pdf", "document_id": "sha256:excerpt-pdf", "work_id": work_id, "parser": "pypdf", "parser_version": "1", "status": "parsed", "identity_status": "bound"}
    bound = bind_document_parse(root, receipt=receipt, normalized={"document_id": "sha256:excerpt-pdf", "work_id": work_id}, passages=[{"text": "Original passage", "page": 1}])
    from draftpaper_cli.literature_repository import project_registry_items

    rows = project_registry_items(root)
    rows[0]["pdf_text_excerpt"] = "Unverified derived excerpt"
    replace_literature_records(root, rows)
    (root / bound["normalized_output"]).write_text("{}", encoding="utf-8")
    read = read_shared_literature_snapshot(root)["items"][0]
    assert not read.get("pdf_text_excerpt")
    assert not read.get("last_document_parse_receipt")
    assert read["parser_state"] == "integrity_failed"


def test_passage_read_budget_is_not_reported_as_corrupt_evidence(tmp_path, monkeypatch):
    root = _project(tmp_path)
    work_id = read_shared_literature_snapshot(root)["items"][0]["work_id"]
    receipt = {"input_sha256": "sha256:budget-pdf", "document_id": "sha256:budget-pdf", "work_id": work_id, "parser": "pypdf", "parser_version": "1", "status": "parsed", "identity_status": "bound"}
    bind_document_parse(root, receipt=receipt, normalized={"document_id": "sha256:budget-pdf", "work_id": work_id}, passages=[{"text": "Valid evidence that exceeds this deliberately small read budget", "page": 1}])
    guarded = root / "references/literature_work_registry.json"
    before = guarded.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr("draftpaper_cli.literature_read_policy.MAX_SHARED_PASSAGE_BYTES", 32)
        read = read_shared_literature_snapshot(root)["items"][0]
        assert read["parser_state"] == "read_budget_exceeded"
        assert read["evidence_issues"] == ["parse_evidence_read_budget_exceeded"]
        assert not read.get("evidence_passages")
        assert not read.get("last_document_parse_receipt")
    assert guarded.read_bytes() == before
    restored = read_shared_literature_snapshot(root)["items"][0]
    assert restored["evidence_passages"][0]["text"].startswith("Valid evidence")
