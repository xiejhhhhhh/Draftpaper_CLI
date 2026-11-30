"""Explicit, replayable retry authorization; never execute or verify materials."""

from __future__ import annotations

import hashlib
import json
import math
import re
import time
from pathlib import Path
from typing import Any

from .literature_material_requests import MAX_ATTEMPTS, PHASES, _load, _path
from .project_state import load_project
from .state_kernel import atomic_write_json, file_lock

SCHEMA = "dpl.literature_request_recovery.v1"
RECOVERABLE = {"awaiting_user", "outcome_unknown", "failed"}


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _receipt_path(root: Path, request_id: str, packet_hash: str) -> Path:
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", packet_hash):
        raise ValueError("Recovery requires the reviewed preview packet hash")
    path = root / ".draftpaper/literature-request-recoveries" / f"{request_id[:16]}-{packet_hash[7:23]}.json"
    if not path.resolve().is_relative_to(root) or any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise ValueError("Unsafe material recovery receipt path")
    return path


def _read_receipt(path: Path, *, project_id: str, request_id: str, packet_hash: str) -> dict[str, Any]:
    with path.open("rb") as handle:
        raw = handle.read(8193)
    if len(raw) > 8192:
        raise ValueError("Recovery receipt exceeds read budget")
    try:
        value = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid material recovery receipt") from exc
    fields = {"schema_version", "project_id", "request_id", "packet_hash", "action", "status", "before_sha256", "after_sha256", "previous_status", "previous_phase", "attempt", "created_at", "acknowledge_duplicate_risk"}
    if not isinstance(value, dict) or set(value) != fields or value.get("schema_version") != SCHEMA or value.get("project_id") != project_id or value.get("request_id") != request_id or value.get("packet_hash") != packet_hash:
        raise ValueError("Unknown material recovery receipt contract or binding")
    if any(not isinstance(value[key], str) for key in ("action", "status", "previous_status", "previous_phase")) or value["action"] != "retry" or value["status"] not in {"prepared", "applied"} or value["previous_status"] not in RECOVERABLE or value["previous_phase"] not in PHASES:
        raise ValueError("Invalid material recovery receipt state")
    if any(not isinstance(value[key], str) or not re.fullmatch(r"[a-f0-9]{64}", value[key]) for key in ("before_sha256", "after_sha256")):
        raise ValueError("Invalid material recovery receipt hash")
    if type(value["attempt"]) is not int or not 1 <= value["attempt"] < MAX_ATTEMPTS or type(value["acknowledge_duplicate_risk"]) is not bool:
        raise ValueError("Invalid material recovery attempt or acknowledgement")
    if value["previous_status"] == "outcome_unknown" and not value["acknowledge_duplicate_risk"]:
        raise ValueError("Invalid recovery receipt: unknown outcome requires risk acknowledgement")
    if type(value["created_at"]) not in (int, float) or not math.isfinite(value["created_at"]):
        raise ValueError("Invalid material recovery time")
    return value


def _preview(project_id: str, value: dict[str, Any]) -> dict[str, Any]:
    reason = "retry_budget_exhausted" if value["attempt"] >= MAX_ATTEMPTS else "request_not_recoverable" if value["status"] not in RECOVERABLE else ""
    packet: dict[str, Any] = {
        "status": "blocked" if reason else "previewed", "project_id": project_id,
        "request_id": value["request_id"], "current_status": value["status"], "current_phase": value["phase"],
        "attempt": value["attempt"], "request_sha256": _digest(value), "action": "retry",
        "requires_duplicate_risk_acknowledgement": value["status"] == "outcome_unknown",
        "next_action": "rerun_original_material_command", "release_eligible": False,
        "summary": {
            "zh-CN": "本操作只授权原命令再尝试一次，不下载、不解析、不授予访问权限，也不确认科研证据。请先检查现有材料与服务结果；结果未知时，重试可能产生重复调用。原命令仍会检查身份、内容和当前授权，且保留三次领取上限。",
            "en": "This operation only authorizes one retry through the original command. It does not fetch, parse, grant access or confirm scientific evidence. Inspect existing materials and service outcomes first; an unknown outcome may cause duplicate calls. The original command still checks identity, content and current permission, with a three-claim limit.",
        },
    }
    if reason:
        packet["reason"] = reason
    packet["packet_hash"] = "sha256:" + _digest(packet)
    return packet


