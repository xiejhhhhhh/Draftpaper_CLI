from pathlib import Path

import pytest

from draftpaper_cli.scoped_transaction import ScopedProjectTransaction


def test_literal_state_transaction_never_walks_the_project(tmp_path, monkeypatch):
    path = tmp_path / "project.json"
    path.write_bytes(b"original")
    extra = tmp_path / "methods/stage_manifest.json"
    extra.parent.mkdir()
    sentinel = tmp_path / "cutouts/user.pdf"
    sentinel.parent.mkdir()
    sentinel.write_bytes(b"user data")

    def forbidden_walk(*args, **kwargs):
        pytest.fail("Literal state updates must not scan the paper data tree")

    monkeypatch.setattr(Path, "rglob", forbidden_walk)
    with ScopedProjectTransaction(tmp_path, ("project.json", "methods/stage_manifest.json")):
        path.write_bytes(b"changed")
        extra.write_bytes(b"new state")
    assert path.read_bytes() == b"original"
    assert not extra.exists()
    assert sentinel.read_bytes() == b"user data"


@pytest.mark.parametrize("pattern", ["../outside.json", "/outside.json"])
def test_literal_transaction_rejects_paths_outside_project(tmp_path, pattern):
    with pytest.raises(ValueError, match="[Rr]elative|[Uu]nsafe|[Oo]utside"):
        ScopedProjectTransaction(tmp_path, (pattern,))


def test_wildcard_transaction_still_restores_only_matching_outputs(tmp_path):
    owned = tmp_path / "references/owned.json"
    owned.parent.mkdir()
    owned.write_bytes(b"original")
    note = tmp_path / "references/user.txt"
    note.write_bytes(b"keep")
    added = owned.with_name("added.json")
    with ScopedProjectTransaction(tmp_path, ("references/*.json",)):
        owned.write_bytes(b"changed")
        added.write_bytes(b"new")
    assert owned.read_bytes() == b"original"
    assert not added.exists()
    assert note.read_bytes() == b"keep"
