"""Verify that a built wheel preserves the source discipline-plugin registry."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import venv
from pathlib import Path, PurePosixPath
import zipfile

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


RESOURCE_PATTERNS = ("*.json", "*.csv", "*.md")
REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SOURCE_MODULE_ROOT = REPOSITORY_ROOT / "draftpaper_cli" / "discipline_modules"
SOURCE_CAPABILITY_PACK_ROOT = REPOSITORY_ROOT / "draftpaper_cli" / "capability_packs"
SOURCE_RELEASE_MANIFEST_PATH = REPOSITORY_ROOT / "draftpaper_cli" / "resources" / "release_manifest.json"
SOURCE_RELEASE_MANIFEST = json.loads(SOURCE_RELEASE_MANIFEST_PATH.read_text(encoding="utf-8"))
EXPECTED_ENTRY_COUNT = int(SOURCE_RELEASE_MANIFEST["plugin_count"])
EXPECTED_FIXTURE_COUNT = int(SOURCE_RELEASE_MANIFEST["fixture_count"])
EXPECTED_PACKAGE_VERSION = str(SOURCE_RELEASE_MANIFEST["package_version"])
EXPECTED_CLI_COMMANDS = tuple(SOURCE_RELEASE_MANIFEST["required_cli_commands"])
EXPECTED_RELEASE_FIXTURE_IDS = tuple(SOURCE_RELEASE_MANIFEST["release_fixture_ids"])
# Release regressions exercise the publication-render OCR gate. OCR remains an
# optional plotting dependency and is installed here explicitly so the core
# wheel verification does not make it a default runtime dependency.
RENDER_QA_REQUIREMENTS = ("rapidocr_onnxruntime>=1.2",)


def _expected_runtime_files(root: Path) -> set[str]:
    package = root / "draftpaper_cli"
    files = set(package.rglob("*.py"))
    config = root / "pyproject.toml"
    if not config.is_file():
        config = REPOSITORY_ROOT / "pyproject.toml"
    with config.open("rb") as handle:
        data = tomllib.load(handle)["tool"]["setuptools"]["package-data"]
    for name, patterns in data.items():
        parts = name.split(".")
        if parts[0] != "draftpaper_cli":
            continue
        directory = root.joinpath(*parts)
        for pattern in patterns:
            files.update(directory.glob(pattern))
    return {path.relative_to(root).as_posix() for path in files if path.is_file()
            and not any(part.startswith(".") or part == "__pycache__" for part in path.relative_to(root).parts)}


def _wheel_source_parity(wheel: Path, *, source_root: Path = REPOSITORY_ROOT) -> dict[str, object]:
    """Reject stale build-cache modules before installing a candidate wheel."""
    root = source_root.resolve()
    seen: set[str] = set()
    issues: list[str] = []

    def digest(handle) -> bytes:
        value = hashlib.sha256()
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
        return value.digest()

    with zipfile.ZipFile(wheel) as archive:
        for entry in archive.infolist():
            if entry.is_dir():
                continue
            relative = PurePosixPath(entry.filename)
            if relative.is_absolute() or ".." in relative.parts or "\\" in entry.filename or ":" in entry.filename:
                issues.append(f"unsafe path: {entry.filename}")
                continue
            parts = relative.parts
            if len(parts) >= 3 and parts[0].endswith(".data") and parts[1] in {"purelib", "platlib"} and parts[2] == "draftpaper_cli":
                issues.append(f"noncanonical runtime placement: {entry.filename}")
                continue
            if not entry.filename.startswith("draftpaper_cli/"):
                continue
            if entry.filename in seen:
                issues.append(f"duplicate entry: {entry.filename}")
                continue
            seen.add(entry.filename)
            source = root.joinpath(*relative.parts).resolve()
            if not source.is_relative_to(root) or not source.is_file():
                issues.append(f"absent from source: {entry.filename}")
                continue
            with source.open("rb") as original, archive.open(entry) as packaged:
                if digest(original) != digest(packaged):
                    issues.append(f"content differs: {entry.filename}")
    if not seen:
        issues.append("no runtime package files")
    issues.extend(f"missing from wheel: {name}" for name in sorted(_expected_runtime_files(root) - seen))
    if issues:
        raise ValueError("Wheel/source parity failed: " + "; ".join(issues))
    return {"status": "passed", "package_file_count": len(seen)}


def _normalised_sha256(value: bytes) -> str:
    """Hash text resources independent of CRLF/LF packaging differences."""

    return hashlib.sha256(value.replace(b"\r\n", b"\n").replace(b"\r", b"\n")).hexdigest()


def _resource_counts(root: Path) -> dict[str, int]:
    return {pattern: len(list(root.rglob(pattern))) for pattern in RESOURCE_PATTERNS}


def _paper_fetch_import_smoke(source_root: Path, *, python: str | None = None) -> bool:
    """Import the vendored CLI through the same top-level package path as the adapter."""

    environment = dict(os.environ)
    existing_path = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = str(source_root) + (
        os.pathsep + existing_path if existing_path else ""
    )
    try:
        completed = subprocess.run(
            [python or sys.executable, "-c", "from paper_fetch import cli; assert callable(cli.main)"],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def _source_registry_summary() -> dict[str, object]:
    """Inspect checkout resources without importing the source package.

    The wheel check intentionally runs before installing project dependencies.
    Importing ``draftpaper_cli`` here would resolve the checkout package and turn
    this resource check into an accidental editable-environment check.
    """

    manifests = sorted(SOURCE_MODULE_ROOT.glob("*/*/*/manifest.json"))
    fixture_count = sum(
        1
        for manifest in manifests
        for path in manifest.parent.iterdir()
        if path.is_file() and path.name.startswith("fixture")
    )
    pyproject = (REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    version_match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, flags=re.MULTILINE)
    skill = REPOSITORY_ROOT / "draftpaper_cli" / "resources" / "draftpaper_workflow" / "SKILL.md"
    skill_contract = skill.with_name("contract.json")
    skill_text = skill.read_text(encoding="utf-8")
    skill_version = re.search(r"^version:\s*(\S+)", skill_text, flags=re.MULTILINE)
    contract_payload = json.loads(skill_contract.read_text(encoding="utf-8"))
    vendored_source = REPOSITORY_ROOT / "draftpaper_cli" / "_vendor" / "paper_fetch_skill"
    astronomy_semantics = SOURCE_MODULE_ROOT / "astronomy" / "semantics.py"
    return {
        "package_version": version_match.group(1) if version_match else None,
        "workflow_skill_version": skill_version.group(1) if skill_version else None,
        "workflow_skill_sha256": _normalised_sha256(skill.read_bytes()),
        "workflow_contract_version": contract_payload.get("skill_version"),
        "workflow_contract_sha256": _normalised_sha256(skill_contract.read_bytes()),
        "cli_help_commands": list(EXPECTED_CLI_COMMANDS),
        "entry_count": len(manifests),
        "fixture_count": fixture_count,
        "resource_counts": _resource_counts(SOURCE_MODULE_ROOT),
        "capability_pack_count": len(list(SOURCE_CAPABILITY_PACK_ROOT.glob("*/manifest.json"))),
        "vendored_paper_fetch_present": (vendored_source / "paper_fetch").is_dir(),
        "vendored_paper_fetch_imported": _paper_fetch_import_smoke(vendored_source),
        "astronomy_semantics_present": astronomy_semantics.is_file(),
        "third_party_provenance_status": "passed",
        "third_party_source_count": len(json.loads((REPOSITORY_ROOT / "third_party" / "registry.json").read_text(encoding="utf-8"))["sources"]),
        "release_manifest": SOURCE_RELEASE_MANIFEST,
    }


def _release_regressions_passed(report: dict[str, object]) -> bool:
    release = report.get("release_regressions") or {}
    fixture_ids = tuple(release.get("domain_fixture_ids") or ())
    adversarial_checks = release.get("adversarial_checks") or {}
    return (
        release.get("status") == "passed"
        and fixture_ids == EXPECTED_RELEASE_FIXTURE_IDS
        and bool(adversarial_checks)
        and all(adversarial_checks.values())
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--wheel-dir", type=Path)
    args = parser.parse_args()

    wheels = [args.wheel] if args.wheel else sorted((args.wheel_dir or Path("dist")).glob("draftpaper_cli-*.whl"))
    if not wheels or wheels[-1] is None or not wheels[-1].is_file():
        raise SystemExit("No draftpaper-cli wheel was found.")
    wheel = wheels[-1].resolve()
    try:
        source_parity = _wheel_source_parity(wheel)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    source_summary = _source_registry_summary()

    if source_summary["entry_count"] != EXPECTED_ENTRY_COUNT or source_summary["fixture_count"] != EXPECTED_FIXTURE_COUNT:
        raise SystemExit(
            f"Source registry contract changed: expected {EXPECTED_ENTRY_COUNT}/{EXPECTED_FIXTURE_COUNT}, "
            f"got {source_summary['entry_count']}/{source_summary['fixture_count']}."
        )

    with tempfile.TemporaryDirectory(prefix="draftpaper-wheel-") as temp:
        temp_root = Path(temp)
        environment = temp_root / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        subprocess.run(
            [str(python), "-m", "pip", "install", f"{wheel}[fulltext]"],
            check=True,
        )
        subprocess.run(
            [str(python), "-m", "pip", "install", *RENDER_QA_REQUIREMENTS],
            check=True,
        )
        probe = """
