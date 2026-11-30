from copy import deepcopy
import hashlib
import json
from importlib.resources import files

import pytest
from jsonschema import Draft202012Validator

from draftpaper_cli.document_parse_binding import bind_document_parse
from draftpaper_cli.literature_repository import (
    project_registry_items,
    read_shared_literature_snapshot,
    replace_literature_records,
)
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


@pytest.mark.parametrize("block,expected", [
    ({"type": "text", "text": "Methods and results describe a table"}, {"text"}),
    ({"type": "table", "text": "A | B\n1 | 2"}, {"text", "tables"}),
    ({"type": "formula", "text": "x = y + 1"}, {"text", "formulas"}),
    ({"type": "text", "text": "| A | B |\n| --- | --- |\n| 1 | 2 |"}, {"text", "tables"}),
    ({"type": "text", "text": "$$x = y + 1$$"}, {"text", "formulas"}),
])
def test_capabilities_follow_actual_blocks_not_parser_brand(block, expected):
    from draftpaper_cli.document_parse_quality import normalized_parse_capabilities

    document = {"parser": {"name": "mineru"}, "quality": {"status": "passed"},
                "pages": [{"blocks": [block]}]}
    before = deepcopy(document)
    assert normalized_parse_capabilities(document) == expected
    assert document == before
    document["quality"]["status"] = "upgrade_recommended"
    assert normalized_parse_capabilities(document) == set()


@pytest.mark.parametrize("case,expected", [
    ("compatible", "satisfied"), ("text_only", "unavailable"),
    ("changed_content", "unavailable"), ("restricted", "unavailable"),
])
def test_shared_reuse_requires_content_capability_and_permission(tmp_path, case, expected):
    root = create_project(root=tmp_path, idea="Capability-specific reuse", field="science").path
    write_reference_outputs(root, [{"title": "A method with tabular evidence", "doi": "10.1000/capability",
                                   "reference_origin": "manual", "screening_summary": {"limitations": "Keep my note"}}])
    work_id = project_registry_items(root)[0]["work_id"]
    text = "Synthetic numeric table: A=1, B=2"
    block = {"type": "text" if case == "text_only" else "table", "text": text}
    bind_document_parse(
        root, receipt={"input_sha256": "sha256:" + "a" * 64, "work_id": work_id,
                       "parser": "mineru", "parser_version": "fixture", "status": "parsed",
                       "identity_status": "bound"},
        normalized={"work_id": work_id, "quality": {"status": "passed"}, "pages": [{"page": 1, "blocks": [block]}]},
        passages=[{"page": 1, "text": text}],
    )
    if case in {"changed_content", "restricted"}:
        rows = project_registry_items(root)
        if case == "restricted":
            rows[0]["current_project_use"] = "retain_only"
        else:
            rows[0]["last_document_parse_receipt"] = {"input_sha256": "sha256:" + "b" * 64}
        replace_literature_records(root, rows)
    canonical = root / "references/literature_work_registry.json"
    before = canonical.read_bytes()
    shared = read_shared_literature_snapshot(root, evidence_work_ids={work_id}, required_parse_capabilities={"tables"})
    item = shared["items"][0]
    assert item["parse_requirement_state"]["status"] == expected
    assert item["parse_requirement_state"]["required"] == ["tables"]
    if expected == "satisfied":
        assert item["document_parses"][0]["verified_capabilities"] == ["tables", "text"]
        assert item["evidence_passages"][0]["text"] == text
    else:
        assert not item.get("document_parses") and not item.get("evidence_passages")
    assert canonical.read_bytes() == before


def test_capability_requirements_reject_unknown_names_and_metadata_only_reads(tmp_path):
    root = create_project(root=tmp_path, idea="Explicit capability selection", field="science").path
    for requirements in ({"unknown"}, "tables", {1}):
        with pytest.raises(ValueError, match="capabilit|Capabilit"):
            read_shared_literature_snapshot(root, evidence_work_ids={"paper"}, required_parse_capabilities=requirements)
    with pytest.raises(ValueError, match="evidence|Evidence"):
        read_shared_literature_snapshot(root, evidence_work_ids=set(), required_parse_capabilities={"tables"})


