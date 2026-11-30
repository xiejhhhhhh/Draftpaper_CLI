from __future__ import annotations

import importlib
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from draftpaper_cli.mineru_adapter import parse_literature_document
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.state_kernel import file_lock


def _coordinator():
    try:
        return importlib.import_module("draftpaper_cli.literature_material_requests")
    except ModuleNotFoundError:
        pytest.fail("Missing Core material request coordinator")


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Coalesced material requests", field="science").path
    items = [{"work_id": "doi:10.1000/shared", "doi": "10.1000/shared", "title": "Canonical shared research evidence"}]
    (root / "references/literature_items.json").write_text(json.dumps(items), encoding="utf-8")
    pdf = tmp_path / "material.pdf"
    pdf.write_bytes(b"%PDF-1.4 coalesced fixture")
    return root, pdf


def _extract(monkeypatch, callback=None):
    text = "Canonical shared research evidence\nDOI: 10.1000/shared\nAbstract\nMethods and results."
    calls = []

    def extract(_):
        calls.append(True)
        if callback:
            callback(len(calls))
        return [{"page": 1, "text": text, "char_count": len(text)}]

    monkeypatch.setattr("draftpaper_cli.mineru_adapter.extract_pypdf_pages", extract)
    monkeypatch.setattr("draftpaper_cli.mineru_adapter._extract_pdf_text_from_path", lambda *args, **kwargs: text)
    return calls


