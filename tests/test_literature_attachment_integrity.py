import hashlib
import os

import pytest

from draftpaper_cli.document_parse_binding import bind_document_parse
from draftpaper_cli.literature_repository import (
    project_registry_items,
    read_shared_literature_snapshot,
    replace_literature_records,
)
from draftpaper_cli.literature_sources import register_literature_source, register_local_attachment
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def _fixture(tmp_path):
    root = create_project(root=tmp_path, idea="Registered attachment freshness", field="science").path
    write_reference_outputs(root, [{"title": "Registered scientific paper", "doi": "10.1000/attachment", "reference_origin": "manual"}])
    folder = tmp_path / "source"
    folder.mkdir()
    pdf = folder / "paper.pdf"
    pdf.write_bytes(b"%PDF-synthetic-version-A\n")
    source = register_literature_source(root, source_type="local_folder", path=folder)["source"]
    content = hashlib.sha256(pdf.read_bytes()).hexdigest()
    rows = project_registry_items(root)
    work_id = rows[0]["work_id"]
    rows[0].update({"local_source_id": source["source_id"], "local_file_id": content,
                    "local_document_id": content, "local_logical_path": "paper.pdf",
                    "source_records": [{"source_id": source["source_id"], "source_type": "local_import",
                                        "file_id": content, "logical_locator": "paper.pdf"}]})
    replace_literature_records(root, rows)
    bind_document_parse(root, receipt={"input_sha256": content, "work_id": work_id, "parser": "attachment-fixture",
                                     "parser_version": "1", "status": "parsed", "identity_status": "bound"},
                        normalized={"work_id": work_id}, passages=[{"page": 1, "text": "Old registered evidence"}])
    return root, pdf, work_id


def test_changed_attachment_bytes_with_preserved_stat_cannot_reuse_old_parse(tmp_path):
    root, pdf, _ = _fixture(tmp_path)
    before_stat = pdf.stat()
    pdf.write_bytes(b"%PDF-synthetic-version-B\n")
    os.utime(pdf, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))
    canonical = root / "references/literature_work_registry.json"
    original = canonical.read_bytes()
    item = read_shared_literature_snapshot(root)["items"][0]
    assert not item.get("evidence_passages") and not item.get("document_parses")
    assert item["attachment_state"] == "content_changed"
    assert "registered_attachment_content_changed" in item["evidence_issues"]
    assert canonical.read_bytes() == original


