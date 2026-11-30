"""Read-only admission and confirmation facts shared by Core projections."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .literature_admission import _hash_value, _packet_hash, _role_summary
from .literature_research_queries import METHOD, has_research_scope, method_citation_allowed, scoped_identity_verified
from .literature_teaching_corpus import build_literature_teaching_corpus


def _document(root: Path, name: str) -> dict[str, Any]:
    path = root / "references" / name
    if not path.exists():
        return {}
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Unsafe literature membership contract path")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read literature membership contract: {name}") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Invalid literature membership contract: {name}")
    return value


def _key(row: Mapping[str, Any]) -> str:
    return str(row.get("bibtex_key") or row.get("citation_key") or "").strip()


def _identity(row: Mapping[str, Any]) -> str:
    return str(row.get("canonical_work_id") or row.get("work_id") or "").strip()


def _rows(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError("Invalid literature membership rows")
    return value


def _unique_rows(value: Any) -> dict[str, dict[str, Any]]:
    rows = _rows(value)
    by_key = {_key(row): row for row in rows}
    if "" in by_key or len(by_key) != len(rows):
        raise ValueError("Missing or duplicate literature membership citation key")
    return by_key


def _keys(value: Any) -> set[str]:
    if not isinstance(value, list) or any(not isinstance(key, str) or not key.strip() for key in value):
        raise ValueError("Invalid literature membership key set")
    if len(set(value)) != len(value):
        raise ValueError("Duplicate literature membership key")
    return set(value)


def _admission(root: Path, project_id: str, items: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    active = _document(root, "active_literature.json")
    receipt = _document(root, "literature_admission_receipt.json")
    packet = _document(root, "literature_admission_packet.json")
    if not active and not receipt:
        return {"status": "not_established", "reason": "admission_not_recorded", "receipt_hash": None}, {}
    invalid = {"status": "invalid", "reason": "admission_contract_mismatch", "receipt_hash": None}
    if not receipt:
        return {**invalid, "reason": "admission_receipt_missing"}, {}
    if (active.get("schema_version") != "dpl.active_literature.v1" or active.get("status") != "active"
            or receipt.get("schema_version") != "dpl.literature_admission_receipt.v1" or receipt.get("status") != "activated"
            or packet.get("schema_version") != "dpl.literature_admission_packet.v1"):
        return invalid, {}
    if any(value.get("project_id") != project_id for value in (active, receipt, packet)):
        return {**invalid, "reason": "admission_project_mismatch"}, {}
    packet_hash = _packet_hash(packet)
    if (not packet_hash or packet.get("packet_hash") != packet_hash
            or receipt.get("receipt_hash") != _hash_value(receipt)
            or any(value.get("admission_packet_hash") != packet_hash for value in (active, receipt))
            or not active.get("decision_hash") or receipt.get("decision_hash") != active.get("decision_hash")
            or any(value.get("source_binding") != packet.get("source_binding") for value in (active, receipt))
            or receipt.get("active_literature") != "references/active_literature.json"):
        return invalid, {}
    try:
        candidates = _unique_rows(packet.get("candidates"))
        admitted = _unique_rows(active.get("items"))
        current = _unique_rows(items)
        usage = _unique_rows(_document(root, "reference_usage_plan.json").get("entries"))
        accepted = _keys(receipt.get("accepted_citation_keys"))
        excluded = _keys(receipt.get("excluded_citation_keys"))
        deferred = _keys(receipt.get("deferred_citation_keys"))
        if (not accepted or set(admitted) != accepted or accepted & excluded or accepted & deferred or excluded & deferred
                or accepted | excluded | deferred != set(candidates)
                or type(packet.get("candidate_count")) is not int or packet["candidate_count"] != len(candidates)):
            return invalid, {}
        identities: set[str] = set()
        decisions: dict[str, str] = {}
        for key, candidate in candidates.items():
            work_id = _identity(candidate)
            row = current.get(key)
            if not work_id or row is None or _identity(row) != work_id or work_id in identities:
                return {**invalid, "reason": "admission_identity_mismatch"}, {}
            identities.add(work_id)
            decisions[work_id] = "accepted" if key in accepted else "excluded" if key in excluded else "deferred"
            if key in accepted:
                recorded = admitted[key]
                if (_identity(recorded) != work_id or recorded.get("admission_state") != "accepted"
                        or (recorded.get("work_id") and recorded["work_id"] != work_id)):
                    return {**invalid, "reason": "admission_identity_mismatch"}, {}
                if key not in usage or _role_summary(usage[key]) != candidate.get("role_summary"):
                    return {**invalid, "reason": "admission_scientific_role_changed"}, {}
                if (row.get("research_evidence_scope") or "") != (candidate.get("research_evidence_scope") or ""):
                    return {**invalid, "reason": "admission_scientific_role_changed"}, {}
                if has_research_scope(row) and not (scoped_identity_verified(row) and scoped_identity_verified(recorded)):
                    return {**invalid, "reason": "admission_identity_mismatch"}, {}
                if row.get("research_evidence_scope") == METHOD and (
                    recorded.get("research_evidence_scope") != METHOD
                    or not method_citation_allowed(recorded.get("admission_roles"))
                    or not method_citation_allowed(usage[key])
                ):
                    return {**invalid, "reason": "admission_scientific_role_changed"}, {}
                for field in ("candidate_state", "gate_state", "citation_eligibility"):
                    default = "unknown" if field == "candidate_state" else ""
                    current_gate = str(row.get(field) or default).strip().casefold()
                    reviewed_gate = str(candidate.get(field) or default).strip().casefold()
                    if current_gate != reviewed_gate:
                        return {**invalid, "reason": "admission_scientific_gate_changed"}, {}
        if not receipt.get("active_literature_hash"):
            return {**invalid, "reason": "admission_active_binding_missing"}, {}
        if receipt["active_literature_hash"] != _hash_value(active):
            return {**invalid, "reason": "admission_active_content_mismatch"}, {}
        return {"status": "valid", "reason": "explicit_admission_receipt", "receipt_hash": receipt["receipt_hash"]}, decisions
    except (ValueError, TypeError):
        return invalid, {}


def literature_membership(root: Path, *, project_id: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Verify current receipts without writing, fetching or parsing materials."""
    admission, decisions = _admission(root, project_id, items)
    active_ids = sorted(work_id for work_id, decision in decisions.items() if decision == "accepted")
    confirmation: dict[str, Any] = {"status": "not_established", "reason": "confirmation_receipt_missing", "receipt_hash": None}
    confirmed_ids: list[str] = []
    receipt = _document(root, "literature_confirmation_receipt.json")
    if receipt:
        confirmation = {"status": "stale", "reason": "confirmation_receipt_stale_or_invalid", "receipt_hash": None}
        legacy = not (root / "references/literature_admission_receipt.json").exists() or admission["reason"] == "admission_active_binding_missing"
        if (admission["status"] == "valid" or legacy) and receipt.get("project_id") == project_id and receipt.get("decision") == "accepted":
            corpus = build_literature_teaching_corpus(root)
            works = corpus.get("accepted_works") or []
            current = {_key(row): _identity(row) for row in items}
            # The verified corpus binds bibliography identities; Core work IDs
            # use a different title/arXiv spelling. Join its exact citation keys
            # to current, admission-checked Core identities without renaming them.
            ids = {current.get(_key(row), "") for row in works}
            matching = (bool(works) and "" not in ids and len(ids) == len(works)
                        and len({_key(row) for row in works}) == len(works)
                        and len({_identity(row) for row in works}) == len(works)
                        and all(_identity(row) for row in works))
            if legacy and matching and corpus.get("corpus_status") == "confirmed" and corpus.get("project_id") == project_id:
                # A current explicit Core confirmation is stronger evidence
                # than a legacy active file alone; never synthesize a receipt.
                decisions = {work_id: "accepted" for work_id in ids}
                active_ids = sorted(ids)
                admission = {"status": "valid", "reason": "explicit_legacy_confirmation_receipt", "receipt_hash": corpus["confirmation_receipt_hash"]}
            if matching and corpus.get("corpus_status") == "confirmed" and corpus.get("project_id") == project_id and ids == set(active_ids):
                confirmed_ids = sorted(ids)
                confirmation = {"status": "confirmed", "reason": corpus["confirmation_source"], "receipt_hash": corpus["confirmation_receipt_hash"]}
    return {"admission": admission, "confirmation": confirmation, "active_work_ids": active_ids, "confirmed_work_ids": confirmed_ids, "decisions": decisions}