def test_completed_parse_reuses_receipt_before_pdf_extraction(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    calls = _extract(monkeypatch)
    options = {"parser": "pypdf", "work_id": "doi:10.1000/shared"}
    first = parse_literature_document(root, pdf, **options)
    repeated = parse_literature_document(root, pdf, **options)
    assert repeated["status"] == "cached"
    assert repeated["receipt_path"] == first["receipt_path"]
    assert calls == [True], "receipt reuse must precede pypdf extraction"


@pytest.mark.parametrize("first_work", [None, "doi:10.1000/shared"])
def test_optional_work_expectation_does_not_split_equivalent_parse_execution(tmp_path, monkeypatch, first_work):
    root, pdf = _project(tmp_path)
    entered, release = threading.Event(), threading.Event()

    def block(count):
        assert count == 1, "The same content/config cannot run two parsers"
        entered.set()
        assert release.wait(60)

    calls = _extract(monkeypatch, block)
    other_work = "doi:10.1000/shared" if first_work is None else None
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(parse_literature_document, root, pdf, parser="pypdf", work_id=first_work)
        try:
            assert entered.wait(20)
            second = parse_literature_document(root, pdf, parser="pypdf", work_id=other_work)
            assert second["status"] == "pending"
        finally:
            release.set()
        completed = first.result(timeout=60)
    repeated = parse_literature_document(root, pdf, parser="pypdf", work_id=other_work)
    assert second["request_id"] == completed["request_id"] == repeated["request_id"]
    assert repeated["status"] == "cached"
    assert calls == [True]


def test_wrong_consumer_expectation_does_not_invalidate_valid_parse(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    calls = _extract(monkeypatch)
    first = parse_literature_document(root, pdf, parser="pypdf")
    before = (root / first["receipt_path"]).read_bytes()
    wrong = parse_literature_document(root, pdf, parser="pypdf", work_id="doi:10.1000/wrong")
    repeated = parse_literature_document(root, pdf, parser="pypdf", work_id="doi:10.1000/shared")
    assert wrong["status"] == "identity_conflict"
    assert repeated["status"] == "cached"
    assert repeated["request_id"] == first["request_id"]
    assert calls == [True]
    assert (root / first["receipt_path"]).read_bytes() == before
    request = json.loads((root / ".draftpaper/literature-requests" / (first["request_id"] + ".json")).read_text(encoding="utf-8"))
    assert request["status"] == "available" and request["attempt"] == 1


def test_parse_raw_outputs_are_isolated_by_execution_owner(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    _extract(monkeypatch)
    result = parse_literature_document(root, pdf, parser="pypdf")
    request = json.loads((root / ".draftpaper/literature-requests" / (result["request_id"] + ".json")).read_text(encoding="utf-8"))
    owner = request["owner_token"]
    assert Path(result["receipt_path"]).parent.name == owner
    assert Path(result["receipt"]["output"]).parent.name == owner


def test_parse_attempt_staging_keeps_paths_short_without_truncating_owner(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    _extract(monkeypatch)
    result = parse_literature_document(root, pdf, parser="pypdf")
    relative = Path(result["receipt_path"])
    assert relative.parts[:3] == ("references", "document_parses", "attempts")
    assert len(relative.parent.name) == 32
    assert len(relative.parts) == 5
    assert Path(result["receipt"]["normalized_output"]).parent != relative.parent


def test_expired_parse_owner_cannot_overwrite_recovered_raw_result(tmp_path, monkeypatch):
    from draftpaper_cli.literature_request_recovery import recover_literature_request

    root, pdf = _project(tmp_path)
    _extract(monkeypatch)
    entered, release = threading.Event(), threading.Event()
    destinations = []

    def local_parser(source, destination, timeout):
        destinations.append(destination)
        first = len(destinations) == 1
        if first:
            entered.set()
            assert release.wait(60)
        output = destination / "article.md"
        output.write_text("# Methods\n" + ("Old delayed output" if first else "Recovered current output"), encoding="utf-8")
        return output, {"status": "parsed", "parser_version": "fixture", "route": "local"}

    monkeypatch.setattr("draftpaper_cli.mineru_adapter._local_mineru_parse", local_parser)
    options = dict(parser="mineru", mineru_route="local", work_id="doi:10.1000/shared")
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(parse_literature_document, root, pdf, **options)
        try:
            assert entered.wait(20)
            request_path, = (root / ".draftpaper/literature-requests").glob("*.json")
            with file_lock(request_path):
                state = json.loads(request_path.read_text(encoding="utf-8"))
                state["lease_until"] = 0
                request_path.write_text(json.dumps(state), encoding="utf-8")
            unknown = parse_literature_document(root, pdf, **options)
            assert unknown["status"] == "outcome_unknown"
            preview = recover_literature_request(root, request_id=unknown["request_id"])
            recover_literature_request(root, request_id=unknown["request_id"], apply=True, packet_hash=preview["packet_hash"], acknowledge_duplicate_risk=True)
            winner = parse_literature_document(root, pdf, **options)
            raw = root / winner["receipt"]["output"]
            receipt = root / winner["receipt_path"]
            before = raw.read_bytes(), receipt.read_bytes()
        finally:
            release.set()
        with pytest.raises(ValueError, match="[Ss]tale|[Oo]wner"):
            first.result(timeout=60)
    assert len(destinations) == 2 and destinations[0] != destinations[1]
    assert (raw.read_bytes(), receipt.read_bytes()) == before
    assert b"Recovered current output" in raw.read_bytes()
    assert parse_literature_document(root, pdf, **options)["status"] == "cached"


@pytest.mark.parametrize("route", ["official-agent", "custom-endpoint"])
def test_remote_timeout_retains_unknown_outcome_and_reuses_only_local_fallback(tmp_path, monkeypatch, route):
    root, pdf = _project(tmp_path)
    calls = _extract(monkeypatch)
    sent = []

    def remote(*args, **kwargs):
        sent.append(True)
        raise TimeoutError("Response lost after sending document")

    target = "draftpaper_cli.mineru_agent_client.parse_with_official_agent" if route == "official-agent" else "draftpaper_cli.mineru_endpoint_client.parse_with_custom_endpoint"
    monkeypatch.setattr(target, remote)
    options = dict(parser="mineru", mineru_route=route, remote_consent="project", document_class="published-public")
    if route == "custom-endpoint":
        options["custom_endpoint"] = "https://example.invalid/parser"
    first = parse_literature_document(root, pdf, **options)
    assert first["receipt"]["parser"] == "pypdf" and first["status"] == "fallback"
    assert first["receipt"]["remote_operation_status"] == "outcome_unknown"
    assert first["receipt"]["remote_upload"] is None
    assert first["request_status"] == "outcome_unknown" and first["release_eligible"] is False
    request = json.loads((root / ".draftpaper/literature-requests" / (first["request_id"] + ".json")).read_text(encoding="utf-8"))
    assert request["status"] == "outcome_unknown" and request["result_ref"]["receipt_path"] == first["receipt_path"]
    second = parse_literature_document(root, pdf, **options)
    assert second["status"] == "cached" and second["request_status"] == "outcome_unknown"
    assert second["receipt"]["remote_operation_status"] == "outcome_unknown"
    assert second["release_eligible"] is False
    assert sent == [True] and calls == [True]
    from draftpaper_cli.literature_request_recovery import recover_literature_request

    preview = recover_literature_request(root, request_id=first["request_id"])
    assert preview["requires_duplicate_risk_acknowledgement"] is True
    with pytest.raises(ValueError, match="risk"):
        recover_literature_request(root, request_id=first["request_id"], apply=True, packet_hash=preview["packet_hash"])


def test_concurrent_parse_returns_shared_pending_without_holding_root_lock(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    entered = threading.Event()
    release = threading.Event()

    def block(call_count):
        assert call_count == 1, "duplicate PDF extraction started"
        entered.set()
        assert release.wait(30)

    calls = _extract(monkeypatch, block)
    options = {"parser": "pypdf", "work_id": "doi:10.1000/shared"}
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(parse_literature_document, root, pdf, **options)
        try:
            assert entered.wait(20)
            with file_lock(root):
                second = parse_literature_document(root, pdf, **options)
            assert second["status"] == "pending"
            assert second["request_id"]
            assert calls == [True]
        finally:
            release.set()
        completed = first.result(timeout=60)
    assert completed["request_id"] == second["request_id"]


def test_changed_input_during_extraction_cannot_bind_evidence(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    before = (root / "references/literature_items.json").read_bytes()
    _extract(monkeypatch, lambda _: pdf.write_bytes(b"%PDF-1.4 changed while extracting"))
    with pytest.raises(ValueError, match="[Ss]tale|[Cc]hanged"):
        parse_literature_document(root, pdf, parser="pypdf", work_id="doi:10.1000/shared")
    assert (root / "references/literature_items.json").read_bytes() == before


def test_claims_share_pending_and_recover_only_undispatched_expired_owner(tmp_path):
    api = _coordinator()
    key = {"kind": "parse", "content": "same", "parser": "pypdf"}
    first = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=100)
    assert first["status"] == "claimed"
    second = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=101)
    assert second["status"] == "pending"
    assert first["request_id"] == second["request_id"]
    recovered = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=131)
    assert recovered["status"] == "claimed"
    assert recovered["owner_token"] != first["owner_token"]
    with pytest.raises(ValueError, match="[Oo]wner|[Ss]tale"):
        api.set_material_request_phase(tmp_path, first, phase="executing", now=132)


def test_dispatched_timeout_is_unknown_not_a_second_remote_call(tmp_path):
    api = _coordinator()
    key = {"kind": "parse", "content": "same", "parser": "mineru"}
    claim = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=100)
    api.set_material_request_phase(tmp_path, claim, phase="remote_dispatched", now=101)
    expired = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=131)
    assert expired["status"] == "outcome_unknown"
    assert expired["request_id"] == claim["request_id"]
    assert "owner_token" not in expired


def test_available_result_is_a_validated_reference_not_a_second_body_library(tmp_path):
    api = _coordinator()
    key = {"kind": "parse", "content": "same", "parser": "pypdf"}
    claim = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=100)
    receipt = {"receipt_path": "references/document_parses/x/parse_receipt.json", "request_fingerprint": "a" * 64}
    api.finish_material_request(tmp_path, claim, status="available", result_ref=receipt, now=101)
    hit = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=102, reuse_validator=lambda value: value == receipt)
    assert hit["status"] == "available"
    assert hit["result_ref"] == receipt
    invalidated = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=103, reuse_validator=lambda _: False)
    assert invalidated["status"] == "claimed"
    assert invalidated["request_id"] == claim["request_id"]
    assert "same" not in (tmp_path / invalidated["request_path"]).read_text(encoding="utf-8")


