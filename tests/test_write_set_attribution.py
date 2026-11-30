from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from draftpaper_cli.command_registry import COMMAND_SPECS
from draftpaper_cli.state_kernel import append_jsonl_locked, atomic_write_bytes
from draftpaper_cli.write_set_guard import BoundaryViolation, WriteSetGuard


def test_unattributed_author_edit_before_assessment_is_preserved(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_bytes(b"baseline")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note.write_bytes(b"author edit while Core was running")

    report = guard.assess()
    result = guard.rollback_violations(report)

    assert note.read_bytes() == b"author edit while Core was running"
    assert report["unattributed_changes"] == ["author.md"]
    assert result["status"] == "rollback_incomplete"
    assert result["preserved_unattributed"] == ["author.md"]
    assert note.read_bytes() == b"author edit while Core was running"


def test_unattributed_new_file_is_not_deleted(tmp_path: Path) -> None:
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note = tmp_path / "author.md"
    note.write_bytes(b"new author material")

    result = guard.rollback_violations(guard.assess())

    assert result["removed"] == []
    assert result["preserved_unattributed"] == ["author.md"]
    assert note.read_bytes() == b"new author material"


def test_assessment_field_cannot_forge_managed_write_ownership(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_bytes(b"old note")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note.write_bytes(b"latest author note")
    report = guard.assess()
    report["attributed_write_set"] = ["author.md"]

    result = guard.rollback_violations(report)

    assert note.read_bytes() == b"latest author note"
    assert result["preserved_unattributed"] == ["author.md"]


def test_unattributed_delete_is_not_recreated_from_old_baseline(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_bytes(b"old note")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note.unlink()

    result = guard.rollback_violations(guard.assess())

    assert not note.exists()
    assert result["status"] == "rollback_incomplete"
    assert result["preserved_unattributed"] == ["author.md"]


def test_modified_assessment_cannot_read_outside_project(tmp_path: Path, monkeypatch) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"private outside content")
    guard = WriteSetGuard(root, COMMAND_SPECS["inventory-data"])
    report = guard.assess()
    report["actual_write_set"] = ["../outside.txt"]
    original, reads = Path.open, []

    def record(path, *args, **kwargs):
        if path.resolve() == outside:
            reads.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", record)
    result = guard.rollback_violations(report)

    assert reads == []
    assert result["status"] == "rollback_incomplete"


def test_owned_file_without_backup_budget_is_not_falsely_restored(tmp_path: Path) -> None:
    output = tmp_path / "unexpected.json"
    output.write_bytes(b"before")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"], rollback_budget_bytes=0)
    with guard.observe_managed_writes():
        atomic_write_bytes(output, b"Core mutation")

    result = guard.rollback_violations(guard.assess())

    assert result["status"] == "rollback_incomplete"
    assert result["unrecoverable"] == ["unexpected.json"]
    assert output.read_bytes() == b"Core mutation"


def test_only_recorded_core_write_is_restored_not_concurrent_author_note(tmp_path: Path) -> None:
    output, note = tmp_path / "unexpected.json", tmp_path / "author.md"
    output.write_bytes(b"before")
    note.write_bytes(b"old note")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        atomic_write_bytes(output, b"Core mutation")
        note.write_bytes(b"latest author note")

    report = guard.assess()
    result = guard.rollback_violations(report)

    assert report["attributed_write_set"] == ["unexpected.json"]
    assert result["restored"] == ["unexpected.json"]
    assert result["preserved_unattributed"] == ["author.md"]
    assert output.read_bytes() == b"before"
    assert note.read_bytes() == b"latest author note"


def test_author_overwrite_of_recorded_output_before_assessment_is_not_owned(tmp_path: Path) -> None:
    output = tmp_path / "unexpected.json"
    output.write_bytes(b"before")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        atomic_write_bytes(output, b"Core mutation")
        output.write_bytes(b"author superseded this output")

    report = guard.assess()
    result = guard.rollback_violations(report)

    assert report["attributed_write_set"] == []
    assert result["preserved_unattributed"] == ["unexpected.json"]
    assert output.read_bytes() == b"author superseded this output"


def test_changed_preimage_blocks_core_write_before_overwriting_author_content(tmp_path: Path) -> None:
    output = tmp_path / "unexpected.json"
    output.write_bytes(b"old baseline")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    output.write_bytes(b"author changed it before the Core write")
    with guard.observe_managed_writes(), pytest.raises(BoundaryViolation, match="changed"):
        atomic_write_bytes(output, b"Core mutation")

    result = guard.rollback_violations(guard.assess())

    assert result["status"] == "rollback_incomplete"
    assert output.read_bytes() == b"author changed it before the Core write"


def test_repeated_recorded_writes_restore_first_preimage(tmp_path: Path) -> None:
    output = tmp_path / "unexpected.json"
    output.write_bytes(b"before")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        atomic_write_bytes(output, b"first")
        atomic_write_bytes(output, b"second")

    result = guard.rollback_violations(guard.assess())

    assert result["status"] == "rolled_back"
    assert output.read_bytes() == b"before"


def test_other_thread_using_atomic_writer_does_not_acquire_command_ownership(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_bytes(b"old note")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes(), ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(atomic_write_bytes, note, b"another actor's note").result(timeout=10)

    result = guard.rollback_violations(guard.assess())

    assert result["preserved_unattributed"] == ["author.md"]
    assert note.read_bytes() == b"another actor's note"


def test_observer_is_reset_after_exception(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_bytes(b"old note")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with pytest.raises(RuntimeError), guard.observe_managed_writes():
        raise RuntimeError("stop the command")
    atomic_write_bytes(note, b"next actor")

    result = guard.rollback_violations(guard.assess())

    assert result["preserved_unattributed"] == ["author.md"]
    assert note.read_bytes() == b"next actor"


def test_failed_atomic_publication_does_not_create_ownership(tmp_path: Path, monkeypatch) -> None:
    from draftpaper_cli import state_kernel

    note = tmp_path / "author.md"
    note.write_bytes(b"old note")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])

    def fail(*args):
        raise OSError("publication interrupted")

    monkeypatch.setattr(state_kernel.os, "replace", fail)
    with guard.observe_managed_writes(), pytest.raises(OSError, match="interrupted"):
        atomic_write_bytes(note, b"uncommitted bytes")

    report = guard.assess()
    assert report["actual_write_set"] == []
    assert report["attributed_write_set"] == []
    assert note.read_bytes() == b"old note"


def test_locked_append_participates_in_owned_rollback(tmp_path: Path) -> None:
    output = tmp_path / "unexpected.jsonl"
    output.write_bytes(b'{"old": true}\n')
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        append_jsonl_locked(output, {"new": True})

    result = guard.rollback_violations(guard.assess())

    assert result["status"] == "rolled_back"
    assert output.read_bytes() == b'{"old": true}\n'


@pytest.mark.parametrize("author_edit", [False, True])
def test_cli_recovers_owned_outputs_but_preserves_unattributed_edits(
    tmp_path: Path, monkeypatch, capsys, author_edit: bool,
) -> None:
    import json
    from types import SimpleNamespace

    from draftpaper_cli import cli
    from draftpaper_cli.passport import refresh_project_passport
    from draftpaper_cli.project_scaffold import create_project

    root = create_project(root=tmp_path, idea="Write ownership CLI fixture", field="science").path
    output, note = root / "unexpected.json", root / "author.md"
    output.write_bytes(b"before")
    note.write_bytes(b"old author note")
    refresh_project_passport(root)

    def handler(argv, *, result_sink):
        atomic_write_bytes(output, b"Core mutation")
        if author_edit:
            note.write_bytes(b"new author note")
        result_sink.append((SimpleNamespace(command="inventory-data", project=str(root)), {"status": "passed"}, 0))
        print(json.dumps({"status": "passed"}))
        return 0

    monkeypatch.setattr(cli, "_main_without_passport_refresh", handler)
    code = cli.main(["inventory-data", "--project", str(root), "--json-full"])
    captured = capsys.readouterr()
    payload = json.loads(captured.err)

    assert code == (5 if author_edit else 4)
    assert captured.out == ""
    assert payload["scientific_decision"] == "not_committed"
    assert "unexpected.json" in payload["attributed_write_set"]
    assert output.read_bytes() == b"before"
    assert payload["rollback"]["status"] == ("rollback_incomplete" if author_edit else "rolled_back")
    assert note.read_bytes() == (b"new author note" if author_edit else b"old author note")
    if author_edit:
        assert payload["rollback"]["preserved_unattributed"] == ["author.md"]
