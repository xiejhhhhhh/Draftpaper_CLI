from __future__ import annotations

import json
from copy import deepcopy

import pytest

from draftpaper_cli.literature_admission import activate_literature_corpus, build_literature_admission_packet
from draftpaper_cli.literature_confirmation import build_literature_confirmation_packet, confirm_literature_corpus
from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot
from draftpaper_cli.literature_review_model import build_literature_review_model
from draftpaper_cli.literature_transactions import literature_transaction
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import refresh_reference_outputs, write_reference_outputs


def _write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Receipt-derived literature membership", field="science").path
    write_reference_outputs(root, [
        {"bibtex_key": "One2024", "title": "One scientific paper", "doi": "10.1000/membership-one", "reference_origin": "manual"},
        {"bibtex_key": "Two2024", "title": "Another scientific paper", "doi": "10.1000/membership-two", "reference_origin": "manual"},
    ])
    with literature_transaction(root):
        _write(root / "references/reference_usage_plan.json", {"entries": [
            {"citation_key": row["bibtex_key"], "citation_role": "method_or_tool_background", "target_section": "methods", "citation_intent": "Defines the method context"}
            for row in project_registry_items(root)
        ]})
    return root


def _activate(root):
    prepared = build_literature_admission_packet(root)
    packet = json.loads((root / "references/literature_admission_packet.json").read_text(encoding="utf-8"))
    decision = root / "decisions.json"
    _write(decision, {
        "schema_version": "dpl.literature_admission_decisions.v1", "packet_hash": prepared["packet_hash"],
        "decisions": [{"citation_key": row["citation_key"], "decision": "accept" if index == 0 else "defer", "reason": "Explicit fixture decision with a documented scientific role", "gate_override": True}
                      for index, row in enumerate(packet["candidates"])],
    })
    activate_literature_corpus(root, packet_hash=prepared["packet_hash"], decision_file=str(decision))
    return packet["candidates"][0]["canonical_work_id"]


def test_active_file_without_admission_receipt_is_not_verified_membership(tmp_path):
    root = _project(tmp_path)
    with literature_transaction(root):
        _write(root / "references/active_literature.json", {
            "schema_version": "dpl.active_literature.v1", "status": "active",
            "items": project_registry_items(root),
        })
    result = read_shared_literature_snapshot(root, scope="active")
    assert result["items"] == []
    assert result["status"] == "awaiting_admission"
    assert result["membership"]["admission"]["reason"] == "admission_receipt_missing"


def test_valid_admission_is_shared_and_does_not_imply_confirmation(tmp_path):
    from draftpaper_cli.literature_admission import _hash_value

    root = _project(tmp_path)
    accepted_id = _activate(root)
    persisted = json.loads((root / "references/active_literature.json").read_text(encoding="utf-8"))
    receipt = json.loads((root / "references/literature_admission_receipt.json").read_text(encoding="utf-8"))
    assert receipt["active_literature_hash"] == _hash_value(persisted)
    snapshot = read_shared_literature_snapshot(root)
    active = read_shared_literature_snapshot(root, scope="active")
    assert [row["work_id"] for row in active["items"]] == [accepted_id]
    states = {row["work_id"]: row["core_review_state"] for row in snapshot["items"]}
    assert states[accepted_id]["admission"] == "accepted"
    assert states[accepted_id]["confirmation"] == "not_established"
    assert {row["admission"] for row in states.values()} == {"accepted", "deferred"}
    model = build_literature_review_model(root)
    assert next(row for row in model["items"] if row["work_id"] == accepted_id)["states"]["admission"] == "accepted"


