import json

import pytest

from draftpaper_cli import literature_migration
from draftpaper_cli.project_scaffold import create_project


def _legacy(tmp_path):
    root = create_project(root=tmp_path, idea="Bounded legacy migration", field="science").path
    index = root / "references/literature_summaries/index.html"
    index.parent.mkdir(exist_ok=True)
    index.write_text(
        '<table><thead><tr><th>Title</th><th>Citation key</th></tr></thead>'
        '<tbody><tr><td>Legacy evidence study</td><td>Legacy2024</td></tr></tbody></table>',
        encoding="utf-8",
    )
    items = root / "references/literature_items.json"
    items.write_text(json.dumps([{"title": "Legacy evidence study", "bibtex_key": "Legacy2024", "abstract": "Original abstract", "reference_origin": "manual"}]), encoding="utf-8")
    return root


def test_migration_and_rollback_never_copy_or_delete_the_reference_tree(tmp_path, monkeypatch):
    root = _legacy(tmp_path)
    pdf = root / "references/pdfs/user.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(b"%PDF-1.4 user original")
    before = (root / "references/literature_items.json").read_bytes()
    preview = literature_migration.build_literature_migration_preview(root)

    def forbidden(*args, **kwargs):
        pytest.fail("whole-directory backup or deletion is forbidden")

    monkeypatch.setattr("shutil.copytree", forbidden)
    monkeypatch.setattr("shutil.rmtree", forbidden)
    applied = literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    assert applied["status"] == "applied"
    note = root / "references/user-added-note.md"
    note.write_text("Keep this new user note", encoding="utf-8")
    assert literature_migration.rollback_literature_migration(root)["status"] == "rolled_back"
    assert (root / "references/literature_items.json").read_bytes() == before
    assert pdf.read_bytes() == b"%PDF-1.4 user original"
    assert note.read_text(encoding="utf-8") == "Keep this new user note"
    assert not list((root / ".draftpaper/literature_migration_backups").rglob("*.pdf"))


def test_failed_migration_restores_only_managed_files(tmp_path, monkeypatch):
    root = _legacy(tmp_path)
    items = root / "references/literature_items.json"
    before = items.read_bytes()
    preview = literature_migration.build_literature_migration_preview(root)
    note = root / "references/user-note.md"

    def fail(*args, **kwargs):
        note.write_text("Created while migration failed", encoding="utf-8")
        items.write_text("[]", encoding="utf-8")
        raise RuntimeError("injected migration failure")

    monkeypatch.setattr(literature_migration, "_write_migrated_outputs", fail)
    with pytest.raises(RuntimeError, match="injected migration failure"):
        literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    assert note.read_text(encoding="utf-8") == "Created while migration failed"
    assert items.read_bytes() == before


@pytest.mark.parametrize("changed", ["literature_items.json", "literature_summaries/index.html"])
def test_migration_refuses_stale_preview_inputs(tmp_path, changed):
    root = _legacy(tmp_path)
    preview = literature_migration.build_literature_migration_preview(root)
    path = root / "references" / changed
    path.write_text(path.read_text(encoding="utf-8") + "\n ", encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="[Ss]tale|[Cc]hanged|[Ii]nput"):
        literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    assert path.read_bytes() == before


def test_rollback_refuses_changes_to_managed_outputs(tmp_path):
    root = _legacy(tmp_path)
    preview = literature_migration.build_literature_migration_preview(root)
    literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    items = root / "references/literature_items.json"
    changed = items.read_bytes() + b"\n "
    items.write_bytes(changed)
    with pytest.raises(ValueError, match="[Cc]hanged|[Ii]ntegrity"):
        literature_migration.rollback_literature_migration(root)
    assert items.read_bytes() == changed


def test_explicit_migration_archives_and_restores_a_handmade_review_page(tmp_path):
    root = _legacy(tmp_path)
    page = root / "references/review/index.html"
    page.parent.mkdir()
    original = b"<!doctype html><p>User-authored standalone review</p>"
    page.write_bytes(original)
    preview = literature_migration.build_literature_migration_preview(root)
    assert preview.get("handmade_review_action") == "archive_before_replace"
    literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    assert page.read_bytes() != original
    literature_migration.rollback_literature_migration(root)
    assert page.read_bytes() == original


def test_migration_preserves_unmanaged_files_beside_detail_pages(tmp_path):
    root = _legacy(tmp_path)
    note = root / "references/literature_summaries/user-note.md"
    note.write_text("Do not replace this directory", encoding="utf-8")
    preview = literature_migration.build_literature_migration_preview(root)
    literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    assert note.read_text(encoding="utf-8") == "Do not replace this directory"


