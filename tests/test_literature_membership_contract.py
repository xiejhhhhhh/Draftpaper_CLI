import json
from copy import deepcopy
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator, ValidationError


def _snapshot():
    return {
        "schema_version": "dpl.shared_literature_snapshot.v1", "producer": "Draftpaper-loop",
        "project_id": "fixture", "scope": "active", "status": "available", "commit_id": None,
        "registry_hash": None, "snapshot_hash": None,
        "membership": {
            "admission": {"status": "valid", "reason": "explicit_admission_receipt", "receipt_hash": "sha256:" + "a" * 64},
            "confirmation": {"status": "not_established", "reason": "confirmation_receipt_missing", "receipt_hash": None},
            "active_work_ids": ["doi:10.1000/contract"], "confirmed_work_ids": [],
            "decisions": {"doi:10.1000/contract": "accepted"},
        },
        "items": [{"work_id": "doi:10.1000/contract", "canonical_work_id": "doi:10.1000/contract", "title": "Contract fixture",
                   "core_review_state": {"admission": "accepted", "confirmation": "not_established", "deep_reading": "not_established"}}],
    }


@pytest.mark.parametrize("damage", ["admission_status", "confirmation_status", "record_state", "duplicate_active", "receipt_hash"])
def test_shared_schema_validates_optional_receipt_state_instead_of_accepting_arbitrary_flags(damage):
    resource = files("draftpaper_cli").joinpath("resources/schemas/shared_literature_snapshot_v1.json")
    schema = json.loads(resource.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    valid = _snapshot()
    validator.validate(valid)
    invalid = deepcopy(valid)
    if damage == "admission_status":
        invalid["membership"]["admission"]["status"] = "active_file_exists"
    elif damage == "confirmation_status":
        invalid["membership"]["confirmation"]["status"] = "pdf_exists"
    elif damage == "record_state":
        invalid["items"][0]["core_review_state"]["deep_reading"] = "parsed"
    elif damage == "duplicate_active":
        invalid["membership"]["active_work_ids"] *= 2
    else:
        invalid["membership"]["admission"]["receipt_hash"] = "not-a-content-hash"
    with pytest.raises(ValidationError):
        validator.validate(invalid)


def test_shared_schema_keeps_older_snapshots_without_optional_membership_readable():
    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/shared_literature_snapshot_v1.json").read_text(encoding="utf-8"))
    snapshot = _snapshot()
    snapshot.pop("membership")
    snapshot["items"][0].pop("core_review_state")
    Draft202012Validator(schema).validate(snapshot)


@pytest.mark.parametrize("contract", ["shared_literature_snapshot", "literature_review_model"])
def test_read_contract_rejects_malformed_admission_assessment(contract):
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    snapshot = _snapshot()
    document = snapshot if contract == "shared_literature_snapshot" else build_review_model_from_snapshot(snapshot)
    document["items"][0]["admission_assessment"] = {
        "decision": "html_says_ok", "reason": "Untrusted text", "source": "html_guess",
        "receipt_hash": "not-a-content-hash",
    }
    schema = json.loads(files("draftpaper_cli").joinpath(f"resources/schemas/{contract}_v1.json").read_text(encoding="utf-8"))
    with pytest.raises(ValidationError):
        Draft202012Validator(schema).validate(document)
