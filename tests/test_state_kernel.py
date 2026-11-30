from __future__ import annotations

import json

import pytest

from draftpaper_cli.state_kernel import StateKernelError, atomic_write_json, read_json_object


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_atomic_text_preserves_encoding_and_literal_newlines(tmp_path, encoding) -> None:
    from draftpaper_cli.state_kernel import atomic_write_text

    target = tmp_path / "text.txt"
    value = "first\r\nsecond\n"
    atomic_write_text(target, value, encoding=encoding)
    assert target.read_bytes() == value.encode(encoding)


def test_atomic_write_json_supports_top_level_arrays(tmp_path) -> None:
    target = tmp_path / "literature_items.json"
    payload = [{"citation_key": "Example2026"}, {"citation_key": "Example2025"}]

    atomic_write_json(target, payload)

    assert json.loads(target.read_text(encoding="utf-8")) == payload
    with pytest.raises(StateKernelError, match="must contain an object"):
        read_json_object(target)


def test_atomic_write_uses_short_temporary_name_in_deep_project_paths(tmp_path) -> None:
    padding = max(1, 228 - len(str(tmp_path)) - 1)
    deep = tmp_path / ("x" * padding)
    target = deep / "learning_manifest.json"

    atomic_write_json(target, {"status": "written"})

    assert read_json_object(target)["status"] == "written"


@pytest.mark.parametrize("operation", ["nested_lock", "atomic_write"])
def test_file_lock_is_os_reentrant_in_the_same_thread(tmp_path, monkeypatch, operation):
    from draftpaper_cli import state_kernel

    calls = []
    if state_kernel.os.name == "nt":
        acquire = state_kernel._lock_windows_byte

        def checked(handle, **kwargs):
            calls.append(handle.fileno())
            assert len(calls) == 1, "nested calls must not reacquire the same OS lock"
            return acquire(handle, **kwargs)

        monkeypatch.setattr(state_kernel, "_lock_windows_byte", checked)
    else:
        import fcntl

        acquire = fcntl.flock

        def checked(handle, flags):
            if flags == fcntl.LOCK_EX:
                calls.append(handle)
                assert len(calls) == 1, "nested calls must not reacquire the same OS lock"
            return acquire(handle, flags)

        monkeypatch.setattr(fcntl, "flock", checked)
    target = tmp_path / "state.json"
    with state_kernel.file_lock(target):
        if operation == "atomic_write":
            state_kernel.atomic_write_json(target, {"status": "written"})
        else:
            with state_kernel.file_lock(target):
                pass
    assert len(calls) == 1