def test_timestamp_only_change_preserves_verified_parse(tmp_path):
    root, pdf, _ = _fixture(tmp_path)
    stat = pdf.stat()
    os.utime(pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    item = read_shared_literature_snapshot(root)["items"][0]
    assert item["attachment_state"] == "content_verified"
    assert item["evidence_passages"][0]["text"] == "Old registered evidence"


def test_missing_attachment_keeps_explicitly_historical_verified_parse(tmp_path):
    root, pdf, _ = _fixture(tmp_path)
    pdf.rename(pdf.with_suffix(".moved"))
    item = read_shared_literature_snapshot(root)["items"][0]
    assert item["attachment_state"] == "unavailable"
    assert item["evidence_passages"][0]["text"] == "Old registered evidence"
    assert "registered_attachment_unavailable" in item["evidence_issues"]


def test_attachment_read_budget_is_not_corruption_and_can_be_explicitly_raised(tmp_path):
    root, pdf, _ = _fixture(tmp_path)
    item = read_shared_literature_snapshot(root, attachment_read_budget=1)["items"][0]
    assert item["attachment_state"] == "read_budget_exceeded"
    assert "registered_attachment_read_budget_exceeded" in item["evidence_issues"]
    assert item["parser_state"] != "integrity_failed"
    assert not item.get("evidence_passages")
    restored = read_shared_literature_snapshot(root, attachment_read_budget=pdf.stat().st_size + 1)["items"][0]
    assert restored["attachment_state"] == "content_verified"
    assert restored["evidence_passages"]


def test_unsafe_registered_locator_is_not_read(tmp_path, monkeypatch):
    from pathlib import Path

    root, _, _ = _fixture(tmp_path)
    outside = tmp_path / "outside.pdf"
    outside.write_bytes(b"Never read this unrelated file")
    rows = project_registry_items(root)
    rows[0]["source_records"][0]["logical_locator"] = "../outside.pdf"
    # Use the existing authority writer; its refresh must also respect the guard.
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path.resolve() != outside.resolve(), "Attachment lookup escaped its registered source"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    replace_literature_records(root, rows)
    item = read_shared_literature_snapshot(root)["items"][0]
    assert item["attachment_state"] == "unsafe_locator"
    assert not item.get("evidence_passages")


def test_metadata_only_selection_does_not_open_registered_attachment(tmp_path, monkeypatch):
    from pathlib import Path

    root, pdf, _ = _fixture(tmp_path)
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path.resolve() != pdf.resolve(), "Metadata selection read a PDF"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    item = read_shared_literature_snapshot(root, evidence_work_ids=set())["items"][0]
    assert item["evidence_access"] == "not_requested"
    assert not item.get("evidence_passages")


@pytest.mark.parametrize("legacy", ["managed_copy", "registered_pdf_without_explicit_digest"])
def test_new_registered_content_does_not_present_old_parse_as_current(tmp_path, legacy):
    root, pdf, work_id = _fixture(tmp_path)
    before, = project_registry_items(root)
    expected = hashlib.sha256(pdf.read_bytes()).hexdigest()
    old_parse, = before["document_parses"]
    old_evidence = root / old_parse["passages_output"]
    old_bytes = old_evidence.read_bytes()
    managed = root / "references/local_attachments/stored.pdf"
    if legacy == "managed_copy":
        managed.parent.mkdir(parents=True, exist_ok=True)
        managed.write_bytes(pdf.read_bytes())
        before.update(local_attachment_path=managed.relative_to(root).as_posix(), pdf_path=str(managed))
    else:
        before.pop("local_document_id")
        before["last_document_parse_receipt"] = {"input_sha256": "d" * 64}
    replace_literature_records(root, [before])
    pdf.write_bytes(b"%PDF-synthetic-version-B\n")
    content = hashlib.sha256(pdf.read_bytes()).hexdigest()
    options = dict(work_id=work_id, path=pdf, expected_content_sha256=content)
    with pytest.raises(ValueError, match="explicit version binding"):
        register_local_attachment(root, **options)
    version = register_local_attachment(root, previous_content_sha256=expected, **options)
    assert version["status"] == "version_registered"
    assert not version["parsed"] and not version["scientific_confirmation_changed"]
    after, = project_registry_items(root)
    assert after["local_document_id"] == content
    assert before["source_records"][0] in after["source_records"]
    assert after["document_parses"] == [old_parse]
    assert old_evidence.read_bytes() == old_bytes
    if legacy == "managed_copy":
        assert hashlib.sha256(managed.read_bytes()).hexdigest() == expected
    item = read_shared_literature_snapshot(root)["items"][0]
    assert item["attachment_state"] == "content_verified"
    assert not item.get("evidence_passages") and not item.get("document_parses")
    assert "registered_attachment_parse_outdated" in item["evidence_issues"]
    commit_path = root / "references/literature_work_registry.json"
    saved = commit_path.read_bytes()
    assert register_local_attachment(root, previous_content_sha256=expected, **options)["status"] == "unchanged"
    assert commit_path.read_bytes() == saved


def test_attachment_states_have_natural_bilingual_explanations(tmp_path):
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    root, pdf, _ = _fixture(tmp_path)
    pdf.write_bytes(b"%PDF-synthetic-version-B\n")
    model = build_review_model_from_snapshot(read_shared_literature_snapshot(root))
    actions = model["items"][0]["pending_actions"]
    assert any("PDF" in row["zh-CN"] and "内容" in row["zh-CN"] and "changed" in row["en"] for row in actions)
    pdf.rename(pdf.with_suffix(".moved"))
    model = build_review_model_from_snapshot(read_shared_literature_snapshot(root))
    actions = model["items"][0]["pending_actions"]
    assert any("历史" in row["zh-CN"] and "historical" in row["en"] for row in actions)


def test_analysis_prepare_and_apply_honor_explicit_attachment_budget(tmp_path):
    import json

    from draftpaper_cli.document_parse_binding import parse_storage_key
    from draftpaper_cli.literature_analysis_dependencies import apply_literature_analysis, prepare_literature_analysis

    root, pdf, work_id = _fixture(tmp_path)
    receipt = project_registry_items(root)[0]["document_parses"][0]
    request = root / "analysis-request.json"
    request.write_text(json.dumps({"analysis": {"methods": "Evidence-based method"}, "dependencies": {
        "methods": [{"kind": "parse", "work_id": work_id, "parse_key": parse_storage_key(receipt)}],
    }}), encoding="utf-8")
    with pytest.raises(ValueError, match="parse"):
        prepare_literature_analysis(root, work_id=work_id, request_file=str(request), attachment_read_budget=1)
    prepared = prepare_literature_analysis(root, work_id=work_id, request_file=str(request), attachment_read_budget=pdf.stat().st_size)
    with pytest.raises(ValueError, match="Stale"):
        apply_literature_analysis(root, proposal_file=prepared["proposal_file"], binding_hash=prepared["binding_hash"], attachment_read_budget=1)
    applied = apply_literature_analysis(root, proposal_file=prepared["proposal_file"], binding_hash=prepared["binding_hash"], attachment_read_budget=pdf.stat().st_size)
    assert applied["status"] == "bound"


@pytest.mark.parametrize("budget", [True, 0, -1, "64", 2**31])
def test_invalid_attachment_budget_is_rejected(tmp_path, budget):
    with pytest.raises(ValueError, match="[Bb]udget"):
        read_shared_literature_snapshot(tmp_path, attachment_read_budget=budget)


def test_managed_old_copy_does_not_hide_changed_registered_original(tmp_path):
    from draftpaper_cli.literature_attachment_integrity import AttachmentVerifier

    root = tmp_path / "project"
    folder = tmp_path / "source"
    folder.mkdir()
    original = folder / "paper.pdf"
    original.write_bytes(b"new material")
    managed = root / "references/local_attachments/source/paper.pdf"
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"old material")
    expected = hashlib.sha256(b"old material").hexdigest()
    item = {"current_document_content": expected, "local_attachment_path": managed.relative_to(root).as_posix(),
            "source_records": [{"source_id": "source", "file_id": expected, "logical_locator": "paper.pdf"}]}
    sources = {"source": {"source_type": "local_folder", "path": str(folder)}}
    assert AttachmentVerifier().verify(root, item, sources) == "content_changed"


