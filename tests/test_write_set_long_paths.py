import hashlib
import os
from pathlib import Path

import pytest

from draftpaper_cli.write_set_guard import (
    BoundaryViolation,
    resolve_confined_path,
    snapshot_tree,
)


@pytest.mark.skipif(os.name != "nt", reason="Windows MAX_PATH regression")
def test_snapshot_hashes_existing_long_file_without_changing_identity(tmp_path):
    name = "e" * 220 + ".json"
    target = tmp_path / name
    extended = Path("\\\\?\\" + str(target.resolve()))
    assert len(str(target)) > 260
    extended.write_bytes(b"private scientific evidence")
    try:
        result = snapshot_tree(tmp_path)
        assert list(result) == [name]
        assert result[name].size == 27
        assert result[name].sha256 == hashlib.sha256(b"private scientific evidence").hexdigest()
        with pytest.raises(BoundaryViolation):
            resolve_confined_path(tmp_path, str(extended))
    finally:
        extended.unlink(missing_ok=True)
