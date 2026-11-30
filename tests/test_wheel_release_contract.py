from __future__ import annotations

from pathlib import Path
import zipfile

import pytest
from packaging.requirements import Requirement

from tools import verify_wheel_install
from draftpaper_cli.toml_compat import tomllib
from tools.verify_wheel_install import (
    EXPECTED_ENTRY_COUNT,
    EXPECTED_FIXTURE_COUNT,
    EXPECTED_PACKAGE_VERSION,
    _source_registry_summary,
)


def test_wheel_release_contract_matches_source_checkout() -> None:
    summary = _source_registry_summary()

    assert summary["package_version"] == EXPECTED_PACKAGE_VERSION
    assert summary["workflow_skill_version"] == EXPECTED_PACKAGE_VERSION
    assert summary["workflow_contract_version"] == EXPECTED_PACKAGE_VERSION
    assert summary["entry_count"] == EXPECTED_ENTRY_COUNT
    assert summary["fixture_count"] == EXPECTED_FIXTURE_COUNT
    assert summary["astronomy_semantics_present"] is True


def test_core_bibtex_dependency_stays_on_the_supported_v1_api() -> None:
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    requirement = next(Requirement(value) for value in project["project"]["dependencies"] if Requirement(value).name == "bibtexparser")
    assert "1.4.4" in requirement.specifier
    assert "2.0.0" not in requirement.specifier, "Core uses bibtexparser.loads, removed in v2"


def test_wheel_parity_covers_every_packaged_runtime_file(tmp_path):
    package = tmp_path / "source/draftpaper_cli"
    package.mkdir(parents=True)
    (package / "module.py").write_bytes(b"CURRENT = True\n")
    wheel = tmp_path / "candidate.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("draftpaper_cli/module.py", b"CURRENT = True\n")
        archive.writestr("candidate.dist-info/METADATA", b"Name: candidate\n")
    result = verify_wheel_install._wheel_source_parity(wheel, source_root=package.parent)
    assert result == {"status": "passed", "package_file_count": 1}


@pytest.mark.parametrize("relative", ["new_module.py", "resources/schemas/new_schema.json"])
def test_wheel_parity_rejects_source_runtime_files_missing_from_wheel(tmp_path, relative):
    package = tmp_path / "draftpaper_cli"
    source_only = package / relative
    source_only.parent.mkdir(parents=True)
    source_only.write_bytes(b"NEW = True\n" if relative.endswith(".py") else b"{}")
    (package / "module.py").write_bytes(b"CURRENT = True\n")
    wheel = tmp_path / "candidate.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("draftpaper_cli/module.py", b"CURRENT = True\n")
    with pytest.raises(ValueError, match="missing from wheel"):
        verify_wheel_install._wheel_source_parity(wheel, source_root=tmp_path)


@pytest.mark.parametrize("damage", ["removed", "changed", "duplicate", "unsafe", "empty"])
def test_wheel_parity_rejects_stale_or_ambiguous_runtime_entries(tmp_path, damage):
    package = tmp_path / "source/draftpaper_cli"
    package.mkdir(parents=True)
    (package / "module.py").write_bytes(b"CURRENT = True\n")
    wheel = tmp_path / "candidate.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        if damage != "empty":
            archive.writestr("draftpaper_cli/module.py", b"OLD = True\n" if damage == "changed" else b"CURRENT = True\n")
        if damage == "removed":
            archive.writestr("draftpaper_cli/obsolete.py", b"REMOVED = True\n")
        elif damage == "duplicate":
            with pytest.warns(UserWarning, match="Duplicate"):
                archive.writestr("draftpaper_cli/module.py", b"CURRENT = True\n")
        elif damage == "unsafe":
            archive.writestr("draftpaper_cli/../outside.py", b"OUTSIDE = True\n")
    with pytest.raises(ValueError, match="[Ww]heel"):
        verify_wheel_install._wheel_source_parity(wheel, source_root=package.parent)


def test_wheel_verifier_refuses_removed_modules_before_installing(tmp_path, monkeypatch):
    wheel = tmp_path / "candidate.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("draftpaper_cli/obsolete_for_contract_test.py", b"REMOVED = True\n")

    def forbidden(*args, **kwargs):
        raise AssertionError("Invalid wheel must be refused before environment or subprocess work")

    monkeypatch.setattr(verify_wheel_install.venv, "EnvBuilder", forbidden)
    monkeypatch.setattr(verify_wheel_install.subprocess, "run", forbidden)
    monkeypatch.setattr(verify_wheel_install.sys, "argv", ["verify_wheel_install", "--wheel", str(wheel)])
    with pytest.raises(SystemExit, match="absent from source"):
        verify_wheel_install.main()


@pytest.mark.parametrize("library", ["purelib", "platlib"])
def test_wheel_parity_rejects_runtime_relocation_aliases(tmp_path, library):
    package = tmp_path / "source/draftpaper_cli"
    package.mkdir(parents=True)
    (package / "module.py").write_bytes(b"CURRENT = True\n")
    wheel = tmp_path / "candidate.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("draftpaper_cli/module.py", b"CURRENT = True\n")
        archive.writestr(f"candidate.data/{library}/draftpaper_cli/module.py", b"STALE = True\n")
    with pytest.raises(ValueError, match="[Ww]heel"):
        verify_wheel_install._wheel_source_parity(wheel, source_root=package.parent)