def test_verification_budget_is_shared_across_selected_attachments(tmp_path):
    from draftpaper_cli.literature_attachment_integrity import AttachmentVerifier

    for name in ("one", "two"):
        (tmp_path / f"{name}.pdf").write_bytes(b"verified material")
    content = hashlib.sha256(b"verified material").hexdigest()
    sources = {"source": {"source_type": "local_folder", "path": str(tmp_path)}}
    verifier = AttachmentVerifier(len(b"verified material"))
    states = [verifier.verify(tmp_path, {"current_document_content": content,
               "source_records": [{"source_id": "source", "file_id": content, "logical_locator": f"{name}.pdf"}]}, sources) for name in ("one", "two")]
    assert states == ["content_verified", "read_budget_exceeded"]


def test_structured_metadata_file_id_does_not_replace_pdf_identity(tmp_path):
    root, _, _ = _fixture(tmp_path)
    rows = project_registry_items(root)
    rows[0].pop("local_document_id")
    rows[0]["local_file_id"] = hashlib.sha256(b"metadata bibliography file").hexdigest()
    replace_literature_records(root, rows)
    item = read_shared_literature_snapshot(root)["items"][0]
    assert item["attachment_state"] == "content_verified"
    assert item["evidence_passages"][0]["text"] == "Old registered evidence"


def test_refresh_verifies_each_attachment_once_for_both_views(tmp_path, monkeypatch):
    from pathlib import Path

    from draftpaper_cli.references import refresh_reference_outputs

    root, pdf, _ = _fixture(tmp_path)
    original = Path.open
    reads = []

    def tracked(path, *args, **kwargs):
        if path.resolve() == pdf.resolve():
            reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracked)
    refresh_reference_outputs(root)
    assert len(reads) == 1, "One rebuild must share its verified material across Core views"


def test_rebuild_budget_controls_both_views_without_changing_science(tmp_path):
    import json

    from draftpaper_cli.literature_merge import rebuild_literature_index

    root, pdf, _ = _fixture(tmp_path)
    before = read_shared_literature_snapshot(root, evidence_work_ids=set())
    limited = rebuild_literature_index(root, attachment_read_budget=1)
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert limited["status"] == "rebuilt" and not model["items"][0]["evidence"]
    details = list((root / "references/literature_summaries").glob("[0-9]*.html"))
    assert details and all("attachment-fixture" not in path.read_text(encoding="utf-8") for path in details)
    rebuilt = rebuild_literature_index(root, attachment_read_budget=pdf.stat().st_size)
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert model["items"][0]["evidence"]
    assert any("attachment-fixture" in path.read_text(encoding="utf-8") for path in details)
    after = read_shared_literature_snapshot(root, evidence_work_ids=set())
    assert rebuilt["snapshot_hash"] == before["snapshot_hash"] == after["snapshot_hash"]
    assert before["registry_hash"] == after["registry_hash"] and before["membership"] == after["membership"]


