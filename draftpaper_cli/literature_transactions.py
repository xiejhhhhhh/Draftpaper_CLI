"""Serialized, recoverable commits of managed literature projections only."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from contextlib import contextmanager
from functools import partial, wraps
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4
from collections.abc import Callable

from .state_kernel import atomic_write_bytes, atomic_write_json, file_lock


COMMIT_PATH = "references/literature_commit.json"
JOURNAL_PATH = ".draftpaper/literature_transaction.json"
_LOCAL = threading.local()


def _root(project: str | Path) -> Path:
    path = Path(project).expanduser().resolve()
    return path.parent if path.name == "project.json" else path


def _active() -> set[str]:
    if not hasattr(_LOCAL, "roots"):
        _LOCAL.roots = set()
    return _LOCAL.roots


def _fixed_outputs() -> set[str]:
    from .literature_reading_plan import READING_BATCH_PATH
    from .references import REFERENCE_OUTPUTS

    return {
        *REFERENCE_OUTPUTS, COMMIT_PATH, "references/stage_manifest.json", "references/unresolved_document_bindings.json",
        "references/literature_teaching_corpus_manifest.json", "references/literature_merge_receipt.json",
        "references/literature_migration_preview.json", "references/literature_migration_receipt.json",
        "references/literature_material_merge_preview.json",
        "references/review/translations.json",
        "references/review/recovered_reading.json",
        READING_BATCH_PATH,
        "references/reference_usage_plan.json", "references/active_literature.json",
        "references/literature_admission_packet.json", "references/literature_admission_packet.zh-CN.md",
        "references/literature_admission_receipt.json", "references/literature_confirmation_receipt.json",
        "references/literature_coverage.json", "references/literature_coverage.md",
    }


def _safe_managed_path(root: Path, relative: str) -> Path:
    path = root / relative
    detail = Path(relative)
    state_output = relative in {"project.json", "project.yaml", "citation_audit/stale_marker.json"} or bool(
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*/stage_manifest\.json", relative)
    )
    allowed = state_output or relative in _fixed_outputs() or (
        detail.parent.as_posix() == "references/literature_summaries" and detail.suffix == ".html"
    )
    references = (root / "references").resolve()
    boundary = root if state_output else references
    if not allowed or not references.is_relative_to(root) or not path.resolve().is_relative_to(boundary) or path.is_symlink():
        raise ValueError("Unsafe literature transaction output path")
    return path


def _outputs(root: Path) -> list[str]:
    from .project_state import load_project

    names = _fixed_outputs()
    names.update({"project.json", "project.yaml"})
    names.update(f"{stage}/stage_manifest.json" for stage in load_project(root).stage_names)
    names.update(path.relative_to(root).as_posix() for path in (root / "references/literature_summaries").glob("*.html"))
    return sorted(names)


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def _read(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError("Invalid literature transaction state; recovery is required") from exc
    if not isinstance(value, dict):
        raise ValueError("Invalid literature transaction state")
    return value


def committed_literature_artifact_hashes(root: Path) -> dict[str, str]:
    """Return prior ownership digests even while the next bundle is staged."""
    path = root / COMMIT_PATH
    if path.is_symlink():
        raise ValueError("Unsafe literature commit path")
    if not path.is_file():
        return {}
    commit = _read(path)
    if commit.get("schema_version") != "dpl.literature_commit.v1" or commit.get("status") != "complete" or not isinstance(commit.get("artifacts"), list):
        raise ValueError("Incompatible literature commit contract")
    return {entry["path"]: entry["sha256"] for entry in commit["artifacts"]
            if isinstance(entry, dict) and isinstance(entry.get("path"), str) and isinstance(entry.get("sha256"), str)}


def _journal(root: Path) -> dict[str, Any]:
    value = _read(root / JOURNAL_PATH)
    if value.get("schema_version") != "dpl.literature_transaction.v1" or value.get("status") not in {"applying", "committed", "rolled_back"}:
        raise ValueError("Incompatible literature recovery contract")
    if not re.fullmatch(r"[a-f0-9]{32}", str(value.get("transaction_id") or "")) or not isinstance(value.get("outputs"), list):
        raise ValueError("Invalid literature recovery contract")
    return value


def _backup_dir(root: Path, transaction_id: str) -> Path:
    path = root / ".draftpaper/literature-transactions" / transaction_id
    if not path.resolve().is_relative_to(root) or path.is_symlink():
        raise ValueError("Unsafe literature recovery directory")
    return path


@contextmanager
def literature_read_lock(project: str | Path) -> Iterator[Path]:
    root = _root(project)
    if str(root) in _active():
        yield root
    else:
        # Project-state writers already use the root lock. Keep this order
        # everywhere so their nested updates cannot race or deadlock recovery.
        with file_lock(root):
            with file_lock(root / ".draftpaper/literature-writer"):
                yield root


def _restore(root: Path, journal: dict[str, Any]) -> None:
    transaction_id = str(journal.get("transaction_id") or "")
    if not re.fullmatch(r"[a-f0-9]{32}", transaction_id) or not isinstance(journal.get("outputs"), list):
        raise ValueError("Invalid literature recovery journal")
    backups = _backup_dir(root, transaction_id)
    validated = []
    for index, entry in enumerate(journal["outputs"]):
        if not isinstance(entry, dict):
            raise ValueError("Invalid literature recovery output")
        path = _safe_managed_path(root, str(entry.get("path") or ""))
        backup = backups / f"{index}.bak"
        if entry.get("existed") and (not backup.is_file() or backup.is_symlink() or _sha(backup) != entry.get("sha256")):
            raise ValueError("Literature recovery backup integrity check failed")
        validated.append((path, backup, bool(entry.get("existed"))))

    def restore(path: Path, backup: Path, existed: bool) -> None:
        if existed:
            atomic_write_bytes(path, backup.read_bytes())
        elif path.is_file():
            path.unlink()

    affected = journal.get("review_redaction_works", [])
    if not isinstance(affected, list) or any(not isinstance(work, str) or not work for work in affected):
        raise ValueError("Invalid review redaction recovery scope")
    if not affected:
        for path, backup, existed in validated:
            restore(path, backup, existed)
        return
    # Restore the authority before deciding whether the backed-up displays
    # can be put back. A previously committed revocation survives rollback.
    from .literature_review_html import review_redaction_overrides, review_rollback_display

    display = {}
    for path, backup, existed in validated:
        relative = path.relative_to(root).as_posix()
        if existed and review_rollback_display(relative):
            display[relative] = (path, backup)
        else:
            restore(path, backup, existed)
    overrides = review_redaction_overrides(root, {relative: pair[1] for relative, pair in display.items()}, set(affected))
    for relative, (path, backup) in display.items():
        if relative in overrides:
            atomic_write_bytes(path, overrides[relative])
        else:
            restore(path, backup, True)
    if overrides:
        _publish(root, transaction_id, outcome="rolled_back")


def _recover(root: Path) -> None:
    journal_path = root / JOURNAL_PATH
    if not journal_path.is_file():
        return
    journal = _journal(root)
    if journal.get("status") != "applying":
        _cleanup_backups(root, journal)
        return
    commit_path = root / COMMIT_PATH
    commit = _read(commit_path) if commit_path.is_file() else {}
    if commit.get("commit_id") == journal.get("transaction_id") and commit.get("status") == "complete":
        outcome = "rolled_back" if commit.get("outcome") == "rolled_back" else "committed"
        _finish(root, journal, outcome)
        return
    _restore(root, journal)
    _finish(root, journal, "rolled_back")


def _cleanup_backups(root: Path, journal: dict[str, Any]) -> bool:
    directory = _backup_dir(root, str(journal["transaction_id"]))
    if not directory.exists():
        return True
    try:
        for index in range(len(journal["outputs"])):
            (directory / f"{index}.bak").unlink(missing_ok=True)
        directory.rmdir()
    except OSError:
        return False
    return True


def _finish(root: Path, journal: dict[str, Any], status: str) -> None:
    completed = {**journal, "status": status, "backup_cleanup": "pending"}
    # A terminal journal must be durable before its recovery data is removed.
    atomic_write_json(root / JOURNAL_PATH, completed)
    if _cleanup_backups(root, journal):
        try:
            atomic_write_json(root / JOURNAL_PATH, {**completed, "backup_cleanup": "complete"})
        except OSError:
            pass  # Cleanup can be rechecked; the terminal state is already durable.


def _publish(root: Path, transaction_id: str, *, outcome: str = "committed") -> None:
    from .references import _literature_output_paths, _write_literature_output_manifest

    manifest_path = root / "references/literature_output_manifest.json"
    snapshot_path = root / "references/literature_snapshot.json"
    if manifest_path.is_file() and snapshot_path.is_file():
        manifest = _read(manifest_path)
        actual = {path.relative_to(root).as_posix(): _sha(path) for path in _literature_output_paths(root / "references")}
        recorded = {entry["path"]: entry.get("sha256") for entry in manifest.get("artifacts") or [] if isinstance(entry, dict) and "path" in entry}
        sources = root / "references/literature_source_registry.json"
        if recorded != actual or manifest.get("source_registry_sha256") != (_sha(sources) if sources.is_file() else None):
            _write_literature_output_manifest(root / "references", str(_read(snapshot_path).get("snapshot_hash") or ""))
    artifacts = [
        {"path": relative, "sha256": _sha(_safe_managed_path(root, relative))}
        for relative in _outputs(root)
        if relative.startswith("references/") and relative != COMMIT_PATH
        and not relative.endswith("/stage_manifest.json") and (root / relative).is_file()
    ]
    atomic_write_json(root / COMMIT_PATH, {
        "schema_version": "dpl.literature_commit.v1",
        "commit_id": transaction_id,
        "status": "complete",
        "outcome": outcome,
        "artifacts": artifacts,
    })


def register_literature_outputs(project: str | Path, outputs: tuple[str, ...]) -> None:
    """Enroll exact late-discovered paths before a renderer writes them."""
    root = _root(project)
    key = str(root)
    if key not in _active():
        return  # Standalone legacy rendering has no managed transaction.
    journal = _LOCAL.journals[key]
    known = {entry["path"] for entry in journal["outputs"]}
    entries = []
    backup_dir = _backup_dir(root, journal["transaction_id"])
    for relative in sorted(set(outputs) - known):
        path = _safe_managed_path(root, relative)
        existed = path.is_file()
        entries.append({"path": relative, "existed": existed, "sha256": _sha(path) if existed else None})
        if existed:
            shutil.copyfile(path, backup_dir / f"{len(journal['outputs']) + len(entries) - 1}.bak")
    if entries:
        updated = {**journal, "outputs": [*journal["outputs"], *entries]}
        atomic_write_json(root / JOURNAL_PATH, updated)
        journal.update(updated)


def register_review_redaction_on_rollback(root: Path, work_ids: set[str]) -> None:
    key = str(_root(root))
    if not work_ids or key not in _active():
        return
    journal = _LOCAL.journals[key]
    affected = sorted(set(journal.get("review_redaction_works", [])) | work_ids)
    if affected != journal.get("review_redaction_works"):
        updated = {**journal, "review_redaction_works": affected}
        atomic_write_json(root / JOURNAL_PATH, updated)
        journal.update(updated)


@contextmanager
def literature_transaction(project: str | Path, *, on_rollback: Callable[[], None] | None = None, extra_outputs: tuple[str, ...] = ()) -> Iterator[None]:
    root = _root(project)
    from .project_state import load_project

    if not (root / "project.json").is_file() and not (root / JOURNAL_PATH).is_file():
        load_project(root)
    key = str(root)
    if key in _active():
        register_literature_outputs(root, extra_outputs)
        if on_rollback is not None:
            _LOCAL.callbacks[key].append(on_rollback)
        yield
        return
    with literature_read_lock(root):
        _recover(root)
        load_project(root)
        transaction_id = uuid4().hex
        backup_dir = _backup_dir(root, transaction_id)
        backup_dir.mkdir(parents=True)
        entries = []
        for index, relative in enumerate(sorted({*_outputs(root), *extra_outputs})):
            path = _safe_managed_path(root, relative)
            existed = path.is_file()
            entries.append({"path": relative, "existed": existed, "sha256": _sha(path) if existed else None})
            if existed:
                shutil.copyfile(path, backup_dir / f"{index}.bak")
        journal = {"schema_version": "dpl.literature_transaction.v1", "transaction_id": transaction_id, "status": "applying", "outputs": entries}
        atomic_write_json(root / JOURNAL_PATH, journal)
        _active().add(key)
        if not hasattr(_LOCAL, "callbacks"):
            _LOCAL.callbacks = {}
        if not hasattr(_LOCAL, "journals"):
            _LOCAL.journals = {}
        _LOCAL.journals[key] = journal
        _LOCAL.callbacks[key] = [on_rollback] if on_rollback is not None else []
        try:
            yield
            _publish(root, transaction_id)
        except BaseException:
            _restore(root, journal)
            callbacks = _LOCAL.callbacks[key]
            for callback in callbacks:
                callback()
            if callbacks:
                _publish(root, transaction_id, outcome="rolled_back")
            _finish(root, journal, "rolled_back")
            raise
        else:
            _finish(root, journal, "committed")
        finally:
            _active().discard(key)
            _LOCAL.callbacks.pop(key, None)
            _LOCAL.journals.pop(key, None)


def literature_write(function: Any = None, *, on_rollback: Callable[..., Any] | None = None) -> Any:
    if function is None:
        return lambda selected: literature_write(selected, on_rollback=on_rollback)

    @wraps(function)
    def wrapped(project, *args, **kwargs):
        callback = partial(on_rollback, project, *args, **kwargs) if on_rollback is not None else None
        with literature_transaction(project, on_rollback=callback):
            return function(project, *args, **kwargs)

    return wrapped


def verify_literature_commit(root: Path) -> dict[str, Any]:
    journal_path = root / JOURNAL_PATH
    if journal_path.is_file() and _journal(root).get("status") == "applying" and str(root) not in _active():
        raise ValueError("Literature update is incomplete; run a Core recovery action before reading")
    path = root / COMMIT_PATH
    if not path.is_file():
        return {"status": "migration_required", "commit_id": None}
    commit = _read(path)
    if commit.get("schema_version") != "dpl.literature_commit.v1" or commit.get("status") != "complete" or not isinstance(commit.get("artifacts"), list):
        raise ValueError("Incompatible literature commit contract")
    for entry in commit["artifacts"]:
        if not isinstance(entry, dict):
            raise ValueError("Invalid literature commit artifact")
        artifact = _safe_managed_path(root, str(entry.get("path") or ""))
        if not artifact.is_file() or _sha(artifact) != entry.get("sha256"):
            raise ValueError("Literature projection integrity changed after the last complete commit")
    return commit