def test_request_state_rejects_unknown_schema_and_unsafe_receipt_path(tmp_path):
    api = _coordinator()
    key = {"kind": "parse", "content": "secret-token-value"}
    claim = api.claim_material_request(tmp_path, key=key, now=100)
    with pytest.raises(ValueError, match="[Pp]ath|[Rr]eference"):
        api.finish_material_request(tmp_path, claim, status="available", result_ref={"receipt_path": "../private.json"}, now=101)
    path = tmp_path / claim["request_path"]
    value = json.loads(path.read_text(encoding="utf-8"))
    assert "secret-token-value" not in path.read_text(encoding="utf-8")
    value["schema_version"] = "unknown"
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ValueError, match="[Ss]chema|[Cc]ontract"):
        api.claim_material_request(tmp_path, key=key, now=102)


def test_request_receipt_contract_is_packaged_and_validates_actual_claim(tmp_path):
    from importlib.resources import files

    from jsonschema import Draft202012Validator

    from draftpaper_cli.schema_registry import schema_family

    api = _coordinator()
    schema = files("draftpaper_cli").joinpath("resources/schemas/literature_material_request_v1.json")
    assert schema.is_file(), "Request coordinator needs a packaged versioned contract"
    assert schema_family(api.SCHEMA) == "literature_material_request"
    claim = api.claim_material_request(tmp_path, key={"kind": "parse"}, now=100)
    value = json.loads((tmp_path / claim["request_path"]).read_text(encoding="utf-8"))
    Draft202012Validator(json.loads(schema.read_text(encoding="utf-8"))).validate(value)