def _admission_assessments(root: Path, membership: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Project already-validated decisions, fencing the reread against their receipt."""
    descriptor = membership["admission"]
    if descriptor.get("status") != "valid" or descriptor.get("reason") != "explicit_admission_receipt":
        return {}
    receipt = _document(root, "literature_admission_receipt.json")
    active = _document(root, "active_literature.json")
    if (receipt.get("receipt_hash") != descriptor.get("receipt_hash")
            or receipt.get("receipt_hash") != _hash_value(receipt)
            or receipt.get("active_literature_hash") != _hash_value(active)):
        raise ValueError("Admission rationale changed during the shared read")
    assessments = {}
    for key, row in _unique_rows(active.get("items")).items():
        assessments[key] = {"decision": "accepted", "reason": str(row.get("admission_reason") or "")}
    summary = active.get("admission_summary") or {}
    if not isinstance(summary, Mapping):
        raise ValueError("Invalid admission rationale summary")
    for name, decision in (("excluded", "excluded"), ("deferred", "deferred")):
        for key, row in _unique_rows(summary.get(name, [])).items():
            if key in assessments:
                raise ValueError("Conflicting admission rationale subjects")
            assessments[key] = {"decision": decision, "reason": str(row.get("reason") or "")}
    return assessments


def apply_membership_states(items: list[dict[str, Any]], membership: Mapping[str, Any], *, root: Path | None = None) -> None:
    """Decorate a read-only copy, overriding untrusted legacy state flags."""
    confirmed = set(membership["confirmed_work_ids"])
    active = set(membership["active_work_ids"])
    assessments = _admission_assessments(root, membership) if root is not None else {}
    for item in items:
        work_id = _identity(item)
        item.pop("admission_assessment", None)
        item["core_review_state"] = {
            "admission": membership["decisions"].get(work_id, "unverified" if membership["admission"]["status"] == "invalid" else "not_established"),
            "confirmation": "confirmed" if work_id in confirmed else "stale" if work_id in active and membership["confirmation"]["status"] == "stale" else "not_established",
            "deep_reading": "not_established",
        }
        assessment = assessments.get(_key(item))
        # These reasons may quote source material. Do not restore them after
        # the shared body policy has removed restricted or unverified analysis.
        readable = item.get("evidence_access") not in {"metadata_only", "not_requested"} and not item.get("evidence_issues")
        if assessment and readable and assessment["decision"] == item["core_review_state"]["admission"]:
            item["admission_assessment"] = {**assessment, "source": "verified_core_receipt",
                                          "receipt_hash": membership["admission"]["receipt_hash"]}
