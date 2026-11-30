"""Short-lived request claims; material and scientific facts stay in Core records."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
import uuid
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterator

from .state_kernel import atomic_write_json, file_lock

SCHEMA = "dpl.literature_material_request.v1"
STATUSES = {"pending", "available", "failed", "awaiting_user", "outcome_unknown", "retry_ready"}
PHASES = {"claimed", "executing", "remote_dispatched", "remote_completed", "finished"}
MAX_ATTEMPTS = 3


def _path(project: str | Path, request_id: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", request_id):
        raise ValueError("Invalid material request identity")
    root = Path(project).resolve()
    path = root / ".draftpaper/literature-requests" / f"{request_id}.json"
    if not path.resolve().is_relative_to(root):
        raise ValueError("Material request path escapes project")
    return path


def _load(path: Path, request_id: str) -> dict[str, Any] | None:
    if not path.exists():
        return None
    if path.stat().st_size > 65536:
        raise ValueError("Material request contract exceeds read budget")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("Corrupt material request contract; recovery required") from exc
    if not isinstance(value, dict) or value.get("schema_version") != SCHEMA or value.get("request_id") != request_id:
        raise ValueError("Unknown material request schema or identity")
    required = {"schema_version", "request_id", "status", "phase", "owner_token", "attempt", "lease_until", "updated_at", "result_ref"}
    if required - set(value) or set(value) - required - {"recovery_ref"}:
        raise ValueError("Invalid material request contract fields")
    if not isinstance(value.get("status"), str) or value["status"] not in STATUSES or not isinstance(value.get("phase"), str) or value["phase"] not in PHASES:
        raise ValueError("Invalid material request contract state")
    for key in ("lease_until", "updated_at"):
        number = value.get(key)
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(number):
            raise ValueError("Invalid material request contract time")
    if isinstance(value.get("attempt"), bool) or not isinstance(value.get("attempt"), int) or value["attempt"] < 1:
        raise ValueError("Invalid material request contract attempt")
    if not re.fullmatch(r"[a-f0-9]{32}", str(value.get("owner_token") or "")):
        raise ValueError("Invalid material request owner")
    reference = _result_ref(path.parents[2], value.get("result_ref"))
    if value["status"] == "available" and not reference.get("receipt_path"):
        raise ValueError("Available material request contract requires a receipt")
    recovery = value.get("recovery_ref")
    if recovery is not None and (not isinstance(recovery, dict) or set(recovery) != {"project_id", "packet_hash", "receipt_path"} or any(not isinstance(part, str) or not part for part in recovery.values())):
        raise ValueError("Invalid material request recovery reference")
    if value["status"] == "retry_ready" and (value["phase"] != "finished" or not recovery):
        raise ValueError("Retry authorization requires a finished material request")
    return value


def _result_ref(root: Path, value: Any) -> dict[str, str]:
    allowed = {"receipt_path", "request_fingerprint", "receipt_sha256", "work_binding_sha256"}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValueError("Invalid material result reference fields")
    for key, item in value.items():
        if not isinstance(item, str):
            raise ValueError("Invalid material result reference value")
        if key == "receipt_path":
            path = PurePosixPath(item)
            if path.is_absolute() or ".." in path.parts or "\\" in item or ":" in item or not item.startswith("references/") or not (root / item).resolve().is_relative_to(root.resolve()):
                raise ValueError("Unsafe material receipt path")
        elif not re.fullmatch(r"[a-f0-9]{64}", item):
            raise ValueError("Invalid material result reference hash")
    return dict(value)


def _public(project: str | Path, path: Path, value: dict[str, Any], *, claimed: bool = False) -> dict[str, Any]:
    result = {key: value[key] for key in ("request_id", "status", "phase", "attempt")}
    result["request_path"] = path.relative_to(Path(project).resolve()).as_posix()
    if value.get("result_ref"):
        result["result_ref"] = value["result_ref"]
    if claimed:
        result.update(status="claimed", owner_token=value["owner_token"])
    return result


def _expire_dispatched(value: dict[str, Any], timestamp: float) -> bool:
    if value["status"] == "pending" and value["lease_until"] <= timestamp and value["phase"] != "claimed":
        value.update(status="outcome_unknown", updated_at=timestamp)
        return True
    return False


def refresh_material_request_state(project: str | Path, *, request_id: str) -> dict[str, Any]:
    """Expire an observed dispatched claim, without claiming or executing work."""
    path = _path(project, request_id)
    with file_lock(path):
        value = _load(path, request_id)
        if value is None:
            return {"request_id": request_id, "status": "not_registered"}
        timestamp = time.time()
        if _expire_dispatched(value, timestamp):
            atomic_write_json(path, value)
        result = _public(project, path, value)
        result["expired_before_dispatch"] = value["status"] == "pending" and value["lease_until"] <= timestamp
        return result


@contextmanager
def material_result_guard(project: str | Path, *, request_id: str, result_ref: dict[str, Any]) -> Iterator[None]:
    """Hold after the Core root lock, through validation and durable publication."""
    path = _path(project, request_id)
    reference = _result_ref(Path(project).resolve(), result_ref)
    if not reference.get("receipt_path") or not reference.get("receipt_sha256"):
        raise ValueError("Invalid material request binding")
    with file_lock(path):
        value = _load(path, request_id)
        if not value or value["status"] != "available" or value["result_ref"] != reference:
            raise ValueError("Material request binding changed or is unavailable")
        yield


def claim_material_request(
    project: str | Path, *, key: dict[str, Any], lease_seconds: float = 900,
    now: float | None = None, reuse_validator: Callable[[dict[str, Any]], bool] | None = None,
    retry_failed: bool = False, recover_result: Callable[[], dict[str, Any] | None] | None = None,
) -> dict[str, Any]:
    timestamp = time.time() if now is None else now
    if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)) or not math.isfinite(timestamp):
        raise ValueError("Material request time must be finite")
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, (int, float)) or not math.isfinite(lease_seconds) or not 1 <= lease_seconds <= 86400:
        raise ValueError("Material request lease must be between 1 and 86400 seconds")
    request_id = hashlib.sha256(json.dumps(key, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    path = _path(project, request_id)
    with file_lock(path):
        observed = _load(path, request_id)
        if observed and observed["status"] == "retry_ready":
            from .literature_request_recovery import recovery_publication_ready

            if not recovery_publication_ready(Path(project).resolve(), observed):
                return {**_public(project, path, observed), "status": "pending", "reason": "recovery_publication_incomplete"}
    # Validation may acquire Core's read lock. Never hold the request lock
    # while calling it: final binding takes the root lock before this lock.
    reference = (observed or {}).get("result_ref") or {}
    if observed and observed["status"] == "retry_ready" and not reference and reuse_validator and recover_result:
        reference = _result_ref(Path(project).resolve(), recover_result() or {})
    reusable = bool(observed and observed["status"] in {"available", "retry_ready"} and reference and reuse_validator and reuse_validator(reference))
    with file_lock(path):
        value = _load(path, request_id)
        if value != observed:
            return {"status": "pending", "request_id": request_id, "reason": "request_changed_during_validation"}
        if value:
            if value["status"] in {"available", "retry_ready"} and reusable:
                if value["status"] == "retry_ready":
                    value.update(status="available", phase="finished", result_ref=reference, updated_at=timestamp)
                    atomic_write_json(path, value)
                return _public(project, path, value)
            if value["status"] == "pending":
                if value["lease_until"] > timestamp:
                    return _public(project, path, value)
                if _expire_dispatched(value, timestamp):
                    atomic_write_json(path, value)
                    return _public(project, path, value)
            if value["status"] in {"awaiting_user", "outcome_unknown"} or value["status"] == "failed" and not retry_failed:
                return _public(project, path, value)
            if value["attempt"] >= MAX_ATTEMPTS:
                value.update(status="failed", phase="finished", updated_at=timestamp)
                atomic_write_json(path, value)
                return {**_public(project, path, value), "reason": "retry_budget_exhausted"}
        value = {
            "schema_version": SCHEMA, "request_id": request_id, "status": "pending", "phase": "claimed",
            "owner_token": uuid.uuid4().hex, "attempt": int((value or {}).get("attempt") or 0) + 1,
            "lease_until": timestamp + lease_seconds, "updated_at": timestamp, "result_ref": {},
        }
        atomic_write_json(path, value)
        return _public(project, path, value, claimed=True)


@contextmanager
def material_request_guard(project: str | Path, claim: dict[str, Any], *, now: float | None = None) -> Iterator[dict[str, Any]]:
    path = _path(project, str(claim.get("request_id") or ""))
    with file_lock(path):
        value = _load(path, claim["request_id"])
        timestamp = time.time() if now is None else now
        if not value or value["owner_token"] != claim.get("owner_token") or value["status"] != "pending" or value["lease_until"] <= timestamp:
            raise ValueError("Stale material request owner or expired lease")
        yield value


def set_material_request_phase(project: str | Path, claim: dict[str, Any], *, phase: str, now: float | None = None) -> None:
    if phase not in PHASES - {"claimed", "finished"}:
        raise ValueError("Invalid material request execution phase")
    with material_request_guard(project, claim, now=now) as value:
        value.update(phase=phase, updated_at=time.time() if now is None else now)
        atomic_write_json(_path(project, claim["request_id"]), value)


def finish_material_request(
    project: str | Path, claim: dict[str, Any], *, status: str,
    result_ref: dict[str, Any] | None = None, now: float | None = None,
) -> None:
    if status not in STATUSES - {"pending", "retry_ready"}:
        raise ValueError("Invalid material request completion state")
    reference = _result_ref(Path(project).resolve(), result_ref or {})
    if status == "available" and not reference.get("receipt_path"):
        raise ValueError("Available material requires a receipt reference")
    path = _path(project, claim["request_id"])
    with file_lock(path):
        previous = _load(path, claim["request_id"])
        if previous and previous["owner_token"] == claim.get("owner_token") and previous["status"] == status and previous["result_ref"] == reference:
            return
        with material_request_guard(project, claim, now=now) as value:
            value.update(status=status, phase="finished", result_ref=reference, updated_at=time.time() if now is None else now)
            atomic_write_json(path, value)


def interrupt_material_request(project: str | Path, claim: dict[str, Any]) -> None:
    """Do not mask the original exception or invent a known remote outcome."""
    try:
        with material_request_guard(project, claim) as value:
            status = "outcome_unknown" if value["phase"] == "remote_dispatched" else "failed"
            finish_material_request(project, claim, status=status)
    except (OSError, ValueError):
        return


def withdraw_material_result(project: str | Path, *, request_id: str, receipt_sha256: str) -> bool:
    """A Core postfetch rejection suspends only the exact assessed result."""
    if not re.fullmatch(r"[a-f0-9]{64}", receipt_sha256):
        raise ValueError("Invalid assessed material receipt hash")
    path = _path(project, request_id)
    with file_lock(path):
        value = _load(path, request_id)
        if not value or value["status"] != "available" or value["result_ref"].get("receipt_sha256") != receipt_sha256:
            return False
        value.update(status="awaiting_user", phase="finished", updated_at=time.time())
        atomic_write_json(path, value)
        return True
