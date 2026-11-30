"""Optional command-local provenance for successful managed file writes."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator, Protocol


class ManagedWriteObserver(Protocol):
    def before_write(self, path: Path, content: bytes, *, append: bool) -> Any: ...

    def after_write(self, path: Path, intent: Any) -> None: ...


@dataclass
class _ObservationScope:
    observer: ManagedWriteObserver
    active: bool = True


_OBSERVER: ContextVar[_ObservationScope | None] = ContextVar("dpl_managed_write_observer", default=None)


@contextmanager
def observe_managed_writes(observer: ManagedWriteObserver) -> Iterator[None]:
    scope = _ObservationScope(observer)
    token = _OBSERVER.set(scope)
    try:
        yield
    finally:
        scope.active = False
        _OBSERVER.reset(token)


@contextmanager
def managed_write(path: Path, content: bytes, *, append: bool = False) -> Iterator[None]:
    scope = _OBSERVER.get()
    observer = scope.observer if scope is not None and scope.active else None
    intent = observer.before_write(path, content, append=append) if observer is not None else None
    yield
    if observer is not None and scope is not None and scope.active:
        observer.after_write(path, intent)
