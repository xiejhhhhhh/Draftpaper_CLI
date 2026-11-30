import hashlib
import json
from pathlib import Path

import pytest

from draftpaper_cli.document_parse_binding import bind_document_parse
from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot, replace_literature_records
from draftpaper_cli.literature_sources import _read_registry, _registered_pdf_paths, _write_registry
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def _register(*args, **kwargs):
    from draftpaper_cli import literature_sources

    function = getattr(literature_sources, "register_zotero_attachment", None)
    assert callable(function), "Exact Zotero attachment registration is not implemented"
    return function(*args, **kwargs)


def _fixture(tmp_path):
    root = create_project(root=tmp_path, idea="External Zotero attachment mapping", field="science").path
    write_reference_outputs(root, [{
        "title": "Registered scientific paper", "doi": "10.1000/zotero-attachment",
        "reference_origin": "manual", "zotero_key": "ABCD1234",
        "source_records": [{"source_type": "zotero", "zotero_key": "ABCD1234"}],
        "deep_summary": {"methods": "Author-maintained methods note"},
    }])
    folder = tmp_path / "Zotero" / "storage" / "EFGH5678"
    folder.mkdir(parents=True)
    pdf = folder / "paper.pdf"
    pdf.write_bytes(b"%PDF-synthetic-registered-attachment\n")
    item = project_registry_items(root)[0]
    return root, pdf, item


def test_exact_registration_preserves_work_scores_and_author_content_without_parsing(tmp_path, monkeypatch):
    from draftpaper_cli import mineru_adapter

    root, pdf, before = _fixture(tmp_path)
    rows = project_registry_items(root)
    rows[0].update(citation_weight=0.82, relevance_score=0.74, journal_score=0.65, citation_count=37,
                   scoring_policy_version="author-reviewed-fixture")
    replace_literature_records(root, rows)
    before = project_registry_items(root)[0]
    assert before["citation_weight"] == 0.82 and before["relevance_score"] == 0.74 and before["journal_score"] == 0.65
    monkeypatch.setattr(mineru_adapter, "parse_literature_document", lambda *a, **k: pytest.fail("Registration parsed a PDF"))
    result = _register(root, work_id=before["work_id"], zotero_key="ABCD1234", path=pdf)
    assert result["status"] == "registered"
    assert str(pdf.parent) not in json.dumps(result)
    after = project_registry_items(root)[0]
    for field in ("work_id", "deep_summary", "citation_weight", "relevance_score", "journal_score", "citation_count",
                  "scoring_policy_version", "current_project_use"):
        assert after.get(field) == before.get(field)
    assert after["local_document_id"] == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert not after.get("document_parses")
    assert result["identity_status"] == "attachment_mapped_not_document_verified"
    assert len(after["source_records"]) == len(before["source_records"]) + 1
    assert _registered_pdf_paths(root) == [pdf]


def test_wrong_parent_key_is_rejected_before_external_pdf_read(tmp_path, monkeypatch):
    root, pdf, item = _fixture(tmp_path)
    original = Path.open

    def guard(path, *args, **kwargs):
        assert path != pdf, "Wrong work/key pair read an unrelated PDF"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guard)
    with pytest.raises(ValueError, match="Zotero"):
        _register(root, work_id=item["work_id"], zotero_key="WRONG123", path=pdf)
    assert not _read_registry(root)["sources"]


def test_same_content_relocation_reuses_existing_parse_and_source_identity(tmp_path):
    root, pdf, item = _fixture(tmp_path)
    first = _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    content = hashlib.sha256(pdf.read_bytes()).hexdigest()
    bind_document_parse(root, receipt={"input_sha256": content, "work_id": item["work_id"], "parser": "fixture",
                                     "parser_version": "1", "identity_status": "bound", "status": "parsed"},
                        normalized={"work_id": item["work_id"]}, passages=[{"page": 1, "text": "Registered evidence"}])
    before = project_registry_items(root)[0]
    evidence = {path: path.read_bytes() for path in (root / "references/document_parses").rglob("*") if path.is_file()}
    relocated = tmp_path / "relocated" / "renamed.pdf"
    relocated.parent.mkdir()
    pdf.rename(relocated)
    result = _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=relocated, source_id=first["source_id"])
    assert result["status"] == "relocated"
    assert result["source_id"] == first["source_id"]
    assert len(_read_registry(root)["sources"]) == 1
    after = project_registry_items(root)[0]
    assert after["document_parses"] == before["document_parses"]
    assert all(path.read_bytes() == data for path, data in evidence.items())
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert shared["attachment_state"] == "content_verified"
    assert shared["evidence_passages"][0]["text"] == "Registered evidence"
    assert _registered_pdf_paths(root) == [relocated]


