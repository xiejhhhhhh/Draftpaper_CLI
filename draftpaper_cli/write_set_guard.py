"""Project/repository confinement and post-command write-set attribution."""

from __future__ import annotations

import fnmatch
import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .command_registry import CommandSpec
from .artifact_namespaces import is_extension_artifact_path
from .managed_write_observer import observe_managed_writes
from .state_kernel import atomic_write_bytes


ROLLBACK_FILE_LIMIT = 8 * 1024 * 1024
DEFAULT_ROLLBACK_BUDGET = 64 * 1024 * 1024


class BoundaryViolation(RuntimeError):
    """Raised when a path or actual command write escapes its declared boundary."""


def _looks_unsafe_absolute(raw: str) -> bool:
    normalized = raw.replace("/", "\\")
    return normalized.startswith(("\\\\", "\\?\\", "\\.\\"))


def _is_reparse(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        attributes = int(getattr(path.lstat(), "st_file_attributes", 0))
    except OSError:
        return False
    return bool(attributes & int(getattr(os, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)))


def resolve_confined_path(root: str | Path, candidate: str | Path, *, must_exist: bool = False) -> Path:
    root_path = Path(root).expanduser().resolve(strict=True)
    raw = str(candidate)
    if _looks_unsafe_absolute(raw) or any(part == ".." for part in Path(raw).parts):
        raise BoundaryViolation(f"Unsafe path syntax is not allowed: {raw}")
    value = Path(candidate).expanduser()
    target = (value if value.is_absolute() else root_path / value).resolve(strict=must_exist)
    try:
        relative = target.relative_to(root_path)
    except ValueError as exc:
        raise BoundaryViolation(f"Path escapes the allowed root: {raw}") from exc
    cursor = root_path
    for part in relative.parts:
        cursor = cursor / part
        if cursor.exists() and _is_reparse(cursor):
            raise BoundaryViolation(f"Symlink or reparse-point traversal is not allowed: {cursor}")
    return target


@dataclass(frozen=True)
class FileStamp:
    size: int
    mtime_ns: int
    sha256: str | None


@dataclass(frozen=True)
class _WriteIntent:
    relative: str
    existed: bool
    preimage: bytes | None
    replace_preimage: bool
    expected_sha256: str | None
    expected_size: int
    append: bool


def _extension_control_guard(relative: str) -> bool:
    parts = relative.split("/")
    return is_extension_artifact_path(relative) and parts[-1] == ".generic-publish.guard"


def _stamp(path: Path, *, control_guard: bool = False, content_limit: int | None = None) -> FileStamp:
    # The guard keeps canonical identities; only local filesystem I/O needs
    # the Windows extended form when an existing evidence filename is long.
    io_path = path
    if os.name == "nt" and len(str(path)) >= 248 and path.is_absolute() and not _looks_unsafe_absolute(str(path)):
        io_path = Path("\\\\?\\" + str(path))
    stat = io_path.stat()
    # OS-owned byte locks are not scientific content and cannot be read while
    # held on Windows. Keep their metadata in the boundary comparison instead.
    digest = None
    limit = ROLLBACK_FILE_LIMIT if content_limit is None else content_limit
    if not control_guard and stat.st_size <= limit:
        value = hashlib.sha256()
        with io_path.open("rb") as handle:
            remaining = limit + 1
            while remaining:
                chunk = handle.read(min(remaining, 1024 * 1024))
                if not chunk:
                    break
                remaining -= len(chunk)
                value.update(chunk)
            else:
                return FileStamp(size=stat.st_size, mtime_ns=stat.st_mtime_ns, sha256=None)
        digest = value.hexdigest()
    return FileStamp(size=stat.st_size, mtime_ns=stat.st_mtime_ns, sha256=digest)


def snapshot_tree(root: Path, *, include_extension_content: bool = True) -> dict[str, FileStamp]:
    rows: dict[str, FileStamp] = {}
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as iterator:
            entries = sorted(iterator, key=lambda entry: entry.name.casefold())
        for entry in entries:
            path = Path(entry.path)
            if _is_reparse(path):
                continue
            if entry.is_dir(follow_symlinks=False):
                pending.append(path)
                continue
            if not entry.is_file(follow_symlinks=False):
                continue
            relative = path.relative_to(root).as_posix()
            metadata_only = not include_extension_content and is_extension_artifact_path(relative)
            rows[relative] = _stamp(path, control_guard=metadata_only or _extension_control_guard(relative))
    return rows


def _matches(path: str, patterns: tuple[str, ...]) -> bool:
    return any(fnmatch.fnmatchcase(path, pattern) or fnmatch.fnmatchcase(path, pattern.replace("/**", "/*")) for pattern in patterns)


def _static_glob_prefix(pattern: str) -> str:
    normalized = str(pattern).replace("\\", "/").strip()
    parts = []
    for part in normalized.split("/"):
        if any(token in part for token in ("*", "?", "[")):
            break
        if part:
            parts.append(part)
    return "/".join(parts) or "."


class WriteSetGuard:
    """Observe project deltas and restore only verified command-owned writes."""

    def __init__(
        self, project: str | Path, spec: CommandSpec, *, rollback_budget_bytes: int = DEFAULT_ROLLBACK_BUDGET,
    ) -> None:
        if type(rollback_budget_bytes) is not int or not 0 <= rollback_budget_bytes <= 1024 * 1024 * 1024:
            raise ValueError("Rollback backup budget must be an integer from 0 to 1 GiB.")
        self.root = resolve_confined_path(Path(project).expanduser().resolve(), ".", must_exist=True)
        self.spec = spec
        self.rollback_budget_bytes = rollback_budget_bytes
        self.baseline = snapshot_tree(self.root, include_extension_content=False)
        self.rollback_content: dict[str, bytes] = {}
        self.backup_budget_exhausted = False
        self._last_assessment: dict[str, Any] | None = None
        self._assessed_stamps: dict[str, FileStamp] = {}
        self._owned_results: dict[str, FileStamp] = {}
        self._owned_preimage_exists: dict[str, bool] = {}
        self._write_conflicts: set[str] = set()
        self._append_continuity: dict[str, FileStamp] = {}
        self._unverified_writes: set[str] = set()

    def observe_managed_writes(self):
        return observe_managed_writes(self)

    def before_write(self, path: Path, content: bytes, *, append: bool) -> _WriteIntent | None:
        try:
            relative = path.expanduser().absolute().relative_to(self.root).as_posix()
        except ValueError:
            return None
        if ".." in Path(relative).parts:
            raise BoundaryViolation("Unsafe managed-write path")
        if is_extension_artifact_path(relative):
            raise BoundaryViolation(f"Core write targets an extension-owned namespace: {relative}")
        current = self._rollback_stamp(relative)
        expected = self._owned_results.get(relative, self.baseline.get(relative))
        if append and relative in self._append_continuity:
            expected = self._append_continuity[relative]
        replace_preimage = relative not in self._owned_results or current != expected
        if current != expected:
            self._write_conflicts.add(relative)
            raise BoundaryViolation(f"Managed-write input changed before publication: {relative}")
        preimage = None
        if current is None:
            preimage = b""
        elif current.sha256 is not None:
            capacity = self.rollback_budget_bytes - sum(map(len, self.rollback_content.values()))
            capacity += len(self.rollback_content.get(relative, b""))
            if current.size <= min(capacity, ROLLBACK_FILE_LIMIT):
                with (self.root / relative).open("rb") as handle:
                    value = handle.read(min(capacity, ROLLBACK_FILE_LIMIT) + 1)
                if len(value) == current.size and hashlib.sha256(value).hexdigest() == current.sha256:
                    preimage = value
            else:
                self.backup_budget_exhausted = True
        if append:
            result = hashlib.sha256(preimage) if preimage is not None else None
            if result is not None:
                result.update(content)
            digest = result.hexdigest() if result is not None else None
            size = (current.size if current is not None else 0) + len(content)
        else:
            digest, size = hashlib.sha256(content).hexdigest(), len(content)
        return _WriteIntent(relative, current is not None, preimage, replace_preimage, digest, size, append)

    def after_write(self, path: Path, intent: _WriteIntent | None) -> None:
        if intent is None:
            return
        current = self._rollback_stamp(intent.relative, verification_size=ROLLBACK_FILE_LIMIT if intent.append else intent.expected_size)
        if current is None or current.sha256 is None or current.sha256 != intent.expected_sha256 or current.size != intent.expected_size:
            self._owned_results.pop(intent.relative, None)
            self._unverified_writes.add(intent.relative)
            # Continuity permits another append only. It never grants restore
            # authority or permission to replace a file we could not verify.
            if intent.append and current is not None and current.size == intent.expected_size:
                self._append_continuity[intent.relative] = current
            else:
                self._append_continuity.pop(intent.relative, None)
            return
        self._append_continuity.pop(intent.relative, None)
        self._unverified_writes.discard(intent.relative)
        if intent.replace_preimage:
            self._owned_preimage_exists[intent.relative] = intent.existed
            self.rollback_content.pop(intent.relative, None)
            if intent.existed and intent.preimage is not None:
                self.rollback_content[intent.relative] = intent.preimage
        self._owned_results[intent.relative] = current

    def preflight(self) -> dict[str, Any]:
        """Validate declared write roots before a mutating handler is invoked."""
        violations: list[str] = []
        checked_prefixes: list[str] = []
        extension_owned_globs: list[str] = []
        for pattern in self.spec.allowed_write_globs:
            raw = str(pattern).strip()
            if not raw:
                violations.append("empty allowed write glob")
                continue
            if _looks_unsafe_absolute(raw) or any(part == ".." for part in Path(raw).parts):
                violations.append(f"unsafe allowed write glob: {raw}")
                continue
            # Legacy globs describe post-commit extension output, not Core
            # authority or a requirement that a consumer's roots be available.
            if is_extension_artifact_path(raw):
                extension_owned_globs.append(raw)
                continue
            prefix = _static_glob_prefix(raw)
            try:
                resolve_confined_path(self.root, prefix, must_exist=False)
            except (BoundaryViolation, OSError) as exc:
                violations.append(f"unsafe write prefix {prefix}: {exc}")
                continue
            if prefix not in checked_prefixes:
                checked_prefixes.append(prefix)
        return {
            "schema_version": "dpl.write_set_preflight.v1",
            "command": self.spec.name,
            "status": "boundary_violation" if violations else "passed",
            "allowed_write_globs": list(self.spec.allowed_write_globs),
            "checked_prefixes": checked_prefixes,
            "extension_owned_globs": extension_owned_globs,
            "violations": violations,
        }

    def assess(self) -> dict[str, Any]:
        current = snapshot_tree(self.root, include_extension_content=False)
        for relative, owned in self._owned_results.items():
            if relative in current and owned.sha256 is not None and owned.size > ROLLBACK_FILE_LIMIT:
                verified = self._rollback_stamp(relative)
                if verified is not None:
                    current[relative] = verified
        observed_created = set(current) - set(self.baseline)
        observed_deleted = set(self.baseline) - set(current)
        observed_modified = {path for path in set(current) & set(self.baseline) if current[path] != self.baseline[path]}
        observed = sorted(observed_created | observed_deleted | observed_modified)
        external = {path for path in observed if is_extension_artifact_path(path)}
        created = sorted(observed_created - external)
        deleted = sorted(observed_deleted - external)
        modified = sorted(observed_modified - external)
        changed = sorted(set(observed) - external)
        forbidden = sorted(path for path in changed if _matches(path, self.spec.forbidden_globs))
        outside = sorted(path for path in changed if not _matches(path, self.spec.allowed_write_globs))
        conflicts = sorted(set(changed) & self._write_conflicts)
        violations = sorted(set(forbidden + outside + conflicts))
        attributed = sorted(path for path in changed if self._owned_results.get(path) == current.get(path)
                            and path in self._owned_results and path not in self._unverified_writes)
        unattributed = sorted(set(changed) - set(attributed))
        report = {
            "schema_version": "dpl.write_set_assessment.v1",
            "command": self.spec.name,
            "status": "boundary_violation" if violations else "passed",
            "created": created,
            "modified": modified,
            "deleted": deleted,
            "actual_write_set": changed,
            "observed_project_changes": observed,
            "external_namespace_changes": sorted(external),
            "attributed_write_set": attributed,
            "unattributed_changes": unattributed,
            "concurrent_write_conflicts": conflicts,
            "unverified_managed_writes": sorted(set(changed) & self._unverified_writes),
            "allowed_write_globs": list(self.spec.allowed_write_globs),
            "forbidden_globs": list(self.spec.forbidden_globs),
            "violations": violations,
            "rollback_backup_bytes": sum(map(len, self.rollback_content.values())),
            "rollback_backup_budget_exhausted": self.backup_budget_exhausted,
        }
        self._last_assessment = report
        self._assessed_stamps = current
        return report

    def _rollback_stamp(self, relative: str, *, verification_size: int | None = None) -> FileStamp | None:
        value = Path(relative)
        if value.is_absolute() or value.drive or ".." in value.parts or _looks_unsafe_absolute(relative):
            raise BoundaryViolation("Rollback requires a confined relative project path.")
        cursor = self.root
        for part in value.parts:
            cursor = cursor / part
            if _is_reparse(cursor):
                raise BoundaryViolation("Rollback target became a symlink or reparse point.")
        try:
            owned = self._owned_results.get(relative)
            if verification_size is None and owned is not None and owned.sha256 is not None:
                verification_size = owned.size
            # Only an exact, previously supplied managed output extends read
            # verification. Baseline scans and preimage backups stay bounded.
            limit = max(ROLLBACK_FILE_LIMIT, verification_size or 0)
            return _stamp(cursor, control_guard=is_extension_artifact_path(relative), content_limit=limit)
        except FileNotFoundError:
            return None

    def rollback_violations(self, assessment: dict[str, Any] | None = None) -> dict[str, Any]:
        """Restore rejected writes only while their assessed state still matches.

        Unknown deltas are never treated as owned writes. Recorded writes use
        their actual preimages, not a potentially older project snapshot.
        This is not an OS sandbox or cross-process atomic compare-and-swap.
        """
        report = assessment or self.assess()
        writes = set(str(path) for path in report.get("actual_write_set") or [])
        restored: list[str] = []
        removed: list[str] = []
        unrecoverable: list[str] = []
        concurrent_changes: list[str] = []
        preserved_unattributed: list[str] = []
        for relative in sorted(writes):
            if report is not self._last_assessment:
                unrecoverable.append(relative)
                continue
            expected = self._assessed_stamps.get(relative)
            try:
                current = self._rollback_stamp(relative)
            except (OSError, BoundaryViolation):
                unrecoverable.append(relative)
                continue
            if current != expected:
                concurrent_changes.append(relative)
                unrecoverable.append(relative)
                continue
            if relative not in self._owned_results or self._owned_results[relative] != expected or relative in self._unverified_writes:
                preserved_unattributed.append(relative)
                unrecoverable.append(relative)
                continue
            if current is not None and current.sha256 is None:
                unrecoverable.append(relative)
                continue
            path = self.root / relative
            if not self._owned_preimage_exists.get(relative, True):
                if path.is_file() and not path.is_symlink():
                    path.unlink()
                removed.append(relative)
                continue
            content = self.rollback_content.get(relative)
            if content is None:
                unrecoverable.append(relative)
                continue
            atomic_write_bytes(path, content)
            restored.append(relative)
        return {
            "status": "rolled_back" if not unrecoverable else "rollback_incomplete",
            "restored": restored,
            "removed": removed,
            "unrecoverable": unrecoverable,
            "concurrent_changes": concurrent_changes,
            "preserved_unattributed": preserved_unattributed,
        }