def test_linewise_mineru_markdown_can_supply_structure_without_page_claims():
    from draftpaper_cli.document_normalization import normalize_mineru_markdown
    from draftpaper_cli.document_parse_quality import normalized_parse_capabilities

    normalized = normalize_mineru_markdown(
        "# Results\n| A | B |\n| --- | --- |\n| 1 | 2 |\n$$\nx = y\n$$",
        document_id="sha256:fixture", work_id="work", mode="fixture",
    )
    assert normalized_parse_capabilities(normalized) == {"text", "tables", "formulas"}
    assert normalized["quality"]["page_locator"] == "unavailable"


@pytest.mark.parametrize("document", [
    {}, {"quality": {"status": "unknown"}, "pages": []},
    {"quality": {"status": "passed"}, "pages": [{"blocks": [{"type": "table", "text": ""}]}]},
    {"quality": {"status": "passed"}, "pages": "not-pages"},
])
def test_missing_quality_or_material_does_not_prove_capability(document):
    from draftpaper_cli.document_parse_quality import normalized_parse_capabilities

    assert normalized_parse_capabilities(document) == set()


def _stored_parse(root, kind, version):
    directory = root / "references/document_parses"
    directory.mkdir(parents=True, exist_ok=True)
    document = directory / f"{version}.json"
    passages = directory / f"{version}.jsonl"
    text = f"Actual {kind} material for version {version}"
    document.write_text(json.dumps({"work_id": "work", "quality": {"status": "passed"},
                                    "pages": [{"blocks": [{"type": kind, "text": text}]}]}), encoding="utf-8")
    passages.write_text(json.dumps({"text": text, "page": 1}) + "\n", encoding="utf-8")
    return {
        "work_id": "work", "input_sha256": "sha256:" + "a" * 64, "parser": "mineru",
        "status": "parsed",
        "normalized_output": document.relative_to(root).as_posix(),
        "passages_output": passages.relative_to(root).as_posix(),
        "normalized_file_sha256": "sha256:" + hashlib.sha256(document.read_bytes()).hexdigest(),
        "passages_file_sha256": "sha256:" + hashlib.sha256(passages.read_bytes()).hexdigest(),
    }


def test_capability_read_selects_matching_passages_not_the_last_parse(tmp_path):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    table = _stored_parse(tmp_path, "table", "one")
    text = _stored_parse(tmp_path, "text", "two")
    item = {"work_id": "work", "document_parses": [table, text], "evidence_passages": [{"text": "Unbound latest copy"}]}
    apply_shared_read_policy(tmp_path, item, {}, required_parse_capabilities=frozenset({"tables"}))
    assert item["parse_requirement_state"]["status"] == "satisfied"
    assert len(item["document_parses"]) == 1
    assert "table material for version one" in item["evidence_passages"][0]["text"]


def test_forged_capabilities_and_unbound_embedded_passages_cannot_satisfy_demand(tmp_path):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    receipt = _stored_parse(tmp_path, "text", "one")
    receipt["verified_capabilities"] = ["tables", "formulas", "text"]
    for parses in ([receipt], []):
        item = {"work_id": "work", "document_parses": parses, "evidence_passages": [{"text": "Unverified table"}]}
        apply_shared_read_policy(tmp_path, item, {}, required_parse_capabilities=frozenset({"tables"}))
        assert item["parse_requirement_state"]["status"] == "unavailable"
        assert not item.get("evidence_passages")


def test_normalized_read_budget_is_not_corruption_and_default_reads_do_not_decode(tmp_path, monkeypatch):
    from draftpaper_cli import literature_read_policy as policy

    receipt = _stored_parse(tmp_path, "table", "one")
    before = {path: path.read_bytes() for path in (tmp_path / "references/document_parses").iterdir()}
    with monkeypatch.context() as patch:
        patch.setattr(policy, "MAX_SHARED_NORMALIZED_BYTES", 32)
        item = {"work_id": "work", "document_parses": [receipt]}
        policy.apply_shared_read_policy(tmp_path, item, {}, required_parse_capabilities=frozenset({"tables"}))
        assert item["parser_state"] == "read_budget_exceeded"
        assert item["evidence_issues"] == ["normalized_evidence_read_budget_exceeded"]
        assert not item.get("evidence_passages")
    def forbidden(*args, **kwargs):
        pytest.fail("Ordinary reads must not decode normalized material for capability discovery")
    monkeypatch.setattr(policy, "_verified_normalized_capabilities", forbidden)
    item = {"work_id": "work", "document_parses": [{**receipt, "verified_capabilities": ["formulas"]}]}
    policy.apply_shared_read_policy(tmp_path, item, {})
    assert item["evidence_passages"]
    assert "verified_capabilities" not in item["document_parses"][0]
    assert {path: path.read_bytes() for path in before} == before