@pytest.mark.parametrize("case", ["different_content", "too_large", "non_pdf"])
def test_invalid_relocation_leaves_existing_mapping_unchanged(tmp_path, case):
    root, pdf, item = _fixture(tmp_path)
    first = _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    before = (root / "references/literature_source_registry.json").read_bytes()
    canonical = (root / "references/literature_work_registry.json").read_bytes()
    replacement = tmp_path / ("new.txt" if case == "non_pdf" else "new.pdf")
    replacement.write_bytes(b"different" if case == "different_content" else pdf.read_bytes())
    kwargs = {"attachment_read_budget": 1} if case == "too_large" else {}
    with pytest.raises(ValueError):
        _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=replacement, source_id=first["source_id"], **kwargs)
    assert (root / "references/literature_source_registry.json").read_bytes() == before
    assert (root / "references/literature_work_registry.json").read_bytes() == canonical


def test_changed_external_zotero_bytes_cannot_supply_old_evidence(tmp_path):
    root, pdf, item = _fixture(tmp_path)
    _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    content = hashlib.sha256(pdf.read_bytes()).hexdigest()
    bind_document_parse(root, receipt={"input_sha256": content, "work_id": item["work_id"], "parser": "fixture",
                                     "parser_version": "1", "identity_status": "bound", "status": "parsed"},
                        normalized={"work_id": item["work_id"]}, passages=[{"page": 1, "text": "Old evidence"}])
    pdf.write_bytes(b"%PDF-new-version\n")
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert shared["attachment_state"] == "content_changed"
    assert not shared.get("evidence_passages")


def test_missing_registered_attachment_does_not_scan_zotero_storage(tmp_path, monkeypatch):
    root, pdf, item = _fixture(tmp_path)
    _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    pdf.unlink()
    monkeypatch.setattr(Path, "glob", lambda *a, **k: pytest.fail("Exact mapping searched a directory"))
    monkeypatch.setattr(Path, "rglob", lambda *a, **k: pytest.fail("Exact mapping searched Zotero storage"))
    assert _registered_pdf_paths(root) == []
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert shared["attachment_state"] == "unavailable"


def test_relocation_keeps_source_restrictions_and_does_not_read_body(tmp_path):
    root, pdf, item = _fixture(tmp_path)
    first = _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    registry = _read_registry(root)
    registry["sources"][0]["access_policy"] = "revoked"
    _write_registry(root, registry)
    moved = pdf.with_name("moved.pdf")
    pdf.rename(moved)
    _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=moved, source_id=first["source_id"])
    assert _read_registry(root)["sources"][0]["access_policy"] == "revoked"
    assert _registered_pdf_paths(root) == []
    shared = read_shared_literature_snapshot(root)["items"][0]
    assert shared["evidence_access"] == "metadata_only"
    assert not shared.get("evidence_passages")


def test_concurrent_author_change_is_not_overwritten_after_external_hash(tmp_path, monkeypatch):
    from draftpaper_cli import literature_zotero_attachments as mapping

    root, pdf, item = _fixture(tmp_path)
    original = mapping._hash_pdf

    def during_hash(path, budget):
        content = original(path, budget)
        rows = project_registry_items(root)
        rows[0]["deep_summary"] = {"methods": "Later author correction"}
        replace_literature_records(root, rows)
        return content

    monkeypatch.setattr(mapping, "_hash_pdf", during_hash)
    with pytest.raises(ValueError, match="changed during verification"):
        _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    assert project_registry_items(root)[0]["deep_summary"]["methods"] == "Later author correction"
    assert not _read_registry(root)["sources"]


def test_repeated_registration_has_one_work_source_and_parse(tmp_path):
    root, pdf, item = _fixture(tmp_path)
    first = _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    again = _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    assert again["status"] == "unchanged"
    assert again["source_id"] == first["source_id"]
    assert len(_read_registry(root)["sources"]) == 1
    rows = project_registry_items(root)
    assert len(rows) == 1 and len(rows[0]["source_records"]) == 2
    assert not rows[0].get("document_parses")


def test_symlink_file_is_rejected_before_pdf_read(tmp_path, monkeypatch):
    root, pdf, item = _fixture(tmp_path)
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == pdf or original(path))
    with pytest.raises(ValueError, match="Unsafe"):
        _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)


def test_failed_mapping_commit_restores_source_and_canonical_files(tmp_path, monkeypatch):
    from draftpaper_cli import literature_repository

    root, pdf, item = _fixture(tmp_path)
    paths = [root / "references" / name for name in (
        "literature_source_registry.json", "literature_work_registry.json", "literature_items.json",
    )]
    original = {path: path.read_bytes() for path in paths}

    def fail_commit(*args, **kwargs):
        raise RuntimeError("Injected mapping commit failure")

    monkeypatch.setattr(literature_repository, "replace_literature_records", fail_commit)
    with pytest.raises(RuntimeError, match="Injected"):
        _register(root, work_id=item["work_id"], zotero_key="ABCD1234", path=pdf)
    assert all(path.read_bytes() == data for path, data in original.items())
    assert pdf.is_file()
