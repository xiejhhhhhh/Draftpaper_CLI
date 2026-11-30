import json
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator, ValidationError

from draftpaper_cli.schema_registry import schema_family


def _schema():
    resource = files("draftpaper_cli").joinpath("resources/schemas/literature_analysis_binding_v1.json")
    schema = json.loads(resource.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    assert schema_family(schema["$id"]) == "literature_analysis_binding"
    return Draft202012Validator(schema)


def test_analysis_binding_is_an_installed_versioned_contract():
    from draftpaper_cli.literature_analysis_dependencies import prepare_analysis_binding

    snapshot = {"schema_version": "dpl.shared_literature_snapshot.v1", "scope": "candidates", "status": "available", "project_id": "fixture", "items": [{"work_id": "work", "title": "Title"}]}
    packet = prepare_analysis_binding(snapshot, work_id="work", summary_field="screening_summary", analysis={"methods": "Explanation"}, dependencies={"methods": [{"kind": "field", "work_id": "work", "field": "title"}]})
    _schema().validate(packet)


@pytest.mark.parametrize("damage", ["hash", "schema", "empty_fields", "empty_dependencies", "unknown_kind"])
def test_analysis_contract_rejects_ambiguous_bindings(damage):
    packet = {"schema_version": "dpl.literature_analysis_binding.v1", "project_id": "fixture", "work_id": "work", "summary_field": "screening_summary", "binding_hash": "sha256:" + "a" * 64,
              "fields": {"methods": {"output_hash": "sha256:" + "b" * 64, "replaces_hash": "sha256:" + "d" * 64, "dependencies": [{"kind": "field", "work_id": "work", "field": "title", "value_hash": "sha256:" + "c" * 64}]}}}
    if damage == "hash":
        packet["binding_hash"] = "wrong"
    elif damage == "schema":
        packet["schema_version"] = "unknown"
    elif damage == "empty_fields":
        packet["fields"] = {}
    elif damage == "empty_dependencies":
        packet["fields"]["methods"]["dependencies"] = []
    else:
        packet["fields"]["methods"]["dependencies"][0]["kind"] = "unknown"
    with pytest.raises(ValidationError):
        _schema().validate(packet)
