"""Collect installed-Core cold-start evidence without certifying unread papers."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import signal
import subprocess
import time
from typing import Any
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname
from uuid import uuid4
from zipfile import ZipFile


MAX_JSON_BYTES = 128 * 1024
MAX_LOG_BYTES = 4 * 1024 * 1024
MAX_PACKAGE_BYTES = 256 * 1024 * 1024
LEARN_DISTRIBUTIONS = {"draftpaper-learn", "draftpaper-guidance-runtime"}
PROBE = r"""
import importlib.metadata as md
from importlib.util import find_spec
import json
import sys
import sysconfig
import draftpaper_cli
dist = md.distribution("draftpaper-cli")
origin = dist.read_text("direct_url.json")
print(json.dumps({
    "executable": sys.executable, "prefix": sys.prefix, "base_prefix": sys.base_prefix,
    "purelib": sysconfig.get_path("purelib"), "module": draftpaper_cli.__file__,
    "distribution_module": str(dist.locate_file("draftpaper_cli/__init__.py")),
    "version": dist.version, "direct_url": json.loads(origin) if origin else {},
    "installed_distributions": sorted(d.metadata.get("Name", "") for d in md.distributions()),
    "learn_importable": any(find_spec(name) is not None for name in (
        "draftpaper_learn", "draftpaper_guidance_runtime",
    )),
}))
"""


def _local_path(path: str | Path) -> Path:
    if str(path).startswith(("//", "\\\\")) or "\0" in str(path):
        raise ValueError("QA requires local paths; UNC access is not allowed")
    return Path(path)


def _digest(path: Path) -> str:
    with path.open("rb") as handle:
        return _stream_digest(handle)


def _stream_digest(handle) -> str:
    digest = hashlib.sha256()
    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _json(path: Path, *, limit: int = MAX_JSON_BYTES) -> Any:
    return json.loads(_bytes(path, limit=limit).decode("utf-8-sig"))


def _bytes(path: Path, *, limit: int = MAX_JSON_BYTES) -> bytes:
    with _local_path(path).open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"JSON exceeds the {limit}-byte QA budget: {path.name}")
    return data


def _write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def validate_installation(probe: dict[str, Any], *, core_python: Path) -> dict[str, Any]:
    """Require actual non-editable wheel bytes in the chosen isolated environment."""
    executable, prefix, base_prefix, site, module, distribution_module = (
        _local_path(str(probe.get(name) or "")).resolve()
        for name in ("executable", "prefix", "base_prefix", "purelib", "module", "distribution_module")
    )
    if (executable != core_python.resolve() or prefix == base_prefix or not executable.is_relative_to(prefix)
            or not site.is_relative_to(prefix) or module != distribution_module
            or module != site / "draftpaper_cli" / "__init__.py" or not module.is_file()):
        raise ValueError("Core must come from the selected isolated installation, not a source checkout")
    distributions = probe.get("installed_distributions")
    if (probe.get("learn_importable") is not False or not isinstance(distributions, list)
            or any(re.sub(r"[-_.]+", "-", str(name)).casefold() in LEARN_DISTRIBUTIONS for name in distributions)):
        raise ValueError("Cold-start Core-only installation must verify no Learn distribution or importable runtime")
    origin = probe.get("direct_url")
    if not isinstance(origin, dict) or (origin.get("dir_info") or {}).get("editable"):
        raise ValueError("A non-editable installed wheel is required")
    url = urlsplit(str(origin.get("url") or ""))
    decoded_path = unquote(url.path)
    if (url.scheme != "file" or url.netloc or url.query or url.fragment
            or decoded_path.startswith("//") or "\\" in decoded_path):
        raise ValueError("Keep the local wheel used for the current isolated installation")
    wheel = _local_path(url2pathname(decoded_path))
    archive_info = origin.get("archive_info") or {}
    expected = (archive_info.get("hashes") or {}).get("sha256")
    if (wheel.suffix != ".whl" or not wheel.is_file() or not isinstance(expected, str)
            or not re.fullmatch(r"[0-9a-fA-F]{64}", expected) or _digest(wheel) != expected.casefold()):
        raise ValueError("Installed wheel is missing or its archive hash changed")
    seen: set[str] = set()
    byte_count = 0
    with ZipFile(wheel) as archive:
        for entry in archive.infolist():
            relative = PurePosixPath(entry.filename)
            if (relative.is_absolute() or ".." in relative.parts or ":" in entry.filename or "\\" in entry.filename):
                raise ValueError("Unsafe path in installed wheel")
            if entry.is_dir() or not entry.filename.startswith("draftpaper_cli/"):
                continue
            byte_count += entry.file_size
            if entry.filename in seen or len(seen) >= 10_000 or byte_count > MAX_PACKAGE_BYTES:
                raise ValueError("Duplicate or excessive installed package data")
            seen.add(entry.filename)
            target = site.joinpath(*relative.parts).resolve()
            if not target.is_relative_to(site / "draftpaper_cli") or not target.is_file():
                raise ValueError("Installed package file missing or escaped the environment")
            with archive.open(entry) as packaged, target.open("rb") as installed:
                if _stream_digest(packaged) != _stream_digest(installed):
                    raise ValueError(f"Installed package content differs: {entry.filename}")
    if not seen:
        raise ValueError("Wheel has no Core runtime files")
    inspected = 0
    for directory, subdirectories, files in os.walk(module.parent, followlinks=False):
        if any((Path(directory) / name).is_symlink() for name in [*subdirectories, *files]):
            raise ValueError("Installed package contains an extra symlink")
        subdirectories[:] = [name for name in subdirectories if name != "__pycache__"]
        inspected += 1 + len(files)
        if inspected > 20_000:
            raise ValueError("Installed package inspection budget exceeded")
        for filename in files:
            relative = (Path(directory) / filename).relative_to(site).as_posix()
            if relative not in seen:
                raise ValueError(f"Installed package has an obsolete extra file not in the wheel: {relative}")
    return {
        "status": "passed", "package_file_count": len(seen), "wheel": str(wheel.resolve()),
        "wheel_sha256": expected.casefold(), "python": str(executable), "import_path": str(module),
        "package_version": probe.get("version"), "core_only": True,
        "installed_distributions": distributions, "learn_importable": False,
    }


def validate_empty_project(project: Path, *, project_id: str, forbidden_ids: list[str] | None = None) -> dict[str, Any]:
    metadata = _json(project / "project.json")
    if not isinstance(metadata, dict) or not project_id or metadata.get("project_id") != project_id:
        raise ValueError("Created project identity does not match the CLI receipt")
    if project_id in (forbidden_ids or []):
        raise ValueError("The new project reused a previous project ID")
    references = project / "references"
    entries = list(references.iterdir())
    if (len(entries) != 1 or entries[0].name != "stage_manifest.json"
            or entries[0].is_symlink() or not entries[0].is_file()):
        raise ValueError("Cold-start references are not empty; unexpected reference materials")
    stage = _json(entries[0])
    if not isinstance(stage, dict) or stage.get("project_id") != project_id:
        raise ValueError("Reference scaffold belongs to another project")
    return {
        "status": "empty", "project_id": project_id, "project_path": str(project.resolve()),
        "reference_files": ["stage_manifest.json"], "stage_manifest_sha256": _digest(entries[0]),
    }


def create_workspace(path: Path) -> Path:
    path = _local_path(path)
    if path.exists() or path.is_symlink():
        raise ValueError("Use a new workspace; the selected workspace already exists")
    if any(parent.is_symlink() for parent in path.parents):
        raise ValueError("QA workspace must not traverse symlinks")
    path.mkdir(parents=True, exist_ok=False)
    return path.resolve()


def new_report(run_id: str, *, network_mode: str) -> dict[str, Any]:
    if network_mode not in {"offline", "online"}:
        raise ValueError("Unknown QA execution mode")
    return {
        "schema_version": "dpl.fresh_literature_qa.v1", "run_id": run_id, "network_mode": network_mode,
        "status": "partial", "reading_complete": False,
        "steps": {f"F{i}": {"status": "not_run"} for i in range(10)},
        "commands": [],
        "counts": {"cli_commands": 0, "online_cli_commands": 0, "network_requests": None,
                   "model_calls_by_tool": 0, "tokens": None, "cost": None},
    }


def finish_report(report: dict[str, Any]) -> None:
    discovery = report["steps"]["F2"]
    if discovery["status"] == "passed" and discovery.get("quality_status") != "passed":
        discovery["execution_status"] = "partial" if discovery.get("partial_provider_failure") is True else "passed"
        discovery["status"] = "partial"
    statuses = {step["status"] for step in report["steps"].values()}
    report["status"] = "failed" if "failed" in statuses else "blocked_external" if "blocked_external" in statuses else "partial"
    # This collector does not judge scientific reading, translations or visual acceptance.
    report["reading_complete"] = False


def _command(
    python: Path, arguments: list[str], *, workspace: Path, report: dict[str, Any], label: str, timeout: int = 90,
    json_output: bool = True,
) -> dict[str, Any]:
    stdout, stderr = workspace / f"{label}.stdout.json", workspace / f"{label}.stderr.txt"
    command = [str(python), "-I", *arguments]
    environment = {**os.environ, "PYTHONUTF8": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    started = time.monotonic()
    timed_out = False
    cleanup_error: str | None = None
    options: dict[str, Any] = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.BELOW_NORMAL_PRIORITY_CLASS}
                               if os.name == "nt" else {"start_new_session": True})
    with stdout.open("wb") as out, stderr.open("wb") as err:
        process = subprocess.Popen(command, cwd=workspace, env=environment, stdout=out, stderr=err, **options)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            try:
                if os.name == "nt":
                    cleanup = subprocess.run(
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=20, check=False,
                    )
                    if cleanup.returncode:
                        raise OSError("Owned process tree termination returned nonzero")
                else:
                    os.killpg(process.pid, signal.SIGKILL)
            except (OSError, subprocess.SubprocessError) as exc:
                cleanup_error = f"{type(exc).__name__}: process-tree cleanup unverified"
            try:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=30)
            except (OSError, subprocess.SubprocessError) as exc:
                cleanup_error = f"{type(exc).__name__}: owned PID {process.pid} termination unverified"
    record = {
        "label": label, "argv": command, "pid": process.pid, "exit_code": process.returncode,
        "elapsed_seconds": round(time.monotonic() - started, 3), "timed_out": timed_out, "cleanup_error": cleanup_error,
        "stdout": str(stdout), "stderr": str(stderr),
    }
    report["commands"].append(record)
    report["counts"]["cli_commands"] += int(arguments[:2] == ["-m", "draftpaper_cli.cli"])
    print(json.dumps({"command": label, "exit_code": process.returncode, "timed_out": timed_out}), flush=True)
    if timed_out or process.returncode:
        raise ValueError(f"{label} failed; inspect its bounded command receipt before retrying")
    return _json(stdout, limit=MAX_LOG_BYTES) if json_output else {}


def run(*, core_python: Path, research_spec: Path, workspace: Path, network_mode: str = "offline") -> dict[str, Any]:
    research_spec, core_python, workspace = (_local_path(path) for path in (research_spec, core_python, workspace))
    spec_bytes = _bytes(research_spec)
    spec = json.loads(spec_bytes.decode("utf-8-sig"))
    required = {"idea", "field", "query_plan", "query_plan_sha256", "forbidden_project_ids"}
    if not isinstance(spec, dict) or set(spec) != required:
        raise ValueError("QA spec requires only public idea, field, query_plan, query_plan_sha256 and forbidden_project_ids")
    if any(not isinstance(spec[key], str) or not spec[key].strip() or len(spec[key]) > 400 for key in ("idea", "field")):
        raise ValueError("Provide a short public research idea and field")
    forbidden = spec["forbidden_project_ids"]
    if not isinstance(forbidden, list) or not all(
        isinstance(value, str) and re.fullmatch(r"(?:[0-9a-f]{8}|[0-9a-f]{32})", value)
        for value in forbidden
    ):
        raise ValueError("forbidden_project_ids must list prior Core project IDs")
    if not isinstance(spec["query_plan"], str) or not isinstance(spec["query_plan_sha256"], str):
        raise ValueError("Public query plan needs a relative filename and SHA-256")
    supplied = Path(spec["query_plan"])
    if (str(supplied).startswith(("//", "\\\\")) or supplied.is_absolute() or supplied.drive
            or ":" in str(supplied) or ".." in supplied.parts):
        raise ValueError("Public query plan must use a local relative path")
    source_root = research_spec.resolve().parent
    candidate_path = source_root / supplied
    query_path = candidate_path.resolve()
    if (not query_path.is_relative_to(source_root)
            or any(part.is_symlink() for part in (candidate_path, *candidate_path.parents) if part.is_relative_to(source_root))
            or not query_path.is_file()):
        raise ValueError("The frozen public query plan is missing or changed")
    query_bytes = _bytes(query_path, limit=64 * 1024)
    query_hash = hashlib.sha256(query_bytes).hexdigest()
    if query_hash != spec["query_plan_sha256"].casefold():
        raise ValueError("The frozen public query plan is missing or changed")
    json.loads(query_bytes.decode("utf-8-sig"))
    python = core_python.resolve()
    if not python.is_file():
        raise ValueError("The selected Core Python executable is missing")
    report = new_report(uuid4().hex[:12], network_mode=network_mode)
    root = create_workspace(workspace)
    report["inputs"] = {"spec_sha256": hashlib.sha256(spec_bytes).hexdigest(), "query_sha256": query_hash,
                        "collector_sha256": _digest(Path(__file__))}
    phase = "F0"
    try:
        probe = _command(python, ["-c", PROBE], workspace=root, report=report, label="environment")
        report["environment"] = validate_installation(probe, core_python=python)
        _command(python, ["-m", "pip", "check"], workspace=root, report=report, label="dependencies", json_output=False)
        create = _command(python, [
            "-m", "draftpaper_cli.cli", "create-project", "--root", str(root / "projects"),
            "--allow-external-project-root", "--idea", f"{spec['idea']} [QA {report['run_id']}]",
            "--field", spec["field"],
        ], workspace=root, report=report, label="create")
        project = Path(str(create["project_path"])).resolve()
        if not project.is_relative_to(root / "projects") or project == root / "projects":
            raise ValueError("CLI created a project outside the new QA workspace")
        report["empty_project"] = validate_empty_project(project, project_id=create["project_id"], forbidden_ids=forbidden)
        for label in ("session-preflight", "status", "verify-next-action"):
            result = _command(python, ["-m", "draftpaper_cli.cli", label, "--project", str(project)],
                              workspace=root, report=report, label=label)
            if label == "session-preflight" and result.get("status") not in {"passed", "initialized"}:
                raise ValueError("Current installed runtime did not pass session preflight")
        report["steps"]["F0"] = {"status": "passed", "project": str(project), "project_id": create["project_id"]}
        if network_mode == "online":
            phase = "F2"
            qa = project / "qa"
            qa.mkdir()
            (qa / "research_queries.json").write_bytes(query_bytes)
            report["counts"]["online_cli_commands"] += 1
            _command(python, [
                "-m", "draftpaper_cli.cli", "search-literature", "--project", str(project), "--include-online",
                "--research-query-plan", "qa/research_queries.json", "--limit", "30", "--fetch-policy", "resolve_only",
                "--no-code-source-enrichment",
            ], workspace=root, report=report, label="discovery", timeout=600)
            provider = _json(project / "references/literature_provider_report.json", limit=MAX_LOG_BYTES)
            external = {"timeout", "auth_required", "credential_missing", "rate_limited", "provider_error", "degraded"}
            report["steps"]["F2"] = {
                "status": "blocked_external" if provider.get("status") in external else "passed",
                "provider_status": provider.get("status"), "quality_status": "not_evaluated",
                "partial_provider_failure": provider.get("partial_provider_failure") is True,
                "provider_report_sha256": _digest(project / "references/literature_provider_report.json"),
                "topic_discovery_work_count": provider.get("topic_discovery_work_count"),
            }
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        report["steps"][phase] = {"status": "failed", "reason": str(exc)}
    finally:
        finish_report(report)
        _write(root / "environment_and_discovery.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core-python", required=True, type=Path)
    parser.add_argument("--research-spec", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--network-mode", choices=("offline", "online"), default="offline")
    args = parser.parse_args(argv)
    try:
        result = run(**vars(args))
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "failed", "reason": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