import json
import os
import subprocess
import sys
from unittest.mock import patch
from pathlib import Path
from hashlib import sha256
from importlib.metadata import version
from importlib.resources import files
from draftpaper_cli.capability_packs import discover_capability_packs
from draftpaper_cli.discipline_modules.astronomy.semantics import DATA_ROLE_ALIASES, TERMINOLOGY_ZH_CN
from draftpaper_cli.paper_fetch_adapter import resolve_paper_fetch_command
from draftpaper_cli.template_registry import discover_template_registry
from draftpaper_cli.third_party_provenance import validate_third_party_provenance
r = discover_template_registry()
root = Path(r['root'])
with patch('draftpaper_cli.paper_fetch_adapter.shutil.which', return_value=None):
    command, env, runtime_source = resolve_paper_fetch_command()
paper_fetch_import = False
if runtime_source == 'vendored' and command and env.get('PYTHONPATH'):
    child_env = os.environ.copy()
    existing_path = child_env.get('PYTHONPATH')
    child_env['PYTHONPATH'] = env['PYTHONPATH'] + (os.pathsep + existing_path if existing_path else '')
    child = subprocess.run(
        [sys.executable, '-c', 'from paper_fetch import cli; assert callable(cli.main)'],
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    paper_fetch_import = child.returncode == 0
provenance = validate_third_party_provenance()
skill = files('draftpaper_cli').joinpath('resources/draftpaper_workflow/SKILL.md')
skill_contract = files('draftpaper_cli').joinpath('resources/draftpaper_workflow/contract.json')
release_manifest = files('draftpaper_cli').joinpath('resources/release_manifest.json')
skill_bytes = skill.read_bytes()
contract_bytes = skill_contract.read_bytes()
contract_payload = json.loads(contract_bytes.decode('utf-8'))
release_payload = json.loads(release_manifest.read_text(encoding='utf-8'))
skill_text = skill_bytes.decode('utf-8')
skill_version = next((line.split(':', 1)[1].strip() for line in skill_text.splitlines() if line.startswith('version:')), None)
print(json.dumps({
    'package_version': version('draftpaper-cli'),
    'workflow_skill_version': skill_version,
    'workflow_skill_sha256': sha256(skill_bytes.replace(b'\\r\\n', b'\\n').replace(b'\\r', b'\\n')).hexdigest(),
    'workflow_contract_version': contract_payload.get('skill_version'),
    'workflow_contract_sha256': sha256(contract_bytes.replace(b'\\r\\n', b'\\n').replace(b'\\r', b'\\n')).hexdigest(),
    'entry_count': r['entry_count'],
    'fixture_count': sum(len(e.get('fixtures') or []) for e in r['entries']),
    'resource_counts': {p: len(list(root.rglob(p))) for p in ('*.json', '*.csv', '*.md')},
    'capability_pack_count': len(discover_capability_packs()),
    'vendored_paper_fetch_present': (
        runtime_source == 'vendored'
        and bool(command)
        and '_vendor' in env.get('PYTHONPATH', '')
        and (Path(env['PYTHONPATH']) / 'paper_fetch' / 'cli.py').is_file()
    ),
    'vendored_paper_fetch_imported': paper_fetch_import,
    'astronomy_semantics_present': (
        DATA_ROLE_ALIASES.get('section25_formal_event_manifest') == 'formal_event_manifest'
        and TERMINOLOGY_ZH_CN.get('physical_spectrum_branch') == '物理能谱分支'
    ),
    'third_party_provenance_status': provenance['status'],
    'third_party_source_count': provenance['source_count'],
    'release_manifest': release_payload,
}))
"""
        completed = subprocess.run(
            [str(python), "-c", probe],
            check=True,
            cwd=temp_root,
            capture_output=True,
            text=True,
        )
        installed_summary = json.loads(completed.stdout.strip().splitlines()[-1])
        cli_help = subprocess.run(
            [str(python), "-m", "draftpaper_cli.cli", "--help"],
            check=True,
            cwd=temp_root,
            capture_output=True,
            text=True,
        ).stdout
        installed_summary["cli_help_commands"] = [
            command for command in EXPECTED_CLI_COMMANDS if command in cli_help
        ]
        regression_root = temp_root / "release-regressions"
        release_completed = subprocess.run(
            [str(python), "-m", "draftpaper_cli.release_regression", "--output", str(regression_root)],
            check=True,
            cwd=temp_root,
            capture_output=True,
            text=True,
        )
        release_report = json.loads(release_completed.stdout)

    report = {
        "wheel": str(wheel),
        "source_parity": source_parity,
        "source": source_summary,
        "installed": installed_summary,
        "matched": source_summary == installed_summary,
        "release_regressions": {
            "status": release_report.get("status"),
            "domain_fixture_ids": [item.get("fixture_id") for item in release_report.get("domain_regressions") or []],
            "adversarial_checks": (release_report.get("adversarial_regressions") or {}).get("checks") or {},
        },
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    release_passed = _release_regressions_passed(report)
    version_passed = installed_summary.get("package_version") == EXPECTED_PACKAGE_VERSION
    return 0 if report["matched"] and release_passed and version_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
