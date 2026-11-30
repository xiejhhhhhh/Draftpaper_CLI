import json
from copy import deepcopy
from importlib.resources import files
from shutil import copytree

import pytest
from jsonschema import Draft202012Validator

from draftpaper_cli import literature_repository as repository
from draftpaper_cli import runtime_handshake
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs
from draftpaper_cli.schema_registry import schema_family


METADATA = "literature.metadata.read.v1"
EVIDENCE = "literature.evidence.read.v1"


def _fixture(tmp_path, monkeypatch):
    describe = getattr(repository, "describe_shared_literature_connection", None)
    assert callable(describe), "Core must expose a supported read-only connection description"
    root = create_project(root=tmp_path, idea="Shared connection identity", field="science").path
    write_reference_outputs(root, [{"title": "Shared connection paper", "doi": "10.1000/connection", "reference_origin": "manual"}])
    identity = {
        "distribution_version": "0.43.2", "source_tree_sha256": "a" * 64,
        "command_registry_sha256": "b" * 64, "schema_registry_sha256": "c" * 64,
        "observed_at": "first-observation", "source_root": "first-install-location",
    }
    monkeypatch.setattr(runtime_handshake, "runtime_identity", lambda: deepcopy(identity))
    return root, describe, identity


def test_shared_connection_checks_actual_producer_and_capabilities(tmp_path, monkeypatch):
    root, describe, identity = _fixture(tmp_path, monkeypatch)
    before = {path: path.read_bytes() for path in root.rglob("*") if path.is_file() and path.suffix != ".lock"}
    connection = describe(root)
    assert connection["status"] == "compatible"
    assert connection["selected_capabilities"] == [METADATA]
    assert connection["producer"]["version"] == "0.43.2"
    assert connection["producer"]["fingerprint"].startswith("sha256:")
    assert connection["direct_core_write"] is False and connection["scientific_confirmation"] == "unchanged"
    metadata = repository.read_shared_literature_snapshot(root, evidence_work_ids=set(), connection=connection)
    assert metadata["items"][0]["evidence_access"] == "not_requested"
    with pytest.raises(ValueError, match="[Cc]apabilit|[Ee]vidence"):
        repository.read_shared_literature_snapshot(root, connection=connection)
    identity["source_tree_sha256"] = "d" * 64
    changed = describe(root, expected_producer_fingerprint=connection["producer"]["fingerprint"])
    assert changed["status"] == "incompatible" and changed["reason"] == "producer_identity_changed"
    assert changed["producer"]["version"] == connection["producer"]["version"]
    with pytest.raises(ValueError, match="[Pp]roducer|[Rr]untime"):
        repository.read_shared_literature_snapshot(root, evidence_work_ids=set(), connection=connection)
    assert {path: path.read_bytes() for path in before} == before


def test_shared_connection_relocation_and_observation_do_not_change_identity(tmp_path, monkeypatch):
    root, describe, identity = _fixture(tmp_path, monkeypatch)
    before = describe(root, required_capabilities=(METADATA, EVIDENCE))
    relocated = root.with_name(root.name + "-moved")
    root.rename(relocated)
    identity.update(observed_at="later-observation", source_root="second-install-location")
    after = repository.reconnect_shared_literature_connection(relocated, previous_connection=before)
    assert after["status"] == "compatible"
    assert after["producer"]["fingerprint"] == before["producer"]["fingerprint"]
    assert after["selected_capabilities"] == before["selected_capabilities"]
    assert after["project_location"] != before["project_location"]
    metadata_only = repository.reconnect_shared_literature_connection(
        relocated, previous_connection=before, required_capabilities=(METADATA,),
    )
    assert metadata_only["selected_capabilities"] == [METADATA]
    with pytest.raises(ValueError, match="cannot expand"):
        repository.reconnect_shared_literature_connection(
            relocated, previous_connection=metadata_only, required_capabilities=(METADATA, EVIDENCE),
        )
    with pytest.raises(ValueError, match="[Ll]ocation|[Rr]econnect"):
        repository.read_shared_literature_snapshot(relocated, connection=before)
    assert repository.read_shared_literature_snapshot(relocated, evidence_work_ids=set(), connection=after)["project_id"] == before["project_id"]


def test_shared_reconnect_rejects_identical_copy_while_original_exists(tmp_path, monkeypatch):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    before = describe(root)
    duplicate = copytree(root, tmp_path / "duplicate")
    assert describe(duplicate)["commit_id"] == before["commit_id"]
    with pytest.raises(ValueError, match="Original project location still exists"):
        repository.reconnect_shared_literature_connection(duplicate, previous_connection=before)
    assert describe(root)["commit_id"] == before["commit_id"]


def test_shared_reconnect_rejects_move_from_unavailable_previous_parent(tmp_path, monkeypatch):
    parent = tmp_path / "original-parent"
    root, describe, _ = _fixture(parent, monkeypatch)
    before = describe(root)
    relocated = tmp_path / "relocated"
    parent.rename(relocated)
    with pytest.raises(ValueError, match="Previous project location cannot be verified"):
        repository.reconnect_shared_literature_connection(relocated / root.name, previous_connection=before)


