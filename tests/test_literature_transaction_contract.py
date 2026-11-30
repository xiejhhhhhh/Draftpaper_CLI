from fnmatch import fnmatchcase

import pytest

from draftpaper_cli.command_registry import COMMAND_SPECS


@pytest.mark.parametrize("name", ["build-reference-usage-plan", "build-data-context", "build-method-context"])
def test_existing_literature_writers_allow_only_scoped_transaction_metadata(name):
    spec = COMMAND_SPECS[name]
    for path in (
        ".draftpaper/literature_transaction.json",
        ".draftpaper/literature-transactions/abc/0.bak",
        "references/literature_commit.json",
        "references/literature_output_manifest.json",
    ):
        assert any(fnmatchcase(path, pattern) for pattern in spec.allowed_write_globs), (name, path)
    assert not any(fnmatchcase(".draftpaper/arbitrary-private/file.json", pattern) for pattern in spec.allowed_write_globs)
