from contextvars import copy_context
from pathlib import Path

import pytest

from draftpaper_cli.command_registry import COMMAND_SPECS
from draftpaper_cli.state_kernel import append_jsonl_locked, atomic_write_bytes
from draftpaper_cli.write_set_guard import BoundaryViolation, WriteSetGuard


def test_copied_context_loses_authority_when_scope_exits(tmp_path: Path) -> None:
    note = tmp_path / "author.md"
    note.write_bytes(b"before")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        copied = copy_context()
    copied.run(atomic_write_bytes, note, b"later actor")

    report = guard.assess()
    result = guard.rollback_violations(report)

    assert report["attributed_write_set"] == []
    assert result["preserved_unattributed"] == ["author.md"]
    assert note.read_bytes() == b"later actor"


@pytest.mark.parametrize("append", [False, True])
def test_rejected_intent_does_not_create_parent_directories(tmp_path: Path, monkeypatch, append: bool) -> None:
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    target = tmp_path / "new-directory" / "output.json"

    def reject(*args, **kwargs):
        raise BoundaryViolation("intent rejected")

    monkeypatch.setattr(guard, "before_write", reject)
    with guard.observe_managed_writes(), pytest.raises(BoundaryViolation, match="rejected"):
        if append:
            append_jsonl_locked(target, {"value": 1})
        else:
            atomic_write_bytes(target, b"data")

    assert not target.parent.exists()


def test_backups_are_captured_only_for_managed_write_intents(tmp_path: Path) -> None:
    untouched, output = tmp_path / "author.md", tmp_path / "output.json"
    untouched.write_bytes(b"private author content")
    output.write_bytes(b"before")
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"], rollback_budget_bytes=6)

    assert guard.rollback_content == {}
    with guard.observe_managed_writes():
        atomic_write_bytes(output, b"after")
    assert guard.rollback_content == {"output.json": b"before"}
    assert sum(map(len, guard.rollback_content.values())) <= 6


def test_repeated_large_appends_do_not_claim_verified_rollback(tmp_path: Path, monkeypatch) -> None:
    from draftpaper_cli import write_set_guard

    monkeypatch.setattr(write_set_guard, "ROLLBACK_FILE_LIMIT", 8)
    ledger = tmp_path / "large.jsonl"
    original = b'{"existing": true}\n'
    ledger.write_bytes(original)
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        append_jsonl_locked(ledger, {"step": 1})
        append_jsonl_locked(ledger, {"step": 2})

    report = guard.assess()
    before_rollback = ledger.read_bytes()
    result = guard.rollback_violations(report)
    assert report["attributed_write_set"] == []
    assert result["status"] == "rollback_incomplete"
    assert result["preserved_unattributed"] == ["large.jsonl"]
    assert ledger.read_bytes() == before_rollback
    assert before_rollback.startswith(original)
    assert len(before_rollback.splitlines()) == 3


def test_unverified_append_continuity_never_authorizes_replacement(tmp_path: Path, monkeypatch) -> None:
    from draftpaper_cli import write_set_guard

    monkeypatch.setattr(write_set_guard, "ROLLBACK_FILE_LIMIT", 8)
    ledger = tmp_path / "large.jsonl"
    ledger.write_bytes(b'{"existing": true}\n')
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        append_jsonl_locked(ledger, {"step": 1})
        appended = ledger.read_bytes()
        with pytest.raises(BoundaryViolation, match="changed"):
            atomic_write_bytes(ledger, b"replacement")
    assert ledger.read_bytes() == appended


def test_external_append_breaks_unverified_continuity_without_losing_its_bytes(tmp_path: Path, monkeypatch) -> None:
    from draftpaper_cli import write_set_guard

    monkeypatch.setattr(write_set_guard, "ROLLBACK_FILE_LIMIT", 8)
    ledger = tmp_path / "large.jsonl"
    ledger.write_bytes(b'{"existing": true}\n')
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["inventory-data"])
    with guard.observe_managed_writes():
        append_jsonl_locked(ledger, {"step": 1})
        with ledger.open("ab") as handle:
            handle.write(b'{"external": true}\n')
        changed = ledger.read_bytes()
        with pytest.raises(BoundaryViolation, match="changed"):
            append_jsonl_locked(ledger, {"step": 2})
    assert ledger.read_bytes() == changed