def test_verified_admission_reasons_reach_the_review_without_repeating_screening(tmp_path):
    root = _project(tmp_path)
    accepted = _activate(root)
    before = {name: (root / "references" / name).read_bytes() for name in (
        "literature_items.json", "literature_work_registry.json", "active_literature.json",
        "literature_admission_receipt.json",
    )}
    model = build_literature_review_model(root)
    current = next(row for row in model["items"] if row["work_id"] == accepted)
    assessment = current.get("admission_assessment") or {}
    assert assessment.get("decision") == "accepted"
    assert assessment["reason"]["en"] == "Explicit fixture decision with a documented scientific role"
    assert assessment["source"] == "verified_core_receipt"
    assert {row["admission_assessment"]["decision"] for row in model["items"]} == {"accepted", "deferred"}
    from importlib.resources import files
    from jsonschema import Draft202012Validator

    for contract, document in (("literature_review_model", model),
                               ("shared_literature_snapshot", read_shared_literature_snapshot(root))):
        schema = json.loads(files("draftpaper_cli").joinpath(f"resources/schemas/{contract}_v1.json").read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(document)
    assert all((root / "references" / name).read_bytes() == value for name, value in before.items())
    refresh_reference_outputs(root)
    html = (root / "references/review/index.html").read_text(encoding="utf-8")
    assert "Explicit fixture decision with a documented scientific role" in html
    assert "待 Agent 补充判断依据" not in html


def test_admission_rationale_does_not_leak_through_metadata_only_snapshot(tmp_path):
    root = _project(tmp_path)
    _activate(root)
    snapshot = read_shared_literature_snapshot(root, evidence_work_ids=set())
    assert "Explicit fixture decision" not in json.dumps(snapshot)
    assert all(not row.get("admission_assessment", {}).get("reason") for row in snapshot["items"])


def test_tampered_active_reason_cannot_become_a_displayed_judgment(tmp_path):
    root = _project(tmp_path)
    _activate(root)
    path = root / "references/active_literature.json"
    with literature_transaction(root):
        active = json.loads(path.read_text(encoding="utf-8"))
        active["items"][0]["admission_reason"] = "UNVERIFIED REASON AFTER AUTHOR EDIT"
        _write(path, active)
    model = build_literature_review_model(root)
    assert not any(row.get("admission_assessment") for row in model["items"])
    assert "UNVERIFIED REASON" not in json.dumps(model)


def test_imported_admission_assessment_is_not_a_core_decision(tmp_path):
    from draftpaper_cli.literature_repository import replace_literature_records

    root = _project(tmp_path)
    rows = project_registry_items(root)
    rows[0]["admission_assessment"] = {"decision": "accepted", "reason": "UNTRUSTED IMPORTED DECISION"}
    replace_literature_records(root, rows)
    model = build_literature_review_model(root)
    assert "UNTRUSTED IMPORTED DECISION" not in json.dumps(model)
    assert all(not row.get("admission_assessment") for row in model["items"])


def test_admission_rationale_does_not_bypass_a_later_source_revocation(tmp_path):
    from draftpaper_cli.literature_repository import replace_literature_records

    root = _project(tmp_path)
    accepted = _activate(root)
    rows = project_registry_items(root)
    row = next(row for row in rows if row["work_id"] == accepted)
    row["source_records"] = [{"source_type": "local_import", "source_id": "restricted", "file_id": "pdf-one"}]
    with literature_transaction(root):
        _write(root / "references/literature_source_registry.json", {
            "schema_version": "dpl.literature_source_registry.v1", "source_count": 1,
            "sources": [{"source_id": "restricted", "retention_policy": "retain_only"}],
        })
    replace_literature_records(root, rows)
    shared = next(row for row in read_shared_literature_snapshot(root)["items"] if row["work_id"] == accepted)
    assert shared["evidence_access"] == "metadata_only"
    assert "Explicit fixture decision" not in json.dumps(shared)
    assert not shared.get("admission_assessment")


def test_title_only_admission_uses_core_identity_not_legacy_registry_alias(tmp_path):
    root = create_project(root=tmp_path, idea="Title-only shared membership", field="social science").path
    write_reference_outputs(root, [{"title": "Digital village development", "reference_origin": "manual"}])
    canonical_id = project_registry_items(root)[0]["work_id"]
    accepted_id = _activate(root)
    active = read_shared_literature_snapshot(root, scope="active")
    assert accepted_id == canonical_id
    assert active["status"] == "available"
    assert [row["work_id"] for row in active["items"]] == [canonical_id]


@pytest.mark.parametrize("damage", ["foreign_project", "receipt_hash", "duplicate_work", "unknown_work", "packet_hash"])
def test_active_membership_requires_matching_valid_receipt_packet_and_registry(tmp_path, damage):
    root = _project(tmp_path)
    _activate(root)
    relative = "literature_admission_receipt.json" if damage in {"foreign_project", "receipt_hash"} else "active_literature.json"
    path = root / "references" / relative
    with literature_transaction(root):
        value = json.loads(path.read_text(encoding="utf-8"))
        if damage == "foreign_project":
            value["project_id"] = "different-project"
        elif damage == "receipt_hash":
            value["receipt_hash"] = "sha256:" + "0" * 64
        elif damage == "duplicate_work":
            value["items"].append(deepcopy(value["items"][0]))
        elif damage == "unknown_work":
            value["items"][0]["canonical_work_id"] = "doi:10.1000/not-in-registry"
            value["items"][0]["work_id"] = "doi:10.1000/not-in-registry"
        else:
            value["admission_packet_hash"] = "sha256:" + "1" * 64
        _write(path, value)
    result = read_shared_literature_snapshot(root, scope="active")
    assert result["items"] == []
    assert result["status"] == "awaiting_admission"
    assert result["membership"]["admission"]["status"] == "invalid"


def test_confirmation_state_comes_from_current_corpus_not_record_flags(tmp_path):
    root = _project(tmp_path)
    accepted_id = _activate(root)
    prepared = build_literature_confirmation_packet(root)
    confirm_literature_corpus(root, packet_hash=prepared["packet_hash"])
    before = (root / "references/literature_work_registry.json").read_bytes()
    model = build_literature_review_model(root)
    accepted = next(row for row in model["items"] if row["work_id"] == accepted_id)
    assert accepted["states"]["confirmation"] == "confirmed"
    assert accepted["states"]["deep_reading"] == "not_established"
    assert [row["work_id"] for row in read_shared_literature_snapshot(root, scope="confirmed")["items"]] == [accepted_id]
    assert (root / "references/literature_work_registry.json").read_bytes() == before


def test_shared_selection_does_not_promote_candidate_to_confirmed(tmp_path):
    root = _project(tmp_path)
    accepted_id = _activate(root)
    candidates = read_shared_literature_snapshot(root, evidence_work_ids=set())
    all_ids = {row["work_id"] for row in candidates["items"]}
    deferred_id = (all_ids - {accepted_id}).pop()
    before = {path.name: path.read_bytes() for path in (root / "references").glob("*.json")}
    selection = root / "guidance/learning/literature/selection.json"
    selection.parent.mkdir(parents=True)
    _write(selection, {"work_ids": sorted(all_ids), "learning_status": "completed"})
    pending = read_shared_literature_snapshot(root, scope="confirmed", evidence_work_ids=set())
    assert pending["status"] == "awaiting_confirmation" and pending["items"] == []
    assert {path.name: path.read_bytes() for path in (root / "references").glob("*.json")} == before

    prepared = build_literature_confirmation_packet(root)
    confirm_literature_corpus(root, packet_hash=prepared["packet_hash"])
    protected = {path.name: path.read_bytes() for path in (root / "references").glob("*.json")}
    candidates = read_shared_literature_snapshot(root, evidence_work_ids=set())
    confirmed = read_shared_literature_snapshot(root, scope="confirmed", evidence_work_ids=set())
    assert len(candidates["items"]) == 2
    assert [row["work_id"] for row in confirmed["items"]] == [accepted_id]
    common = next(row for row in candidates["items"] if row["work_id"] == accepted_id)
    for field in ("title", "doi", "citation_weight", "relevance_score", "journal_score",
                  "score_status", "score_provenance", "core_review_state", "source_records"):
        assert common.get(field) == confirmed["items"][0].get(field)
    with pytest.raises(ValueError, match="selection"):
        read_shared_literature_snapshot(root, scope="confirmed", evidence_work_ids={deferred_id})
    assert {path.name: path.read_bytes() for path in (root / "references").glob("*.json")} == protected
    assert json.loads(selection.read_text())["work_ids"] == sorted(all_ids)


def test_unrelated_projection_rebuild_preserves_valid_admission(tmp_path):
    root = _project(tmp_path)
    accepted_id = _activate(root)
    refresh_reference_outputs(root)
    assert [row["work_id"] for row in read_shared_literature_snapshot(root, scope="active")["items"]] == [accepted_id]
    stored = json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))
    assert stored["items"] == build_literature_review_model(root)["items"]