@pytest.mark.parametrize("field,value", [("status", {}), ("phase", []), ("attempt", True)])
def test_malformed_request_state_fails_closed_with_typed_diagnostic(tmp_path, field, value):
    api = _coordinator()
    key = {"kind": "parse"}
    claim = api.claim_material_request(tmp_path, key=key, now=100)
    path = tmp_path / claim["request_path"]
    record = json.loads(path.read_text(encoding="utf-8"))
    record[field] = value
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="[Cc]ontract"):
        api.claim_material_request(tmp_path, key=key, now=101)


def test_unrelated_work_update_preserves_parse_reuse(tmp_path, monkeypatch):
    from draftpaper_cli.literature_repository import replace_literature_records
    from draftpaper_cli.references import _load_existing_literature_items

    root, pdf = _project(tmp_path)
    calls = _extract(monkeypatch)
    options = {"parser": "pypdf", "work_id": "doi:10.1000/shared"}
    first = parse_literature_document(root, pdf, **options)
    items = _load_existing_literature_items(root / "references")
    items.append({"work_id": "doi:10.1000/other", "doi": "10.1000/other", "title": "Unrelated new work"})
    replace_literature_records(root, items)
    second = parse_literature_document(root, pdf, **options)
    assert second["status"] == "cached"
    assert first["request_id"] == second["request_id"]
    assert calls == [True]


