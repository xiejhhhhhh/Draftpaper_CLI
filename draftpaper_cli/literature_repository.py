"""Canonical literature registry and snapshot helpers.

``literature_items.json`` remains a compatibility projection for existing
consumers.  The registry in this module is the only canonical literature
record written by the new merge path.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any

from .literature_identity import canonical_work_id, identity_aliases, identity_strength
from .project_state import load_project
from .references import SCORE_FIELDS, _load_existing_literature_items, normalize_reference_items
from .state_kernel import atomic_write_json
from .literature_transactions import literature_read_lock, literature_write, verify_literature_commit


REGISTRY_RELATIVE_PATH = "references/literature_work_registry.json"
REGISTRY_SCHEMA = "dpl.literature_work_registry.v3"
CONNECTION_SCHEMA = "dpl.shared_literature_connection.v1"
SHARED_CONTRACT = "dpl.shared_literature_snapshot.v1"
METADATA_CAPABILITY = "literature.metadata.read.v1"
EVIDENCE_CAPABILITY = "literature.evidence.read.v1"
PARSE_REQUIREMENTS_CAPABILITY = "literature.parse_capabilities.read.v1"
SHARED_CAPABILITIES = frozenset({
    METADATA_CAPABILITY, EVIDENCE_CAPABILITY, PARSE_REQUIREMENTS_CAPABILITY,
    "literature.material_request.coordinate.v1",
    "literature.analysis.propose_apply.v1", "literature.review.generate.v1",
})


def _atomic_json(path: Path, payload: Any) -> None:
    atomic_write_json(path, payload)


def _registry_hash(records: list[dict[str, Any]]) -> str:
    encoded = json.dumps(records, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _score_bundle(item: dict[str, Any]) -> dict[str, Any]:
    values = {field: item.get(field) for field in SCORE_FIELDS}
    statuses = dict(item.get("score_status") or {})
    return {
        "values": values,
        "status": {field: statuses.get(field) or ("computed" if value is not None else "not_evaluated") for field, value in values.items()},
        "provenance": deepcopy(item.get("score_provenance") or {}),
        "context_hash": item.get("score_context_hash"),
    }


def registry_record(item: dict[str, Any]) -> dict[str, Any]:
    work_id = str(item.get("work_id") or canonical_work_id(item)).strip()
    record = deepcopy(item)
    record["work_id"] = work_id
    record["canonical_work_id"] = work_id
    return {
        "work_id": work_id,
        "identity_strength": identity_strength(record),
        "identity_aliases": identity_aliases(record),
        "source_types": sorted({str(value.get("source_type") or "") for value in record.get("source_records") or [] if isinstance(value, dict) and value.get("source_type")}),
        "score_bundle": _score_bundle(record),
        "document_parse_count": len(record.get("document_parses") or []),
        "record": record,
    }


def build_literature_registry(items: list[dict[str, Any]]) -> dict[str, Any]:
    explicit_dois: dict[str, str] = {}
    for item in items:
        explicit = str(item.get("work_id") or item.get("canonical_work_id") or "").strip()
        if item.get("work_id") and item.get("canonical_work_id") and item["work_id"] != item["canonical_work_id"]:
            raise ValueError("Literature work identity conflicts with its canonical identity.")
        doi = str(item.get("doi") or "").strip().casefold().removeprefix("https://doi.org/")
        if explicit and doi:
            if explicit in explicit_dois and explicit_dois[explicit] != doi:
                raise ValueError("Duplicate canonical work identity has conflicting DOI values.")
            explicit_dois[explicit] = doi
    normalized = normalize_reference_items(items)
    records = [registry_record(item) for item in normalized if canonical_work_id(item)]
    snapshot_hashes = {
        str(item.get("snapshot_hash"))
        for item in normalized
        if str(item.get("snapshot_hash") or "").strip()
    }
    payload = {
        "schema_version": REGISTRY_SCHEMA,
        "registry_hash": _registry_hash(records),
        "record_count": len(records),
        "snapshot_hash": next(iter(snapshot_hashes)) if len(snapshot_hashes) == 1 else None,
        "records": records,
    }
    _validate_registry(payload)
    return payload


def _validate_registry(payload: dict[str, Any]) -> None:
    if payload.get("schema_version") != REGISTRY_SCHEMA:
        raise ValueError("Incompatible literature registry schema; explicit migration is required.")
    records = payload.get("records")
    if not isinstance(records, list) or any(not isinstance(entry, dict) or not isinstance(entry.get("record"), dict) for entry in records):
        raise ValueError("Invalid literature registry record integrity.")
    if type(payload.get("record_count")) is not int or payload["record_count"] != len(records):
        raise ValueError("Literature registry record count is inconsistent.")
    seen: set[str] = set()
    for entry in records:
        work_id = entry.get("work_id")
        record = entry["record"]
        if not isinstance(work_id, str) or not work_id.strip() or work_id != work_id.strip() or record.get("work_id") != work_id or record.get("canonical_work_id") != work_id:
            raise ValueError("Literature registry identity is inconsistent.")
        if work_id in seen:
            raise ValueError("Duplicate canonical work identity in literature registry.")
        seen.add(work_id)
    if payload.get("registry_hash") != _registry_hash(records):
        raise ValueError("Literature registry integrity changed; repair is required.")


def load_literature_registry(project: str | Path) -> dict[str, Any]:
    state = load_project(project)
    path = state.path / REGISTRY_RELATIVE_PATH
    if not path.is_file():
        return build_literature_registry(_load_existing_literature_items(state.path / "references"))
    return _read_registry_file(path)


def _read_registry_file(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("Cannot read literature registry; repair it before updating the library.") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
        raise ValueError("Invalid literature registry records; compatibility fallback is only allowed when the registry is absent.")
    if any(not isinstance(entry, dict) or not isinstance(entry.get("record"), dict) for entry in payload["records"]):
        raise ValueError("Invalid literature registry record; refusing to silently omit library entries.")
    _validate_registry(payload)
    return payload


@literature_write
def write_literature_registry(project: str | Path, items: list[dict[str, Any]]) -> dict[str, Any]:
    state = load_project(project)
    path = state.path / REGISTRY_RELATIVE_PATH
    if path.is_file():
        _read_registry_file(path)
    payload = build_literature_registry(items)
    _atomic_json(path, payload)
    return {
        "status": "written",
        "path": REGISTRY_RELATIVE_PATH,
        "registry_hash": payload["registry_hash"],
        "record_count": payload["record_count"],
    }


def project_registry_items(project: str | Path) -> list[dict[str, Any]]:
    payload = load_literature_registry(project)
    records: list[dict[str, Any]] = []
    for entry in payload.get("records") or []:
        record = entry.get("record") if isinstance(entry, dict) else None
        if isinstance(record, dict):
            records.append(deepcopy(record))
    return records


@literature_write
def replace_literature_records(project: str | Path, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Commit an already assessed record mutation without reranking the library."""
    state = load_project(project)
    _load_existing_literature_items(state.path / "references")
    registry = build_literature_registry(items)
    _atomic_json(state.path / REGISTRY_RELATIVE_PATH, registry)
    _atomic_json(state.path / "references/literature_items.json", [entry["record"] for entry in registry["records"]])
    from .references import refresh_reference_outputs

    return refresh_reference_outputs(state.path)