def test_metric_observation_update_does_not_reopen_scientific_confirmation(tmp_path):
    from draftpaper_cli.literature_repository import replace_literature_records
    from draftpaper_cli.literature_metrics import citation_metric_fields

    root = _project(tmp_path)
    accepted_id = _activate(root)
    prepared = build_literature_confirmation_packet(root)
    confirm_literature_corpus(root, packet_hash=prepared["packet_hash"])
    receipt = (root / "references/literature_confirmation_receipt.json").read_bytes()
    rows = project_registry_items(root)
    row = next(row for row in rows if row["work_id"] == accepted_id)
    metric = citation_metric_fields(37, "openalex", "cited_by_count", "2026-10-11T07:00:00+00:00")
    row["citation_count"] = metric["citation_count"]
    row["field_provenance"]["citation_count"] = metric["field_provenance"]["citation_count"]
    replace_literature_records(root, rows)
    current = read_shared_literature_snapshot(root, scope="confirmed")
    assert current["status"] == "available"
    assert [row["work_id"] for row in current["items"]] == [accepted_id]
    assert (root / "references/literature_confirmation_receipt.json").read_bytes() == receipt


def test_scientific_role_change_invalidates_confirmation_without_deleting_records(tmp_path):
    root = _project(tmp_path)
    _activate(root)
    prepared = build_literature_confirmation_packet(root)
    confirm_literature_corpus(root, packet_hash=prepared["packet_hash"])
    with literature_transaction(root):
        path = root / "references/reference_usage_plan.json"
        usage = json.loads(path.read_text(encoding="utf-8"))
        usage["entries"][0]["citation_intent"] = "A changed scientific evidence role"
        _write(path, usage)
    snapshot = read_shared_literature_snapshot(root, scope="confirmed")
    assert snapshot["items"] == [] and snapshot["status"] == "awaiting_confirmation"
    assert len(read_shared_literature_snapshot(root)["items"]) == 2
    assert snapshot["membership"]["confirmation"]["status"] != "confirmed"