def test_shared_schema_rejects_unknown_capability_state_or_names():
    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/shared_literature_snapshot_v1.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    snapshot = {"schema_version": "dpl.shared_literature_snapshot.v1", "producer": "Draftpaper-loop",
                "project_id": "project", "scope": "candidates", "status": "available", "commit_id": None,
                "registry_hash": None, "snapshot_hash": None,
                "items": [{"work_id": "work", "canonical_work_id": "work", "title": "Material",
                           "parse_requirement_state": {"required": ["tables"], "status": "satisfied", "reason": "verified_structure_available"}}]}
    validator.validate(snapshot)
    for invalid in ({"required": ["imaginary"], "status": "satisfied", "reason": "claimed"},
                    {"required": ["tables"], "status": "confirmed", "reason": "claimed"}):
        snapshot["items"][0]["parse_requirement_state"] = invalid
        assert list(validator.iter_errors(snapshot))


@pytest.mark.parametrize("status", ["failed", "running", "unknown", None, {"claimed": "parsed"}])
def test_unusable_receipt_cannot_prove_requested_capability(tmp_path, status):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    receipt = _stored_parse(tmp_path, "table", "status")
    if status is None:
        receipt.pop("status")
    else:
        receipt["status"] = status
    item = {"work_id": "work", "document_parses": [receipt], "evidence_passages": [{"text": "Old copy"}]}
    before = deepcopy(receipt)
    apply_shared_read_policy(tmp_path, item, {}, required_parse_capabilities=frozenset({"tables"}))
    assert item["parse_requirement_state"]["status"] == "unavailable"
    assert item["parse_requirement_state"]["reason"] == "parse_receipt_not_usable"
    assert item["parser_state"] == "verification_required"
    assert not item.get("document_parses") and not item.get("evidence_passages")
    assert receipt == before


@pytest.mark.parametrize("status", ["parsed", "fallback"])
def test_terminal_usable_receipt_can_prove_actual_structure(tmp_path, status):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    receipt = _stored_parse(tmp_path, "table", "usable")
    receipt["status"] = status
    item = {"work_id": "work", "document_parses": [receipt]}
    apply_shared_read_policy(tmp_path, item, {}, required_parse_capabilities=frozenset({"tables"}))
    assert item["parse_requirement_state"]["status"] == "satisfied"
    assert item["evidence_passages"]


def test_ordinary_read_rejects_failed_receipt_but_preserves_legacy_missing_status(tmp_path):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    receipt = _stored_parse(tmp_path, "table", "legacy")
    receipt.pop("status")
    item = {"work_id": "work", "document_parses": [receipt]}
    apply_shared_read_policy(tmp_path, item, {})
    assert item["evidence_passages"]
    receipt["status"] = "failed"
    item = {"work_id": "work", "document_parses": [receipt]}
    apply_shared_read_policy(tmp_path, item, {})
    assert not item.get("evidence_passages")
    assert item["parser_state"] == "verification_required"
    assert item["evidence_issues"] == ["parse_receipt_not_usable"]


def test_shared_schema_accepts_legacy_null_parses_without_accepting_wrong_types():
    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/shared_literature_snapshot_v1.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema["properties"]["items"]["items"] | {"$defs": schema["$defs"]})
    item = {"work_id": "work", "canonical_work_id": "work", "title": "Legacy", "document_parses": None}
    validator.validate(item)
    item["document_parses"] = []
    validator.validate(item)
    for invalid in ("parsed", {}, [None]):
        item["document_parses"] = invalid
        assert list(validator.iter_errors(item))