def test_authorization_revoked_during_remote_parse_rejects_binding(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    _extract(monkeypatch)
    items_path = root / "references/literature_items.json"
    items = json.loads(items_path.read_text(encoding="utf-8"))
    items[0]["source_records"] = [{"source_id": "local-1", "source_type": "local_import"}]
    items_path.write_text(json.dumps(items), encoding="utf-8")
    before = items_path.read_bytes()

    def remote(*args, **kwargs):
        (root / "references/literature_source_registry.json").write_text(json.dumps({"schema_version": "dpl.literature_source_registry.v1", "sources": [{"source_id": "local-1", "retention_policy": "revoked"}]}), encoding="utf-8")
        return {"status": "parsed", "markdown": "# Methods\nA verified method", "route": "official-agent"}

    monkeypatch.setattr("draftpaper_cli.mineru_agent_client.parse_with_official_agent", remote)
    with pytest.raises(ValueError, match="access changed"):
        parse_literature_document(root, pdf, work_id="doi:10.1000/shared", parser="mineru", mineru_route="official-agent", remote_consent="project", document_class="published-public")
    assert items_path.read_bytes() == before


def test_finished_request_is_idempotent_and_unknown_execution_never_reclaims(tmp_path):
    api = _coordinator()
    key = {"kind": "parse", "content": "x"}
    claim = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=100)
    api.finish_material_request(tmp_path, claim, status="failed", now=101)
    api.finish_material_request(tmp_path, claim, status="failed", now=102)
    second = api.claim_material_request(tmp_path, key=key, lease_seconds=30, now=103, retry_failed=True)
    assert second["attempt"] == 2
    api.set_material_request_phase(tmp_path, second, phase="executing", now=104)
    unknown = api.claim_material_request(tmp_path, key=key, now=134, retry_failed=True)
    assert unknown["status"] == "outcome_unknown"
    assert api.claim_material_request(tmp_path, key=key, now=200, retry_failed=True)["status"] == "outcome_unknown"


def test_pypdf_reuse_ignores_unconsumed_remote_consent(tmp_path, monkeypatch):
    from draftpaper_cli.remote_parser_consent import record_consent

    root, pdf = _project(tmp_path)
    calls = _extract(monkeypatch)
    options = {"parser": "pypdf", "work_id": "doi:10.1000/shared"}
    first = parse_literature_document(root, pdf, **options)
    record_consent(root, decision="project", service="official-agent")
    second = parse_literature_document(root, pdf, **options)
    assert calls == [True], "pypdf does not consume remote authorization"
    assert second["request_id"] == first["request_id"]


def test_passage_selection_anchors_are_part_of_parse_cache_identity(tmp_path, monkeypatch):
    root, pdf = _project(tmp_path)
    _extract(monkeypatch)
    options = {"parser": "pypdf", "work_id": "doi:10.1000/shared"}
    first = parse_literature_document(root, pdf, **options)
    path = root / "references/query_contract.json"
    contract = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    contract["must_preserve_terms"] = ["new-topic-anchor"]
    path.write_text(json.dumps(contract), encoding="utf-8")
    second = parse_literature_document(root, pdf, **options)
    assert first["receipt"]["request_fingerprint"] != second["receipt"]["request_fingerprint"], "changed passage policy cannot reuse an old selection"


@pytest.mark.parametrize("options", [{"now": float("nan")}, {"lease_seconds": True}])
def test_claim_rejects_invalid_clock_or_lease_before_writing(tmp_path, options):
    api = _coordinator()
    with pytest.raises(ValueError, match="[Tt]ime|[Ll]ease"):
        api.claim_material_request(tmp_path, key={"kind": "parse"}, **options)
    assert not list(tmp_path.rglob("*.json"))


def test_interruption_receipt_io_failure_cannot_mask_original_error(tmp_path, monkeypatch):
    api = _coordinator()
    claim = api.claim_material_request(tmp_path, key={"kind": "parse"})

    def denied(*args, **kwargs):
        raise OSError("Cannot record interrupt")

    monkeypatch.setattr(api, "atomic_write_json", denied)
    api.interrupt_material_request(tmp_path, claim)


def test_staged_result_lookup_requires_explicit_completed_recovery(tmp_path):
    api = _coordinator()
    key = {"kind": "fetch-fulltext", "work_id": "doi:10.1000/recovery-authorization"}
    claim = api.claim_material_request(tmp_path, key=key, now=100, lease_seconds=5)
    api.set_material_request_phase(tmp_path, claim, phase="remote_dispatched", now=101)

    def forbidden_lookup():
        raise AssertionError("Pending or unknown work has no explicit recovery authorization")

    options = {"key": key, "reuse_validator": lambda _: True, "recover_result": forbidden_lookup}
    assert api.claim_material_request(tmp_path, now=102, **options)["status"] == "pending"
    assert api.claim_material_request(tmp_path, now=106, **options)["status"] == "outcome_unknown"
    assert api.claim_material_request(tmp_path, now=107, **options)["status"] == "outcome_unknown"
