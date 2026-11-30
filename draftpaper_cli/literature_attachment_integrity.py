"""Bounded, read-only verification of exact registered PDF locators."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from pathlib import Path, PureWindowsPath
from typing import Any, BinaryIO


DEFAULT_ATTACHMENT_READ_BUDGET = 64 * 1024 * 1024
MAX_ATTACHMENT_READ_BUDGET = 1024 * 1024 * 1024


def attachment_read_budget(value: int | None) -> int:
    if value is None:
        return DEFAULT_ATTACHMENT_READ_BUDGET
    if type(value) is not int or not 1 <= value <= MAX_ATTACHMENT_READ_BUDGET:
        raise ValueError("Attachment read budget must be an integer from 1 byte to 1 GiB")
    return value


def _content(value: Any) -> str:
    return str(value or "").removeprefix("sha256:").lower()


def selected_pdf_content(item: Mapping[str, Any]) -> str | None:
    """Resolve the selected document, excluding structured metadata file hashes."""
    if explicit := item.get("local_document_id"):
        return str(explicit)
    local_file = item.get("local_file_id")
    digest = _content(local_file)
    if len(digest) == 64 and all(char in "0123456789abcdef" for char in digest) and any(
        isinstance(record, Mapping) and _content(record.get("file_id")) == digest
        and Path(str(record.get("logical_locator") or "")).suffix.lower() == ".pdf"
        for record in item.get("source_records") or []
    ):
        return str(local_file)
    latest = item.get("last_document_parse_receipt")
    if isinstance(latest, Mapping) and (content := latest.get("input_sha256")):
        return str(content)
    return None


def _locator(boundary: Path, value: Any) -> Path:
    text = str(value or "")
    relative = Path(text)
    windows = PureWindowsPath(text)
    if not text or relative.is_absolute() or windows.drive or windows.is_absolute() or ".." in relative.parts or ".." in windows.parts:
        raise ValueError("Unsafe registered attachment locator")
    path = boundary / relative
    if not path.resolve().is_relative_to(boundary.resolve()) or any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(boundary)):
        raise ValueError("Unsafe registered attachment locator")
    return path


def exact_attachment_pdf(source: Mapping[str, Any], *, kind: str = "Local") -> Path:
    """Resolve one registered PDF without enumerating its parent directory."""
    boundary = Path(str(source.get("path") or ""))
    if not boundary.is_absolute() or any(part.is_symlink() for part in (boundary, *boundary.parents)):
        raise ValueError(f"Unsafe {kind} attachment source")
    path = _locator(boundary, source.get("logical_locator"))
    if path.parent != boundary or path.suffix.lower() != ".pdf":
        raise ValueError(f"{kind} attachment must be one exact PDF file")
    return path


def hash_attachment_pdf(path: Path, budget: int, *, kind: str = "Local", snapshot: BinaryIO | None = None) -> str:
    if not path.is_file():
        raise ValueError(f"{kind} attachment PDF is unavailable")
    if path.stat().st_size > budget:
        raise ValueError(f"{kind} attachment exceeds the read budget")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        block = handle.read(min(1024, budget + 1))
        if b"%PDF-" not in block:
            raise ValueError(f"{kind} attachment does not have a PDF header")
        while block:
            budget -= len(block)
            if budget < 0:
                raise ValueError(f"{kind} attachment exceeds the read budget")
            digest.update(block)
            if snapshot is not None:
                snapshot.write(block)
            block = handle.read(min(1024 * 1024, budget + 1))
    return digest.hexdigest()


class AttachmentVerifier:
    """One shared read gets one byte budget and no recursive folder traversal."""

    def __init__(self, budget: int | None = None):
        self.remaining = attachment_read_budget(budget)
        self._checked: dict[tuple[Path, str], str] = {}
        self._current_paths: list[Path] = []

    def _check(self, path: Path, expected: str) -> str:
        key = (path, expected)
        if key in self._checked:
            return self._checked[key]
        try:
            if path.stat().st_size > self.remaining:
                return "read_budget_exceeded"
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                while True:
                    block = handle.read(min(1024 * 1024, self.remaining + 1))
                    if not block:
                        break
                    if len(block) > self.remaining:
                        self.remaining = 0
                        return "read_budget_exceeded"
                    self.remaining -= len(block)
                    digest.update(block)
            state = "content_verified" if digest.hexdigest() == expected else "content_changed"
        except OSError:
            state = "unavailable"
        self._checked[key] = state
        return state

    def verified_paths(self, content: Any) -> list[Path]:
        expected = _content(content)
        return [path for path in self._current_paths
                if self._checked.get((path, expected)) == "content_verified" and path.suffix.lower() == ".pdf"]

    def verify(self, root: Path, item: Mapping[str, Any], sources: Mapping[str, Mapping[str, Any]]) -> str:
        self._current_paths = []
        expected = _content(item.get("current_document_content"))
        if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
            return "not_registered"
        paths: list[Path] = []
        unsafe = False
        for record in item.get("source_records") or []:
            if not isinstance(record, Mapping) or _content(record.get("file_id")) != expected:
                continue
            source = sources.get(str(record.get("source_id") or ""))
            if not source or source.get("source_type") not in {"local_folder", "zotero_attachment", "local_attachment"}:
                continue
            from .literature_read_policy import _restricted

            if _restricted(record) or _restricted(source):
                continue
            locator = record.get("logical_locator")
            if Path(str(locator or "")).suffix.lower() != ".pdf":
                continue
            try:
                boundary = Path(str(source.get("path") or ""))
                if not boundary.is_absolute() or boundary.is_symlink():
                    raise ValueError("Unsafe registered source")
                if source.get("source_type") in {"zotero_attachment", "local_attachment"}:
                    if (source.get("work_id") != item.get("work_id")
                            or source.get("zotero_key") != record.get("zotero_key")
                            or source.get("logical_locator") != locator
                            or _content(source.get("file_id")) != expected):
                        raise ValueError("Exact attachment binding does not match its registered work")
                    paths.append(exact_attachment_pdf(source))
                else:
                    paths.append(_locator(boundary, locator))
                copied = item.get("local_attachment_path")
                if copied:
                    managed = _locator(root, copied)
                    if not managed.is_relative_to(root / "references/local_attachments"):
                        raise ValueError("Unsafe managed attachment")
                    paths.append(managed)
            except ValueError:
                unsafe = True
        self._current_paths = list(dict.fromkeys(paths))
        states = [self._check(path, expected) for path in self._current_paths]
        if "content_changed" in states:
            return "content_changed"
        if "content_verified" in states:
            return "content_verified"
        if unsafe:
            return "unsafe_locator"
        for state in ("content_changed", "read_budget_exceeded", "unavailable"):
            if state in states:
                return state
        return "not_registered"
