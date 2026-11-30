import os
from pathlib import Path

from draftpaper_cli.command_registry import COMMAND_SPECS
from draftpaper_cli.state_kernel import atomic_write_bytes
from draftpaper_cli.write_set_guard import WriteSetGuard


def test_rollback_preserves_edit_made_after_assessment(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_text("baseline", encoding="utf-8")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note.write_text("bad command", encoding="utf-8")
    report = guard.assess()
    note.write_text("new author content", encoding="utf-8")

    result = guard.rollback_violations(report)

    assert result["status"] == "rollback_incomplete"
    assert result["concurrent_changes"] == ["author.md"]
    assert note.read_text(encoding="utf-8") == "new author content"


def test_rollback_does_not_remove_changed_created_file(tmp_path: Path) -> None:
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note = tmp_path / "author.md"
    note.write_text("command", encoding="utf-8")
    report = guard.assess()
    note.write_text("author now owns this", encoding="utf-8")

    result = guard.rollback_violations(report)

    assert result["concurrent_changes"] == ["author.md"]
    assert result["removed"] == []
    assert note.read_text(encoding="utf-8") == "author now owns this"


def test_rollback_preserves_recreated_deleted_file(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_text("baseline", encoding="utf-8")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note.unlink()
    report = guard.assess()
    note.write_text("author restored it", encoding="utf-8")

    result = guard.rollback_violations(report)

    assert result["status"] == "rollback_incomplete"
    assert result["concurrent_changes"] == ["author.md"]
    assert note.read_text(encoding="utf-8") == "author restored it"


def test_rollback_rechecks_bytes_even_when_size_and_timestamp_match(tmp_path: Path) -> None:
    note = tmp_path / "author.txt"
    note.write_bytes(b"a" * (3 * 1024 * 1024))
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note.write_bytes(b"b" * note.stat().st_size)
    report = guard.assess()
    stat = note.stat()
    note.write_bytes(b"c" * stat.st_size)
    os.utime(note, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    result = guard.rollback_violations(report)

    assert result["concurrent_changes"] == ["author.txt"]
    assert note.read_bytes() == b"c" * stat.st_size


def test_rollback_backup_has_total_budget_and_does_not_read_omitted_bodies(tmp_path: Path, monkeypatch) -> None:
    files = [tmp_path / f"note-{index}.txt" for index in range(3)]
    for path in files:
        path.write_bytes(b"before")
    original = Path.read_bytes
    body_reads = []

    def record(path):
        body_reads.append(path)
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", record)
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"], rollback_budget_bytes=6)

    assert guard.rollback_content == {}
    with guard.observe_managed_writes():
        atomic_write_bytes(files[0], b"after")
        atomic_write_bytes(files[1], b"after")
    assert sum(map(len, guard.rollback_content.values())) <= 6
    assert len(guard.rollback_content) == 1
    assert guard.backup_budget_exhausted is True
    # Neither hashing nor backups may read an unbounded body into memory.
    assert body_reads == []
    omitted = files[1]
    result = guard.rollback_violations(guard.assess())
    assert result["status"] == "rollback_incomplete"
    assert omitted.name in result["unrecoverable"]
    assert omitted.read_bytes() == b"after"


def test_rollback_rejects_an_older_assessment(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_text("baseline", encoding="utf-8")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    note.write_text("first", encoding="utf-8")
    earlier = guard.assess()
    note.write_text("second", encoding="utf-8")
    guard.assess()

    result = guard.rollback_violations(earlier)

    assert result["status"] == "rollback_incomplete"
    assert note.read_text(encoding="utf-8") == "second"
