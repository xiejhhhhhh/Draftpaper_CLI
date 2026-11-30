import json
from copy import deepcopy

import pytest

from draftpaper_cli.literature_repository import (
    _read_registry_file,
    _registry_hash,
    build_literature_registry,
    write_literature_registry,
)
from draftpaper_cli.project_scaffold import create_project


def _registry():
    return build_literature_registry([
        {"title": "Shared canonical evidence", "doi": "10.1000/shared", "reference_origin": "manual"}
    ])


def _corrupt(payload, fault):
    if fault == "schema":
        payload["schema_version"] = "dpl.literature_work_registry.v999"
    elif fault == "hash":
        payload["registry_hash"] = "sha256:wrong"
    elif fault == "count":
        payload["record_count"] += 1
    elif fault == "identity":
        payload["records"][0]["record"]["work_id"] = "doi:10.1000/other"
        payload["registry_hash"] = _registry_hash(payload["records"])
    else:
        payload["records"].append(deepcopy(payload["records"][0]))
        payload["record_count"] = len(payload["records"])
        payload["registry_hash"] = _registry_hash(payload["records"])


@pytest.mark.parametrize("fault", ["schema", "hash", "count", "identity", "duplicate"])
def test_registry_reader_refuses_invalid_canonical_contract(tmp_path, fault):
    path = tmp_path / "registry.json"
    payload = _registry()
    _corrupt(payload, fault)
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="[Ss]chema|[Ii]ntegrity|[Cc]ount|[Ii]dentity|[Dd]uplicate"):
        _read_registry_file(path)
    assert json.loads(path.read_text(encoding="utf-8")) == payload


def test_valid_registry_preserves_unknown_optional_record_fields(tmp_path):
    payload = _registry()
    payload["records"][0]["record"]["future_notes"] = {"keep": True}
    payload["registry_hash"] = _registry_hash(payload["records"])
    path = tmp_path / "registry.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert _read_registry_file(path) == payload


def test_direct_registry_write_cannot_erase_an_unknown_existing_contract(tmp_path):
    root = create_project(root=tmp_path, idea="Registry guard", field="science").path
    path = root / "references/literature_work_registry.json"
    payload = _registry()
    _corrupt(payload, "schema")
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="[Ss]chema"):
        write_literature_registry(root, [])
    assert path.read_bytes() == before


def test_registry_builder_refuses_duplicate_work_identity():
    item = {"title": "Shared canonical evidence", "doi": "10.1000/shared", "work_id": "explicit:collision", "reference_origin": "manual"}
    with pytest.raises(ValueError, match="[Dd]uplicate"):
        build_literature_registry([item, {**item, "doi": "10.1000/other", "title": "Inconsistent duplicate title"}])


def test_registry_builder_keeps_existing_multisource_deduplication():
    item = {"title": "Shared canonical evidence", "doi": "10.1000/shared", "reference_origin": "manual"}
    assert build_literature_registry([item, {**item, "source_type": "zotero"}])["record_count"] == 1


def _legacy_pair(tmp_path):
    payload = build_literature_registry([
        {"title": "Legacy canonical evidence", "doi": "10.1000/legacy",
         "reference_origin": "manual", "citation_count": 7}
    ])
    record = payload["records"][0]["record"]
    record.get("field_provenance", {}).pop("citation_count", None)
    payload["registry_hash"] = _registry_hash(payload["records"])
    root = tmp_path / "references"
    root.mkdir()
    (root / "literature_work_registry.json").write_text(json.dumps(payload), encoding="utf-8")
    (root / "literature_items.json").write_text(json.dumps([record]), encoding="utf-8")
    return root, record


def test_exact_legacy_projection_is_read_without_reinterpreting_provenance(tmp_path):
    from draftpaper_cli.references import _load_existing_literature_items, normalize_reference_items

    root, record = _legacy_pair(tmp_path)
    assert normalize_reference_items([record]) != [record]
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    assert _load_existing_literature_items(root) == [record]
    assert {path.name: path.read_bytes() for path in root.iterdir()} == before


def test_legacy_projection_with_actual_fact_conflict_is_still_refused(tmp_path):
    from draftpaper_cli.references import _load_existing_literature_items

    root, record = _legacy_pair(tmp_path)
    path = root / "literature_items.json"
    path.write_text(json.dumps([{**record, "citation_count": 8}]), encoding="utf-8")
    before = {file.name: file.read_bytes() for file in root.iterdir()}
    with pytest.raises(ValueError, match="conflicts"):
        _load_existing_literature_items(root)
    assert {file.name: file.read_bytes() for file in root.iterdir()} == before