def _authorized(value: dict[str, Any], packet_hash: str, timestamp: float, *, project_id: str, receipt_path: str) -> dict[str, Any]:
    return {**value, "status": "retry_ready", "phase": "finished", "lease_until": 0,
            "owner_token": _digest([value["owner_token"], packet_hash])[:32], "updated_at": timestamp,
            "recovery_ref": {"project_id": project_id, "packet_hash": packet_hash, "receipt_path": receipt_path}}


def recovery_publication_ready(root: Path, value: dict[str, Any]) -> bool:
    """Called under the request lock, without acquiring a Core/project lock."""
    reference = value["recovery_ref"]
    path = _receipt_path(root, value["request_id"], reference["packet_hash"])
    if reference["receipt_path"] != path.relative_to(root).as_posix():
        raise ValueError("Invalid material recovery reference path")
    receipt = _read_receipt(path, project_id=reference["project_id"], request_id=value["request_id"], packet_hash=reference["packet_hash"])
    if receipt["after_sha256"] != _digest(value):
        raise ValueError("Invalid material recovery state binding")
    return receipt["status"] == "applied"


def _applied(root: Path, path: Path, receipt: dict[str, Any]) -> dict[str, Any]:
    return {"status": "retry_authorized", "request_id": receipt["request_id"], "packet_hash": receipt["packet_hash"],
            "material_request_status": "retry_ready", "receipt_path": path.relative_to(root).as_posix(),
            "next_action": "rerun_original_material_command", "release_eligible": False}


def recover_literature_request(
    project: str | Path, *, request_id: str, apply: bool = False,
    packet_hash: str | None = None, acknowledge_duplicate_risk: bool = False,
) -> dict[str, Any]:
    """Preview then authorize a retry without performing slow or external I/O."""
    state = load_project(project)
    root, project_id = state.path, str(state.metadata["project_id"])
    if type(apply) is not bool or type(acknowledge_duplicate_risk) is not bool:
        raise ValueError("Recovery apply and risk acknowledgement must be boolean")
    path = _path(root, request_id)
    if path.is_symlink():
        raise ValueError("Unsafe material request path")
    receipt_path = _receipt_path(root, request_id, packet_hash or "") if apply else None
    with file_lock(path):
        value = _load(path, request_id)
        if value is None:
            raise ValueError("Material request not found; no retry was authorized")
        if not apply:
            return _preview(project_id, value)
        assert receipt_path is not None and packet_hash is not None
        receipt = _read_receipt(receipt_path, project_id=project_id, request_id=request_id, packet_hash=packet_hash) if receipt_path.exists() else None
        if receipt:
            if receipt["previous_status"] == "outcome_unknown" and not acknowledge_duplicate_risk:
                raise ValueError("Acknowledge the duplicate-call risk before recovery")
            current = _digest(value)
            if current == receipt["after_sha256"]:
                if receipt["status"] != "applied":
                    atomic_write_json(receipt_path, {**receipt, "status": "applied"})
                return _applied(root, receipt_path, receipt)
            if current != receipt["before_sha256"] or receipt["status"] != "prepared":
                raise ValueError("Stale recovery receipt: request changed after preview or retry")
        preview = _preview(project_id, value)
        if preview["packet_hash"] != packet_hash:
            raise ValueError("Stale recovery preview hash: request changed")
        if preview["status"] != "previewed":
            raise ValueError(f"Request cannot be recovered: {preview['reason']}")
        if preview["requires_duplicate_risk_acknowledgement"] and not acknowledge_duplicate_risk:
            raise ValueError("Acknowledge the duplicate-call risk before recovery")
        timestamp = receipt["created_at"] if receipt else time.time()
        updated = _authorized(value, packet_hash, timestamp, project_id=project_id, receipt_path=receipt_path.relative_to(root).as_posix())
        expected_after = _digest(updated)
        if receipt and receipt["after_sha256"] != expected_after:
            raise ValueError("Invalid prepared recovery receipt binding")
        if not receipt:
            receipt = {"schema_version": SCHEMA, "project_id": project_id, "request_id": request_id,
                       "packet_hash": packet_hash, "action": "retry", "status": "prepared",
                       "before_sha256": _digest(value), "after_sha256": expected_after,
                       "previous_status": value["status"], "previous_phase": value["phase"],
                       "attempt": value["attempt"], "created_at": timestamp,
                       "acknowledge_duplicate_risk": acknowledge_duplicate_risk}
            atomic_write_json(receipt_path, receipt)
        # Prepared receipt precedes the atomic state change; replay completes
        # either boundary without resetting attempts or authorizing twice.
        atomic_write_json(path, updated)
        receipt = {**receipt, "status": "applied"}
        atomic_write_json(receipt_path, receipt)
        return _applied(root, receipt_path, receipt)