def test_budget_limited_rebuild_retains_saved_analysis_only_in_reading_views(tmp_path):
    import json

    from draftpaper_cli.literature_analysis_dependencies import prepare_analysis_binding
    from draftpaper_cli.literature_merge import rebuild_literature_index
    from draftpaper_cli.literature_repository import read_literature_review_snapshot

    root, pdf, work_id = _fixture(tmp_path)
    rows = project_registry_items(root)
    saved = "The analysis distinguished sampling units from repeated measurements."
    historical = "Prior notes identify a separate calibration cohort."
    rows[0].update(screening_summary={"methods": saved}, legacy_review_notes={
        "source_sha256": "sha256:" + "f" * 64, "fields": {"limitations": historical},
    })
    replace_literature_records(root, rows)
    before = read_shared_literature_snapshot(root, evidence_work_ids={work_id})
    assert before["items"][0]["screening_summary"]["methods"] == saved
    limited = rebuild_literature_index(root, attachment_read_budget=pdf.stat().st_size - 1)
    model = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    row = model["items"][0]
    assert limited["status"] == "rebuilt"
    assert row["content"]["methods"]["en"] == saved
    assert row["historical_notes"]["fields"]["limitations"]["en"] == historical
    assert row["states"]["analysis"] == "verification_deferred"
    assert row["states"]["parse"] == "read_budget_exceeded"
    assert not row["evidence"] and not row["pdf_links"]
    assert model["counts"]["analysis_verification_deferred"] == 1
    review_html = (root / "references/review/index.html").read_text(encoding="utf-8")
    assert saved in review_html and "Saved analysis; verification deferred" in review_html
    details = list((root / "references/literature_summaries").glob("[0-9]*.html"))
    assert any(saved in path.read_text(encoding="utf-8") for path in details)
    strict = read_shared_literature_snapshot(root, attachment_read_budget=1)
    assert not strict["items"][0].get("screening_summary") and not strict["items"][0].get("evidence_passages")
    assert saved not in (root / "references/literature_review_notes.md").read_text(encoding="utf-8")
    assert strict["registry_hash"] == before["registry_hash"] and strict["membership"] == before["membership"]
    reading = read_literature_review_snapshot(root, attachment_read_budget=1)
    assert reading["items"][0]["screening_summary"]["methods"] == saved
    with pytest.raises(ValueError, match="Core snapshot"):
        prepare_analysis_binding(reading, work_id=work_id, summary_field="screening_summary",
                                 analysis={"methods": "Do not promote this"}, dependencies={"methods": []})


def test_rebuild_cli_exposes_the_same_explicit_budget_contract():
    from draftpaper_cli.cli import build_parser
    from draftpaper_cli.command_registry import COMMAND_SPECS

    args = build_parser().parse_args(["rebuild-literature-index", "--project", "project", "--attachment-read-budget", "128"])
    assert args.attachment_read_budget == 128
    assert ("attachment_read_budget", "attachment_read_budget") in COMMAND_SPECS["rebuild-literature-index"].argument_bindings


def test_public_summary_renderer_rechecks_changed_attachment(tmp_path):
    from draftpaper_cli.references import write_literature_html_summaries

    root, pdf, _ = _fixture(tmp_path)
    pdf.write_bytes(b"%PDF-synthetic-version-B\n")
    outputs = write_literature_html_summaries(root / "references", project_registry_items(root))
    details = [root / name for name in outputs if name.endswith(".html") and not name.endswith("index.html")]
    assert details
    assert all("attachment-fixture" not in path.read_text(encoding="utf-8") for path in details)


@pytest.mark.parametrize("budget", [0, -1, True, 1024 * 1024 * 1024 + 1])
def test_rebuild_rejects_invalid_budget_without_changing_records(tmp_path, budget):
    from draftpaper_cli.literature_merge import rebuild_literature_index

    root, _, _ = _fixture(tmp_path)
    before = read_shared_literature_snapshot(root, evidence_work_ids=set())
    with pytest.raises(ValueError, match="Attachment read budget"):
        rebuild_literature_index(root, attachment_read_budget=budget)
    after = read_shared_literature_snapshot(root, evidence_work_ids=set())
    assert before["registry_hash"] == after["registry_hash"]
    assert before["snapshot_hash"] == after["snapshot_hash"]
    assert before["membership"] == after["membership"]


@pytest.mark.parametrize("missing_passport", [False, True])
def test_project_status_does_not_open_literature_body_files(tmp_path, monkeypatch, missing_passport):
    from pathlib import Path

    from draftpaper_cli.orchestrator import status_project

    root, pdf, _ = _fixture(tmp_path)
    attachments = root / "references/local_attachments"
    attachments.mkdir(exist_ok=True)
    (attachments / "stored.pdf").write_bytes(pdf.read_bytes())
    evidence = (root / "references/document_parses").resolve()
    if missing_passport:
        (root / "project_passport.yaml").unlink()
    original = Path.open

    def tracked(path, *args, **kwargs):
        resolved = path.resolve()
        if resolved.suffix.lower() == ".pdf" or resolved.is_relative_to(evidence):
            pytest.fail("A status query must not hash or scan literature body files")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracked)
    assert status_project(root)["status"] == "reported"
