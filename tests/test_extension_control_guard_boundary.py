from pathlib import Path

import pytest

from draftpaper_cli.command_registry import COMMAND_SPECS
from draftpaper_cli.state_kernel import atomic_write_bytes
from draftpaper_cli.write_set_guard import BoundaryViolation, WriteSetGuard, snapshot_tree


def fixture(tmp_path, monkeypatch):
    control = tmp_path / "guidance/material_migrations/packet/.generic-publish.guard"
    control.parent.mkdir(parents=True)
    control.write_bytes(b"\0")
    note = tmp_path / "guidance/author-note.md"
    note.write_bytes(b"author-owned note")
    original = Path.open

    def locked(path, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode", "r")
        if path == control and ("r" in mode or "+" in mode):
            raise PermissionError("OS-owned guard byte is locked")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", locked)
    return control, note


def test_core_guard_retains_extension_control_metadata_without_reading_locked_bytes(tmp_path, monkeypatch):
    control, note = fixture(tmp_path, monkeypatch)
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["register-local-attachment"])
    relative = control.relative_to(tmp_path).as_posix()
    assert guard.baseline[relative].size == 1
    assert guard.baseline[relative].sha256 is None
    assert relative not in guard.rollback_content
    assert note.relative_to(tmp_path).as_posix() not in guard.rollback_content
    assert guard.assess()["status"] == "passed"
    with guard.observe_managed_writes(), pytest.raises(BoundaryViolation, match="extension-owned"):
        atomic_write_bytes(note, b"forbidden Core write")
    assert note.read_bytes() == b"author-owned note"
    note.write_bytes(b"new author note")
    assessment = guard.assess()
    assert assessment["status"] == "passed"
    assert note.relative_to(tmp_path).as_posix() in assessment["external_namespace_changes"]
    assert note.relative_to(tmp_path).as_posix() not in assessment["actual_write_set"]


def test_control_mutation_is_not_hidden_or_unsafely_restored(tmp_path, monkeypatch):
    control, _ = fixture(tmp_path, monkeypatch)
    guard = WriteSetGuard(tmp_path, COMMAND_SPECS["register-local-attachment"])
    control.write_bytes(b"changed-control")
    assessment = guard.assess()
    relative = control.relative_to(tmp_path).as_posix()
    assert assessment["status"] == "passed"
    assert relative in assessment["external_namespace_changes"]
    assert relative not in assessment["actual_write_set"]
    assert guard.rollback_violations(assessment)["removed"] == []
    assert control.stat().st_size == len(b"changed-control")


def test_reserved_name_outside_extension_roots_does_not_bypass_body_protection(tmp_path, monkeypatch):
    fake = tmp_path / "data/.generic-publish.guard"
    fake.parent.mkdir()
    fake.write_bytes(b"not a recognized runtime control file")
    read = Path.open

    def denied(path, *args, **kwargs):
        if path == fake:
            raise PermissionError("ordinary project file is unreadable")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", denied)
    with pytest.raises(PermissionError):
        snapshot_tree(tmp_path)


def test_official_cli_runs_under_real_extension_lock_without_importing_learn(tmp_path):
    import hashlib
    import json
    import os
    import subprocess
    import sys

    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.passport import refresh_project_passport
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Independent extension interoperability", field="science").path
    write_reference_outputs(root, [{"title": "An independently registered material", "doi": "10.1000/core-only-lock",
                                    "reference_origin": "manual"}])
    work = project_registry_items(root)[0]["work_id"]
    control = root / "guidance/material_migrations/selected/.generic-publish.guard"
    control.parent.mkdir(parents=True)
    control.write_bytes(b"\0")
    note = root / "guidance/author-note.md"
    note.write_bytes(b"not owned by Core")
    pdf = tmp_path / "selected.pdf"
    pdf.write_bytes(b"%PDF-independent-CLI-fixture\n")
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    refresh_project_passport(root)
    # Refuse private imports even if this developer's environment has Learn.
    script = """
import importlib.abc
import runpy
import sys
class NoLearn(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'draftpaper_guidance_runtime', 'draftpaper_learn'}:
            raise AssertionError('Core attempted a private consumer import')
sys.meta_path.insert(0, NoLearn())
sys.argv[0] = 'draftpaper'
runpy.run_module('draftpaper_cli.cli', run_name='__main__')
"""
    with control.open("r+b") as locked:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(locked.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(locked, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            result = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "-c", script,
                 "register-local-attachment", "--project", str(root), "--work-id", work,
                 "--path", str(pdf), "--expected-content-sha256", digest, "--json-full"],
                cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True,
                encoding="utf-8", timeout=150, check=False,
            )
        finally:
            locked.seek(0)
            if os.name == "nt":
                msvcrt.locking(locked.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(locked, fcntl.LOCK_UN)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "registered"
    assert payload["parsed"] is False and payload["scientific_confirmation_changed"] is False
    assert project_registry_items(root)[0]["local_file_id"] == digest
    assert note.read_bytes() == b"not owned by Core"
    assert control.read_bytes() == b"\0"
