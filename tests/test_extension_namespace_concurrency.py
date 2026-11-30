import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from draftpaper_cli.command_registry import COMMAND_SPECS
from draftpaper_cli.state_kernel import atomic_write_bytes
from draftpaper_cli.write_set_guard import BoundaryViolation, WriteSetGuard


@pytest.mark.parametrize("namespace", ["guidance", "guidance_reviews", "Guidance"])
def test_external_namespace_edit_does_not_abort_valid_core_output(tmp_path: Path, namespace: str) -> None:
    note, output = tmp_path / namespace / "notes.md", tmp_path / "data/output.json"
    note.parent.mkdir()
    output.parent.mkdir()
    note.write_bytes(b"old note")
    output.write_bytes(b"before")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        atomic_write_bytes(output, b"after")
        note.write_bytes(b"new external note")

    report = guard.assess()

    assert report["status"] == "passed"
    assert report["external_namespace_changes"] == [f"{namespace}/notes.md"]
    assert report["actual_write_set"] == ["data/output.json"]
    assert report["attributed_write_set"] == ["data/output.json"]
    assert note.read_bytes() == b"new external note"


def test_core_cannot_claim_write_authority_over_extension_namespace(tmp_path: Path) -> None:
    note = tmp_path / "guidance/notes.md"
    note.parent.mkdir()
    note.write_bytes(b"author note")
    # A broad historical resume glob does not transfer the extension's files.
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["resume"])
    with guard.observe_managed_writes(), pytest.raises(BoundaryViolation, match="extension-owned"):
        atomic_write_bytes(note, b"Core overwrite")
    assert note.read_bytes() == b"author note"


def test_core_guard_does_not_open_external_note_bodies(tmp_path: Path, monkeypatch) -> None:
    note = tmp_path / "guidance/notes.md"
    note.parent.mkdir()
    note.write_bytes(b"private note body")
    original = Path.open

    def reject(path, *args, **kwargs):
        if path == note:
            raise AssertionError("Core must not hash or back up a consumer note body")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", reject)
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    assert guard.assess()["status"] == "passed"


def test_core_preflight_does_not_require_access_to_foreign_write_roots(tmp_path: Path, monkeypatch) -> None:
    from draftpaper_cli import write_set_guard

    original, checked = write_set_guard.resolve_confined_path, []

    def confined(root, candidate, **kwargs):
        checked.append(str(candidate))
        if str(candidate) in {"guidance", "guidance_reviews"}:
            raise BoundaryViolation("Consumer folder is unavailable to Core")
        return original(root, candidate, **kwargs)

    monkeypatch.setattr(write_set_guard, "resolve_confined_path", confined)
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["resume"])
    report = guard.preflight()
    assert report["status"] == "passed"
    assert "guidance" not in checked and "guidance_reviews" not in checked
    assert set(report["extension_owned_globs"]) == {"guidance/**", "guidance_reviews/**"}


@pytest.mark.parametrize("relative", ["guidance_like/notes.md", "nested/guidance/notes.md", "references/notes.md"])
def test_namespace_policy_does_not_hide_unrelated_out_of_scope_writes(tmp_path: Path, relative: str) -> None:
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    target = tmp_path / relative
    target.parent.mkdir(parents=True)
    target.write_bytes(b"unattributed change")
    report = guard.assess()
    assert report["status"] == "boundary_violation"
    assert relative in report["violations"]


def test_cli_commits_core_work_without_adopting_or_attributing_external_notes(tmp_path, monkeypatch, capsys) -> None:
    from draftpaper_cli import cli
    from draftpaper_cli.passport import refresh_project_passport
    from draftpaper_cli.stale_sync import detect_artifact_drift
    from draftpaper_cli.project_scaffold import create_project

    root = create_project(root=tmp_path, idea="Independent consumer concurrent notes", field="science").path
    output = root / "data/inventory.json"
    output.write_bytes(b'{"revision": 1}')
    note = root / "guidance/notes.md"
    note.parent.mkdir()
    note.write_bytes(b"old note")
    refresh_project_passport(root)

    def handler(argv, *, result_sink):
        atomic_write_bytes(output, b'{"revision": 2}')
        note.write_bytes(b"new external note")
        result_sink.append((SimpleNamespace(project=str(root), command="inventory-data"), {"status": "passed"}, 0))
        print(json.dumps({"status": "passed"}))
        return 0

    monkeypatch.setattr(cli, "_main_without_passport_refresh", handler)
    code = cli.main(["inventory-data", "--project", str(root), "--json-full"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert json.loads(captured.out)["status"] == "passed"
    receipt = json.loads((root / "transaction_ledger.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert receipt["transaction_status"] == "committed"
    assert "data/inventory.json" in receipt["actual_write_set"]
    assert "guidance/notes.md" not in receipt["actual_write_set"]
    assert receipt["external_namespace_changes"] == ["guidance/notes.md"]
    assert output.read_bytes() == b'{"revision": 2}'
    assert note.read_bytes() == b"new external note"
    note.write_bytes(b"another note-only edit")
    assert detect_artifact_drift(root)["status"] == "clean"