def _connection_names(values: Iterable[str]) -> set[str]:
    if not isinstance(values, (list, tuple, set, frozenset)) or any(not isinstance(value, str) or not value.strip() or value != value.strip() for value in values):
        raise ValueError("Connection capabilities and contracts must be explicit names")
    return set(values)


def _connection_producer() -> dict[str, Any]:
    from .runtime_handshake import runtime_identity

    identity = runtime_identity()
    fields = ("source_tree_sha256", "command_registry_sha256", "schema_registry_sha256")
    if any(not isinstance(identity.get(field), str) or not re.fullmatch(r"[a-f0-9]{64}", identity[field]) for field in fields) or not isinstance(identity.get("distribution_version"), str) or not identity["distribution_version"]:
        raise ValueError("Core producer runtime identity is unavailable or incomplete")
    inputs = {field: identity[field] for field in (*fields, "distribution_version")}
    encoded = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        "name": "Draftpaper-loop", "version": identity["distribution_version"],
        "fingerprint": "sha256:" + hashlib.sha256(encoded).hexdigest(),
        "source_tree_sha256": identity["source_tree_sha256"],
        "source_commit": identity.get("source_commit"),
    }


def describe_shared_literature_connection(
    project: str | Path, *, expected_project_id: str | None = None,
    expected_producer_fingerprint: str | None = None,
    required_capabilities: Iterable[str] = (METADATA_CAPABILITY,),
    optional_capabilities: Iterable[str] = (),
    supported_contracts: Iterable[str] = (SHARED_CONTRACT,),
) -> dict[str, Any]:
    """Describe an explicit read-only connection, not an access token or lock update."""
    required = _connection_names(required_capabilities) | {METADATA_CAPABILITY}
    optional = _connection_names(optional_capabilities)
    contracts = _connection_names(supported_contracts)
    if expected_project_id is not None and (not isinstance(expected_project_id, str) or not expected_project_id.strip()):
        raise ValueError("Expected project identity must be explicit")
    if expected_producer_fingerprint is not None and (not isinstance(expected_producer_fingerprint, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", expected_producer_fingerprint)):
        raise ValueError("Expected producer fingerprint must be a SHA-256 identity")
    # Source discovery is explicit and outside the project writer lock. It is
    # never added to ordinary shared reads, status, or page generation.
    producer = _connection_producer()
    snapshot = read_shared_literature_snapshot(project, evidence_work_ids=set())
    missing = sorted(required - SHARED_CAPABILITIES)
    unavailable = sorted(optional - SHARED_CAPABILITIES)
    reason = "contracts_and_identity_match"
    status = "compatible_with_degradation" if unavailable else "compatible"
    if not snapshot.get("project_id"):
        reason = "missing_project_identity"
    elif expected_project_id is not None and snapshot["project_id"] != expected_project_id:
        reason = "project_identity_mismatch"
    elif expected_producer_fingerprint is not None and producer["fingerprint"] != expected_producer_fingerprint:
        reason = "producer_identity_changed"
    elif SHARED_CONTRACT not in contracts:
        reason = "unsupported_shared_contract"
    elif missing:
        reason = "missing_required_capabilities"
    elif snapshot["status"] == "migration_required":
        reason = "migration_required"
    if reason != "contracts_and_identity_match":
        status = "incompatible"
    elif unavailable:
        reason = "optional_capabilities_unavailable"
    return {
        "schema_version": CONNECTION_SCHEMA, "project_id": snapshot["project_id"],
        "project_location": str(Path(project).expanduser().resolve()),
        "producer": producer, "shared_contract": SHARED_CONTRACT,
        "status": status, "reason": reason, "data_status": snapshot["status"],
        "commit_id": snapshot["commit_id"], "registry_hash": snapshot["registry_hash"],
        "capabilities": sorted(SHARED_CAPABILITIES),
        "selected_capabilities": sorted((required | optional) & SHARED_CAPABILITIES) if status != "incompatible" else [],
        "missing_required": missing, "unavailable_optional": unavailable,
        "direct_core_write": False, "scientific_confirmation": "unchanged",
    }


def _connection_anchor(connection: Mapping[str, Any]) -> tuple[str, Path, set[str]]:
    if not isinstance(connection, Mapping) or connection.get("schema_version") != CONNECTION_SCHEMA or connection.get("shared_contract") != SHARED_CONTRACT or connection.get("status") not in ("compatible", "compatible_with_degradation") or connection.get("direct_core_write") is not False or connection.get("scientific_confirmation") != "unchanged":
        raise ValueError("Incompatible shared literature connection")
    location = connection.get("project_location")
    if not isinstance(location, str) or not location or not Path(location).is_absolute():
        raise ValueError("Shared connection location changed or invalid; explicitly reconnect")
    project_id = connection.get("project_id")
    if not isinstance(project_id, str) or not project_id.strip():
        raise ValueError("Shared connection project identity is missing")
    selected = _connection_names(connection.get("selected_capabilities", ()))
    if not selected <= SHARED_CAPABILITIES or METADATA_CAPABILITY not in selected:
        raise ValueError("Connection does not select the required metadata/evidence capability")
    return project_id, Path(location), selected


def _require_inactive_local_location(location: Path) -> None:
    reason = "Previous project location cannot be verified; review the transfer before reconnecting"
    if location.anchor.startswith(("\\\\", "//")) or location.name.casefold() == "project.json":
        raise ValueError(reason)
    try:
        parent = location.parent.resolve(strict=True)
        if parent != location.parent or not parent.is_dir():
            raise ValueError(reason)
    except (OSError, RuntimeError):
        raise ValueError(reason) from None
    try:
        location.lstat()
    except FileNotFoundError:
        return
    except OSError:
        raise ValueError(reason) from None
    raise ValueError("Original project location still exists; reconnect there or derive an independent project")


def reconnect_shared_literature_connection(
    project: str | Path, *, previous_connection: Mapping[str, Any],
    required_capabilities: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Revalidate a saved connection or verify a local directory move without writing either project."""
    project_id, previous, capabilities = _connection_anchor(previous_connection)
    if required_capabilities is not None:
        requested = _connection_names(required_capabilities) | {METADATA_CAPABILITY}
        if not requested <= capabilities:
            raise ValueError("Reconnection cannot expand previously selected capabilities; review the move first")
        capabilities = requested
    producer = previous_connection.get("producer")
    if not isinstance(producer, Mapping) or not isinstance(producer.get("fingerprint"), str):
        raise ValueError("Previous Core producer fingerprint is missing")
    destination = Path(project).expanduser().resolve()
    moving = previous != destination
    if moving:
        if not destination.is_dir():
            raise ValueError("Relocation requires the destination project directory")
        _require_inactive_local_location(previous)

    current = describe_shared_literature_connection(
        destination, expected_project_id=project_id,
        expected_producer_fingerprint=producer["fingerprint"],
        required_capabilities=sorted(capabilities),
    )
    if moving and current["status"] != "incompatible":
        for key in ("commit_id", "registry_hash"):
            prior = previous_connection.get(key)
            if not isinstance(prior, str) or not prior or prior != current[key]:
                raise ValueError("The committed literature has changed or was not recorded; review the transfer")
        _require_inactive_local_location(previous)
    return current


def _check_shared_connection(project: str | Path, connection: Mapping[str, Any], *, evidence: bool, parse_requirements: bool = False) -> None:
    _, location, selected = _connection_anchor(connection)
    if location != Path(project).expanduser().resolve():
        raise ValueError("Shared connection location changed or invalid; explicitly reconnect")
    if evidence and EVIDENCE_CAPABILITY not in selected:
        raise ValueError("Connection does not select the required metadata/evidence capability")
    if parse_requirements and PARSE_REQUIREMENTS_CAPABILITY not in selected:
        raise ValueError("Connection does not select the parse requirements capability")
    producer = connection.get("producer")
    current = _connection_producer()
    if not isinstance(producer, Mapping) or any(producer.get(key) != current[key] for key in ("name", "version", "fingerprint", "source_tree_sha256")):
        raise ValueError("Core producer runtime identity changed; explicitly reconnect")


def read_shared_literature_snapshot(project: str | Path, *, scope: str = "candidates", evidence_work_ids: set[str] | None = None, attachment_read_budget: int | None = None, connection: Mapping[str, Any] | None = None, required_parse_capabilities: Iterable[str] = ()) -> dict[str, Any]:
    """Read one committed Core view; verify evidence without fetch or parsing."""
    return _read_literature_snapshot(project, scope=scope, evidence_work_ids=evidence_work_ids,
                                     attachment_read_budget=attachment_read_budget, connection=connection,
                                     required_parse_capabilities=required_parse_capabilities)


def read_literature_review_snapshot(project: str | Path, *, scope: str = "candidates", work_ids: set[str] | None = None, attachment_read_budget: int | None = None) -> dict[str, Any]:
    """Read a committed display projection; it is not a shared evidence snapshot."""
    return _read_literature_snapshot(project, scope=scope, evidence_work_ids=work_ids,
                                     attachment_read_budget=attachment_read_budget, include_review=True)


def _read_literature_snapshot(project: str | Path, *, scope: str, evidence_work_ids: set[str] | None = None, attachment_read_budget: int | None = None, connection: Mapping[str, Any] | None = None, required_parse_capabilities: Iterable[str] = (), include_review: bool = False) -> dict[str, Any]:
    if scope not in {"candidates", "active", "confirmed"}:
        raise ValueError("Literature scope must be candidates, active or confirmed")
    from .literature_attachment_integrity import attachment_read_budget as validate_budget
    from .document_parse_quality import parse_capability_requirements

    validate_budget(attachment_read_budget)
    requirements = parse_capability_requirements(required_parse_capabilities)
    if requirements and (not isinstance(evidence_work_ids, (set, frozenset)) or not evidence_work_ids):
        raise ValueError("Parse capability demands require explicit selected evidence work IDs")
    if connection is not None:
        _check_shared_connection(project, connection, evidence=evidence_work_ids is None or bool(evidence_work_ids), parse_requirements=bool(requirements))
    with literature_read_lock(project) as root:
        commit = verify_literature_commit(root)
        state = load_project(root)
        if connection is not None and connection.get("project_id") != state.metadata.get("project_id"):
            raise ValueError("Shared connection project identity mismatch; explicitly reconnect")
        registry = load_literature_registry(root)
        if registry.get("schema_version") != REGISTRY_SCHEMA:
            raise ValueError("Incompatible literature registry schema")
        if registry.get("registry_hash") != _registry_hash(registry["records"]):
            raise ValueError("Literature registry integrity changed")
        items = [deepcopy(entry["record"]) for entry in registry["records"]]
        from .literature_membership import apply_membership_states, literature_membership

        membership = literature_membership(root, project_id=str(state.metadata.get("project_id") or ""), items=items)
        apply_membership_states(items, membership, root=root)
        read_status = "available" if commit.get("status") == "complete" else "migration_required"
        if scope == "active":
            active_ids = set(membership["active_work_ids"])
            items = [item for item in items if item.get("work_id") in active_ids]
            if membership["admission"]["status"] != "valid" and read_status == "available":
                read_status = "awaiting_admission"
        elif scope == "confirmed":
            if membership["confirmation"]["status"] != "confirmed":
                if read_status == "available":
                    read_status = "awaiting_confirmation"
                items = []
            else:
                accepted = set(membership["confirmed_work_ids"])
                items = [item for item in items if item.get("work_id") in accepted]
        from .literature_read_policy import REVIEW_INPUT_CONTRACT, literature_read_projections

        # Resolve dependencies against the complete candidate context before
        # projecting a smaller scope, so cross-work references stay meaningful.
        all_items = [deepcopy(entry["record"]) for entry in registry["records"]]
        apply_membership_states(all_items, membership, root=root)
        selected_ids = {item["work_id"] for item in items}
        if evidence_work_ids is not None:
            if not isinstance(evidence_work_ids, (set, frozenset)) or any(not isinstance(value, str) or not value for value in evidence_work_ids) or not evidence_work_ids <= selected_ids:
                raise ValueError("Unknown or invalid evidence selection for this literature scope")
        evidence_ids = selected_ids if evidence_work_ids is None else evidence_work_ids
        readable = []
        if selected_ids:
            evidence, review = literature_read_projections(
                root, all_items, selected_work_ids=evidence_ids, membership=membership,
                attachment_read_budget=attachment_read_budget, required_parse_capabilities=requirements,
                include_review=include_review,
            )
            readable = review if include_review else evidence
        items = [item for item in readable if item["work_id"] in selected_ids]
        return {
            "schema_version": REVIEW_INPUT_CONTRACT if include_review else SHARED_CONTRACT,
            "producer": "Draftpaper-loop",
            "project_id": state.metadata.get("project_id"),
            "scope": scope,
            "status": read_status,
            "commit_id": commit.get("commit_id"),
            "registry_hash": registry.get("registry_hash"),
            "snapshot_hash": registry.get("snapshot_hash"),
            "membership": membership,
            "items": items,
        }