def test_rollback_rejects_an_archive_outside_the_project(tmp_path):
    root = _legacy(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    receipt = root / "references/literature_migration_receipt.json"
    receipt.write_text(json.dumps({"rollback_archive": str(outside), "snapshot_hash": None}), encoding="utf-8")
    with pytest.raises(ValueError, match="[Uu]nsafe|[Ii]nvalid|[Aa]rchive"):
        literature_migration.rollback_literature_migration(root)
    assert outside.is_dir()


def test_apply_uses_the_reviewed_packet_without_rebuilding_it(tmp_path, monkeypatch):
    root = _legacy(tmp_path)
    preview = literature_migration.build_literature_migration_preview(root)

    def forbidden(*args, **kwargs):
        pytest.fail("An apply action must not replace the reviewed preview")

    monkeypatch.setattr(literature_migration, "build_literature_migration_preview", forbidden)
    assert literature_migration.migrate_literature_index(root, apply=True, packet_hash=preview["packet_hash"])["status"] == "applied"


def test_apply_requires_an_explicit_reviewed_packet_hash(tmp_path):
    root = _legacy(tmp_path)
    with pytest.raises(ValueError, match="[Pp]acket|[Hh]ash"):
        literature_migration.migrate_literature_index(root, apply=True)


def test_legacy_material_merge_is_idempotent_and_preserves_originals(tmp_path, monkeypatch):
    root = _legacy(tmp_path)
    items_path = root / "references/literature_items.json"
    items = json.loads(items_path.read_text(encoding="utf-8"))
    items[0]["screening_summary"] = {"research_question": "User-written scientific summary", "relevance_to_study": "Background only"}
    items[0]["usage_notes"] = "Use only as background evidence"
    items_path.write_text(json.dumps(items), encoding="utf-8")
    pdf = root / "references/pdfs/original.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(b"%PDF-1.4 original attachment")
    note = root / "guidance/learning/user-note.md"
    note.parent.mkdir(parents=True)
    note.write_text("Keep my learning note", encoding="utf-8")
    page = root / "references/review/index.html"
    page.parent.mkdir()
    original_page = b"<!doctype html><p>User-authored review</p>"
    page.write_bytes(original_page)
    originals = {path: path.read_bytes() for path in (items_path, pdf, note, page)}

    preview = literature_migration.build_literature_migration_preview(root)
    assert {path: path.read_bytes() for path in originals} == originals
    first = literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    receipt_path = root / literature_migration.RECEIPT_RELATIVE_PATH
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    archive = root / receipt["rollback_archive"]
    archive_manifest = json.loads((archive / "manifest.json").read_text(encoding="utf-8"))
    page_entry = next(i for i, entry in enumerate(archive_manifest["entries"]) if entry["path"] == "references/review/index.html")
    assert (archive / f"{page_entry}.bak").read_bytes() == original_page
    migrated = json.loads(items_path.read_text(encoding="utf-8"))
    assert len(migrated) == 1
    assert migrated[0]["screening_summary"] == items[0]["screening_summary"]
    assert migrated[0]["usage_notes"] == items[0]["usage_notes"]
    before_replay = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file() and path.suffix != ".lock"
    }

    def forbidden(*args, **kwargs):
        pytest.fail("Completed reviewed migration must not reproject, acquire or rearchive")

    monkeypatch.setattr(literature_migration, "_write_migrated_outputs", forbidden)
    monkeypatch.setattr(literature_migration, "_save_archive", forbidden)
    second = literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    assert second["status"] == "applied" and second["reused"] is True
    assert second["snapshot_hash"] == first["snapshot_hash"]
    assert second["item_count"] == first["item_count"]
    assert {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob("*") if path.is_file() and path.suffix != ".lock"
    } == before_replay
    assert pdf.read_bytes() == originals[pdf] and note.read_bytes() == originals[note]


@pytest.mark.parametrize("changed", ["output", "archive", "backup", "journal", "later_core_update"])
def test_completed_migration_replay_refuses_changed_or_incomplete_state(tmp_path, changed):
    root = _legacy(tmp_path)
    preview = literature_migration.build_literature_migration_preview(root)
    literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    receipt = json.loads((root / literature_migration.RECEIPT_RELATIVE_PATH).read_text(encoding="utf-8"))
    archive = root / receipt["rollback_archive"]
    if changed == "output":
        path = root / "references/literature_items.json"
        path.write_bytes(path.read_bytes() + b"\n ")
    elif changed == "archive":
        path = archive / "manifest.json"
        path.write_bytes(path.read_bytes() + b"\n ")
    elif changed == "backup":
        path = next(archive.glob("*.bak"))
        path.write_bytes(b"modified original")
    elif changed == "journal":
        from draftpaper_cli.literature_transactions import JOURNAL_PATH
        path = root / JOURNAL_PATH
        journal = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**journal, "status": "applying"}), encoding="utf-8")
    else:
        from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records
        items = project_registry_items(root)
        replace_literature_records(root, [*items, {"title": "New scientific fact after migration", "doi": "10.1000/later-core-fact", "reference_origin": "manual"}])
        path = root / "references/literature_work_registry.json"
    before = path.read_bytes()
    with pytest.raises(ValueError, match="[Cc]hanged|[Ii]ntegrity|[Ii]ncomplete|[Ii]nput|[Aa]rchive"):
        literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    assert path.read_bytes() == before