def test_shared_reconnect_requires_the_reviewed_literature_commit_at_the_new_path(tmp_path, monkeypatch):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    before = describe(root)
    moved = root.rename(tmp_path / "relocated")
    write_reference_outputs(moved, [{"title": "An independently changed library", "doi": "10.1000/changed", "reference_origin": "manual"}])
    with pytest.raises(ValueError, match="committed literature has changed"):
        repository.reconnect_shared_literature_connection(moved, previous_connection=before)


@pytest.mark.parametrize("options,reason", [
    ({"expected_project_id": "unrelated-project"}, "project_identity_mismatch"),
    ({"required_capabilities": ("literature.unknown.v9",)}, "missing_required_capabilities"),
    ({"supported_contracts": ("dpl.shared_literature_snapshot.v99",)}, "unsupported_shared_contract"),
])
def test_incompatible_shared_connection_is_explicit_and_not_an_empty_library(tmp_path, monkeypatch, options, reason):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    connection = describe(root, **options)
    assert connection["status"] == "incompatible" and connection["reason"] == reason
    assert "items" not in connection
    with pytest.raises(ValueError, match="[Cc]onnection|[Ii]ncompatible"):
        repository.read_shared_literature_snapshot(root, evidence_work_ids=set(), connection=connection)


def test_shared_connection_optional_capability_degrades_without_granting_body_or_writes(tmp_path, monkeypatch):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    connection = describe(root, optional_capabilities=("literature.unsupported.v1",))
    assert connection["status"] == "compatible_with_degradation"
    assert connection["unavailable_optional"] == ["literature.unsupported.v1"]
    assert connection["selected_capabilities"] == [METADATA]
    assert repository.read_shared_literature_snapshot(root, evidence_work_ids=set(), connection=connection)["items"]


def test_bound_shared_read_rechecks_work_permission_not_just_connection(tmp_path, monkeypatch):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    connection = describe(root, required_capabilities=(METADATA, EVIDENCE))
    rows = repository.project_registry_items(root)
    rows[0].update(current_project_use="retain_only", abstract="RESTRICTED BODY")
    repository.replace_literature_records(root, rows)
    read = repository.read_shared_literature_snapshot(root, connection=connection)
    assert read["items"][0]["evidence_access"] == "metadata_only"
    assert "RESTRICTED BODY" not in json.dumps(read)


def test_connection_contract_is_registered_and_validates_actual_description(tmp_path, monkeypatch):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/shared_literature_connection_v1.json").read_text(encoding="utf-8"))
    assert schema_family(schema["$id"]) == "shared_literature_connection"
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(describe(root))


def test_ordinary_shared_reads_do_not_run_connection_source_discovery(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="No implicit connection scan", field="science").path
    write_reference_outputs(root, [{"title": "Metadata without discovery", "reference_origin": "manual"}])

    def forbidden():
        pytest.fail("Ordinary shared reads must not hash the framework or discover runtimes")

    monkeypatch.setattr(runtime_handshake, "runtime_identity", forbidden)
    assert repository.read_shared_literature_snapshot(root, evidence_work_ids=set())["items"]


@pytest.mark.parametrize("field,value", [("status", {}), ("status", []), ("selected_capabilities", None), ("producer", []), ("direct_core_write", True), ("project_location", "")])
def test_malformed_connection_fails_closed_with_typed_diagnostic(tmp_path, monkeypatch, field, value):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    connection = describe(root)
    connection[field] = value
    with pytest.raises(ValueError, match="[Cc]onnection|[Cc]apabilit|[Pp]roducer|[Ll]ocation"):
        repository.read_shared_literature_snapshot(root, evidence_work_ids=set(), connection=connection)


def test_same_name_different_project_cannot_reuse_a_connection(tmp_path, monkeypatch):
    root, describe, _ = _fixture(tmp_path / "one", monkeypatch)
    connection = describe(root)
    other = create_project(root=tmp_path / "two", idea="Shared connection identity", field="science").path
    write_reference_outputs(other, [{"title": "Other project evidence", "reference_origin": "manual"}])
    assert other.name == root.name
    candidate = describe(other, expected_project_id=connection["project_id"])
    assert candidate["status"] == "incompatible"
    assert candidate["reason"] == "project_identity_mismatch"
    with pytest.raises(ValueError, match="[Pp]roject|[Ll]ocation|[Rr]econnect"):
        repository.read_shared_literature_snapshot(other, evidence_work_ids=set(), connection=connection)


def test_parse_requirements_need_explicit_connection_capability(tmp_path, monkeypatch):
    root, describe, _ = _fixture(tmp_path, monkeypatch)
    work_id = repository.project_registry_items(root)[0]["work_id"]
    body = describe(root, required_capabilities=(METADATA, EVIDENCE))
    with pytest.raises(ValueError, match="[Cc]apabilit"):
        repository.read_shared_literature_snapshot(
            root, evidence_work_ids={work_id}, required_parse_capabilities={"tables"}, connection=body,
        )
    selected = describe(root, required_capabilities=(METADATA, EVIDENCE, "literature.parse_capabilities.read.v1"))
    assert selected["status"] == "compatible"
    result = repository.read_shared_literature_snapshot(
        root, evidence_work_ids={work_id}, required_parse_capabilities={"tables"}, connection=selected,
    )
    assert result["items"][0]["parse_requirement_state"]["status"] == "unavailable"