def test_legacy_membership_with_explicit_current_core_confirmation_remains_readable(tmp_path):
    root = _project(tmp_path)
    with literature_transaction(root):
        _write(root / "references/active_literature_1.json", {"items": project_registry_items(root)})
    prepared = build_literature_confirmation_packet(root)
    confirm_literature_corpus(root, packet_hash=prepared["packet_hash"])
    snapshot = read_shared_literature_snapshot(root, scope="confirmed")
    assert snapshot["status"] == "available" and len(snapshot["items"]) == 2
    assert snapshot["membership"]["admission"]["reason"] == "explicit_legacy_confirmation_receipt"
    assert all(row["core_review_state"]["confirmation"] == "confirmed" for row in snapshot["items"])


def test_current_scientific_gate_change_does_not_reuse_old_admission(tmp_path):
    from draftpaper_cli.literature_repository import replace_literature_records

    root = _project(tmp_path)
    accepted_id = _activate(root)
    rows = project_registry_items(root)
    next(row for row in rows if row["work_id"] == accepted_id)["candidate_state"] = "quarantined"
    replace_literature_records(root, rows)
    result = read_shared_literature_snapshot(root, scope="active")
    assert result["items"] == [] and result["status"] == "awaiting_admission"
    assert result["membership"]["admission"]["reason"] == "admission_scientific_gate_changed"


@pytest.mark.parametrize("field", ["admission_reason", "admission_gate_override"])
def test_active_scientific_decision_content_is_bound_to_its_receipt(tmp_path, field):
    root = _project(tmp_path)
    _activate(root)
    with literature_transaction(root):
        path = root / "references/active_literature.json"
        active = json.loads(path.read_text(encoding="utf-8"))
        active["items"][0][field] = "An unreviewed replacement reason" if field == "admission_reason" else False
        _write(path, active)
    result = read_shared_literature_snapshot(root, scope="active")
    assert result["items"] == [] and result["status"] == "awaiting_admission"
    assert result["membership"]["admission"]["reason"] == "admission_active_content_mismatch"


@pytest.mark.parametrize("confirmed", [False, True])
def test_older_admission_content_binding_is_not_silently_fabricated(tmp_path, confirmed):
    from draftpaper_cli.literature_admission import _hash_value

    root = _project(tmp_path)
    _activate(root)
    if confirmed:
        prepared = build_literature_confirmation_packet(root)
        confirm_literature_corpus(root, packet_hash=prepared["packet_hash"])
    with literature_transaction(root):
        path = root / "references/literature_admission_receipt.json"
        receipt = json.loads(path.read_text(encoding="utf-8"))
        receipt.pop("active_literature_hash", None)
        receipt["receipt_hash"] = _hash_value(receipt)
        _write(path, receipt)
    before = path.read_bytes()
    result = read_shared_literature_snapshot(root, scope="active")
    if confirmed:
        assert result["status"] == "available" and len(result["items"]) == 1
        assert result["membership"]["admission"]["reason"] == "explicit_legacy_confirmation_receipt"
    else:
        assert result["status"] == "awaiting_admission" and not result["items"]
        assert result["membership"]["admission"]["reason"] == "admission_active_binding_missing"
    assert path.read_bytes() == before
