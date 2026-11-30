import hashlib
import json
from pathlib import Path

import pytest

from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot
from draftpaper_cli.literature_sources import _read_registry, _registered_pdf_paths, collect_registered_sources
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def register(root, pdf, work, **kwargs):
    from draftpaper_cli import literature_sources

    action = getattr(literature_sources, "register_local_attachment", None)
    assert callable(action), "Core needs exact local PDF mapping without a fake Zotero parent"
    expected = kwargs.pop("expected_content_sha256") if "expected_content_sha256" in kwargs else hashlib.sha256(pdf.read_bytes()).hexdigest()
    return action(root, work_id=work, path=pdf,
                  expected_content_sha256=expected,
                  **kwargs)


def fixture(tmp_path):
    root = create_project(root=tmp_path, idea="Selected legacy material migration", field="science").path
    write_reference_outputs(root, [{"title": "An explicitly selected scientific work", "doi": "10.1000/exact-local",
                                    "reference_origin": "manual", "deep_summary": {"methods": "Author-owned note"}}])
    folder = tmp_path / "legacy"
    folder.mkdir()
    pdf = folder / "selected.pdf"
    pdf.write_bytes(b"%PDF-synthetic-exact-local\n")
    (folder / "unselected.pdf").write_bytes(b"not selected and never imported")
    return root, pdf, project_registry_items(root)[0]


def test_exact_local_attachment_is_selected_idempotent_and_preserves_author_fields(tmp_path, monkeypatch):
    root, pdf, before = fixture(tmp_path)
    glob, rglob = Path.glob, Path.rglob

    def guarded(action):
        def call(path, *args, **kwargs):
            assert not path.is_relative_to(pdf.parent), "Exact mapping enumerated the legacy library"
            return action(path, *args, **kwargs)
        return call

    monkeypatch.setattr(Path, "glob", guarded(glob))
    monkeypatch.setattr(Path, "rglob", guarded(rglob))
    first = register(root, pdf, before["work_id"])
    again = register(root, pdf, before["work_id"])
    assert first["status"] == "registered" and again["status"] == "unchanged"
    assert first["source_id"] == again["source_id"]
    assert first["parsed"] is False and first["scientific_confirmation_changed"] is False
    assert first["identity_status"] == "attachment_mapped_not_document_verified"
    assert str(pdf.parent) not in json.dumps(first)
    after = project_registry_items(root)[0]
    for key in ("work_id", "deep_summary", "citation_weight", "relevance_score", "journal_score", "current_project_use"):
        assert after.get(key) == before.get(key)
    assert len(project_registry_items(root)) == len(_read_registry(root)["sources"]) == 1
    assert _read_registry(root)["sources"][0]["source_type"] == "local_attachment"
    assert _registered_pdf_paths(root) == [pdf]
    items, report = collect_registered_sources(root)
    assert items == [] and report["source_reports"][0]["status"] == "mapped"
    assert not after.get("document_parses")
    assert read_shared_literature_snapshot(root)["items"][0]["attachment_state"] == "content_verified"


def test_unknown_work_is_rejected_before_reading_external_pdf(tmp_path, monkeypatch):
    root, pdf, _ = fixture(tmp_path)
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path != pdf, "Unknown work caused an external body read"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    with pytest.raises(ValueError, match="work"):
        register(root, pdf, "doi:10.1000/unknown", expected_content_sha256="0" * 64)
    assert not _read_registry(root)["sources"]


@pytest.mark.parametrize("case", ["changed", "budget", "symlink", "invalid_hash"])
def test_local_mapping_rejects_unreviewed_inputs_without_writes(tmp_path, monkeypatch, case):
    root, pdf, row = fixture(tmp_path)
    expected = hashlib.sha256(pdf.read_bytes()).hexdigest()
    before = (root / "references/literature_work_registry.json").read_bytes()
    kwargs = {}
    if case == "changed":
        pdf.write_bytes(b"%PDF-replaced-after-preview\n")
    elif case == "budget":
        kwargs["attachment_read_budget"] = 1
    elif case == "symlink":
        original = Path.is_symlink
        monkeypatch.setattr(Path, "is_symlink", lambda path: path == pdf or original(path))
    else:
        expected = "not-a-content-hash"
    with pytest.raises(ValueError):
        register(root, pdf, row["work_id"], expected_content_sha256=expected, **kwargs)
    assert not _read_registry(root)["sources"]
    assert (root / "references/literature_work_registry.json").read_bytes() == before


