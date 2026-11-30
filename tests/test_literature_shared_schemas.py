import json
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator

from draftpaper_cli.literature_review_model import build_review_model_from_snapshot
from draftpaper_cli.schema_registry import schema_family
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs
from draftpaper_cli.literature_repository import read_shared_literature_snapshot


@pytest.mark.parametrize("family", ["literature_review_model", "shared_literature_snapshot", "literature_transaction", "literature_commit"])
def test_shared_literature_contracts_are_registered_packaged_schemas(family):
    identifier = f"dpl.{family}.v1"
    assert schema_family(identifier) == family
    resource = files("draftpaper_cli").joinpath(f"resources/schemas/{family}_v1.json")
    schema = json.loads(resource.read_text(encoding="utf-8"))
    assert schema["$id"] == identifier
    Draft202012Validator.check_schema(schema)


def test_review_schema_validates_actual_model_and_rejects_missing_states():
    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/literature_review_model_v1.json").read_text(encoding="utf-8"))
    model = build_review_model_from_snapshot({"schema_version": "dpl.shared_literature_snapshot.v1", "project_id": "project", "scope": "candidates", "status": "available", "items": [{"work_id": "one", "title": "One paper"}]})
    validator = Draft202012Validator(schema)
    validator.validate(model)
    del model["items"][0]["states"]
    assert list(validator.iter_errors(model))


def test_actual_pending_confirmed_read_keeps_the_shared_contract(tmp_path):
    root = create_project(root=tmp_path, idea="Shared pending contract", field="science").path
    write_reference_outputs(root, [{"title": "Manual evidence", "reference_origin": "manual"}])
    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/shared_literature_snapshot_v1.json").read_text(encoding="utf-8"))
    snapshot = read_shared_literature_snapshot(root, scope="confirmed")
    Draft202012Validator(schema).validate(snapshot)
    assert snapshot["status"] == "awaiting_confirmation"
    assert snapshot["items"] == []


@pytest.mark.parametrize("family", ["literature_migration_preview", "literature_migration_receipt", "literature_migration_archive"])
def test_bounded_migration_contracts_have_packaged_v2_schemas(family):
    identifier = f"dpl.{family}.v2"
    assert schema_family(identifier) == family
    schema = json.loads(files("draftpaper_cli").joinpath(f"resources/schemas/{family}_v2.json").read_text(encoding="utf-8"))
    assert schema["$id"] == identifier
    Draft202012Validator.check_schema(schema)