def test_local_attachment_relocation_preserves_source_and_detects_later_bytes(tmp_path):
    root, pdf, row = fixture(tmp_path)
    first = register(root, pdf, row["work_id"])
    moved = tmp_path / "relocated.pdf"
    pdf.rename(moved)
    result = register(root, moved, row["work_id"], source_id=first["source_id"])
    assert result["status"] == "relocated" and result["source_id"] == first["source_id"]
    assert len(_read_registry(root)["sources"]) == 1
    assert _registered_pdf_paths(root) == [moved]
    moved.write_bytes(b"%PDF-new-version\n")
    assert read_shared_literature_snapshot(root)["items"][0]["attachment_state"] == "content_changed"


def test_local_source_permission_survives_relocation(tmp_path):
    from draftpaper_cli.literature_sources import _write_registry
    from draftpaper_cli.literature_transactions import literature_transaction

    root, pdf, row = fixture(tmp_path)
    first = register(root, pdf, row["work_id"])
    with literature_transaction(root):
        sources = _read_registry(root)
        sources["sources"][0]["access_policy"] = "revoked"
        _write_registry(root, sources)
    moved = tmp_path / "relocated.pdf"
    pdf.rename(moved)
    register(root, moved, row["work_id"], source_id=first["source_id"])
    assert _read_registry(root)["sources"][0]["access_policy"] == "revoked"
    assert _registered_pdf_paths(root) == []
    assert read_shared_literature_snapshot(root)["items"][0]["evidence_access"] == "metadata_only"


@pytest.mark.parametrize("case", ["stale", "restricted", "revoked_during_hash"])
def test_attachment_version_change_requires_current_authorized_predecessor(tmp_path, monkeypatch, case):
    from draftpaper_cli import literature_local_attachments as mapping
    from draftpaper_cli.literature_sources import _write_registry
    from draftpaper_cli.literature_transactions import literature_transaction

    root, pdf, row = fixture(tmp_path)
    first = register(root, pdf, row["work_id"])
    prior_hash = first["content_sha256"]
    new_pdf = tmp_path / "new-edition.pdf"
    new_pdf.write_bytes(b"%PDF-different-document-version\n")
    expected = hashlib.sha256(new_pdf.read_bytes()).hexdigest()
    if case == "restricted":
        with literature_transaction(root):
            registry = _read_registry(root)
            registry["sources"][0]["access_policy"] = "revoked"
            _write_registry(root, registry)
    before = _read_registry(root)
    records = project_registry_items(root)

    original = mapping.hash_attachment_pdf

    def guarded(path, budget):
        assert case == "revoked_during_hash", "A rejected replacement should not hash the temporary PDF"
        digest = original(path, budget)
        with literature_transaction(root):
            revoked = _read_registry(root)
            revoked["sources"][0]["access_policy"] = "revoked"
            _write_registry(root, revoked)
        return digest

    monkeypatch.setattr(mapping, "hash_attachment_pdf", guarded)
    with pytest.raises(ValueError, match="current" if case == "stale" else "restricted"):
        register(root, new_pdf, row["work_id"], expected_content_sha256=expected,
                 previous_content_sha256="f" * 64 if case == "stale" else prior_hash)
    if case == "revoked_during_hash":
        before["sources"][0]["access_policy"] = "revoked"
    assert _read_registry(root) == before
    assert project_registry_items(root) == records


def test_author_edit_during_local_hash_is_not_overwritten(tmp_path, monkeypatch):
    from draftpaper_cli import literature_local_attachments as mapping
    from draftpaper_cli.literature_repository import replace_literature_records

    root, pdf, row = fixture(tmp_path)
    original = mapping.hash_attachment_pdf

    def changed(path, budget):
        result = original(path, budget)
        items = project_registry_items(root)
        items[0]["deep_summary"] = {"methods": "A later author edit"}
        replace_literature_records(root, items)
        return result

    monkeypatch.setattr(mapping, "hash_attachment_pdf", changed)
    with pytest.raises(ValueError, match="changed during verification"):
        register(root, pdf, row["work_id"])
    assert project_registry_items(root)[0]["deep_summary"]["methods"] == "A later author edit"
    assert not _read_registry(root)["sources"]


def test_local_mapping_commit_failure_keeps_original_master_records(tmp_path, monkeypatch):
    from draftpaper_cli import literature_repository

    root, pdf, row = fixture(tmp_path)
    original = (root / "references/literature_work_registry.json").read_bytes()
    monkeypatch.setattr(literature_repository, "replace_literature_records",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("commit interrupted")))
    with pytest.raises(RuntimeError, match="commit interrupted"):
        register(root, pdf, row["work_id"])
    assert not _read_registry(root)["sources"]
    assert (root / "references/literature_work_registry.json").read_bytes() == original
