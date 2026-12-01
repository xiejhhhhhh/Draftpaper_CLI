from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from draftpaper_cli.paper_fetch_adapter import _execute_fetch_decisions, _legacy_enrich_with_paper_fetch, _reuse_cached_fetches


def _shared_material_project(tmp_path, *, doi="10.1000/xray"):
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(
        root=tmp_path, idea="X-ray galaxy population classification", field="astronomy"
    ).path
    write_reference_outputs(root, [{
        "title": "X-ray galaxy population classification methods",
        "doi": doi,
        "abstract": "An author-curated X-ray galaxy population classification abstract.",
        "reference_origin": "manual",
        "citation_weight": 0.7,
        "relevance_score": 0.8,
        "journal_score": 0.9,
        "manual_note": "Preserve this author note",
    }])
    return root


def _shared_fetch_api():
    from draftpaper_cli import paper_fetch_adapter

    api = getattr(paper_fetch_adapter, "request_literature_fulltext", None)
    assert callable(api), "Known-work material requests need a supported Core execution entry"
    return api


def test_shared_material_request_rejects_empty_existing_query_contract(tmp_path):
    from draftpaper_cli.literature_fetch_requests import material_merge_context

    root = _shared_material_project(tmp_path)
    (root / "references/query_contract.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="query contract"):
        material_merge_context(root)


def test_known_work_fulltext_cli_preserves_reviewed_apply_path(tmp_path, monkeypatch, capsys):
    from draftpaper_cli.cli import build_parser, main
    from draftpaper_cli.command_registry import COMMAND_SPECS
    from draftpaper_cli.passport import refresh_project_passport
    from draftpaper_cli.literature_repository import project_registry_items

    root = _shared_material_project(tmp_path)
    parser = build_parser()
    options = ["request-literature-fulltext", "--project", str(root), "--work-id", "doi:10.1000/xray"]
    args = parser.parse_args(options)
    assert args.allow_network is False and args.document_class == "unknown"
    spec = COMMAND_SPECS["request-literature-fulltext"]
    assert spec.handler_name == "request_literature_fulltext"
    assert spec.risk_level == "network_external"
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    monkeypatch.setattr("draftpaper_cli.paper_fetch_adapter._default_runner", runner)
    monkeypatch.setattr("draftpaper_cli.runtime_handshake.check_runtime_for_command", lambda *args, **kwargs: {"status": "passed"})
    refresh_project_passport(root, event="test_fixture")
    before = project_registry_items(root)
    assert main(options) == 0, capsys.readouterr().err
    denied = json.loads(capsys.readouterr().out)
    assert denied["status"] == "awaiting_permission" and calls == []
    assert main([*options, "--allow-network", "--document-class", "published-public", "--timeout", "5"]) == 0, capsys.readouterr().err
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "awaiting_binding" and len(calls) == 1
    assert project_registry_items(root) == before
    assert main(["apply-literature-sync", "--project", str(root), "--packet-hash", result["merge_preview"]["packet_hash"]]) == 0, capsys.readouterr().err
    applied = json.loads(capsys.readouterr().out)
    assert applied["status"] == "applied"
    after = project_registry_items(root)[0]
    assert after["paper_fetch_output_sha256"]
    assert after["manual_note"] == before[0]["manual_note"]
    assert len(calls) == 1


def test_shared_fulltext_request_reuses_core_claim_and_requires_reviewed_binding(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot

    api = _shared_fetch_api()
    root = _shared_material_project(tmp_path)
    before = project_registry_items(root)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    first = api(root, work_id="doi:10.1000/xray", allow_network=True,
                document_class="published-public", runner=runner, timeout=5)
    second = api(root, work_id="doi:10.1000/xray", runner=runner, timeout=5)
    assert first["status"] == second["status"] == "awaiting_binding"
    assert first["request_id"] == second["request_id"]
    assert first["result_ref"] == second["result_ref"]
    assert first["merge_preview"]["packet_hash"] == second["merge_preview"]["packet_hash"]
    assert len(calls) == 1
    assert project_registry_items(root) == before
    assert read_shared_literature_snapshot(root, evidence_work_ids=set())["status"] == "available"
    assert not (root / "guidance").exists()


def test_shared_fulltext_request_does_not_dispatch_without_explicit_network_permission(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items

    api = _shared_fetch_api()
    root = _shared_material_project(tmp_path)
    before = project_registry_items(root)

    def forbidden(*args, **kwargs):
        pytest.fail("Missing permission must not invoke a provider")

    result = api(root, work_id="doi:10.1000/xray", runner=forbidden)
    assert result["status"] == "awaiting_permission"
    assert project_registry_items(root) == before
    assert not (root / ".draftpaper/literature-requests").exists()


def test_shared_fulltext_request_refuses_wrong_doi_without_changing_the_library(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items

    api = _shared_fetch_api()
    root = _shared_material_project(tmp_path)
    before = project_registry_items(root)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        output = Path(command[command.index("--output") + 1])
        output.write_text(json.dumps({
            "markdown": "# Methods\nX-ray galaxy population classification methods.",
            "article": {"metadata": {
                "doi": "10.1000/wrong", "title": "X-ray galaxy population classification methods",
            }},
        }), encoding="utf-8")
        return {"returncode": 0}

    result = api(root, work_id="doi:10.1000/xray", allow_network=True,
                 document_class="published-public", runner=runner, timeout=5)
    repeated = api(root, work_id="doi:10.1000/xray", allow_network=True,
                   document_class="published-public", runner=runner, timeout=5)
    assert result["status"] == repeated["status"] == "awaiting_review"
    assert len(calls) == 1
    assert not result.get("merge_preview")
    assert project_registry_items(root) == before


def test_material_merge_cannot_ignore_an_unbound_material_dependency(tmp_path):
    from draftpaper_cli.literature_merge import apply_literature_merge, build_literature_merge_preview
    from draftpaper_cli.literature_repository import project_registry_items

    root = _shared_material_project(tmp_path)
    before = project_registry_items(root)
    packet = build_literature_merge_preview(root, incoming=before, source_report={
        "material_request_binding": {"request_id": "0" * 64, "work_id": "doi:10.1000/xray"},
    })
    with pytest.raises(ValueError, match="material.*binding|material.*request"):
        apply_literature_merge(root, packet_hash=packet["packet_hash"])
    assert project_registry_items(root) == before


def test_shared_material_apply_preserves_author_fields_and_separate_preview(tmp_path):
    from importlib.resources import files
    from jsonschema import Draft202012Validator
    from draftpaper_cli.literature_merge import apply_literature_merge, build_literature_merge_preview
    from draftpaper_cli.literature_repository import project_registry_items

    root = _shared_material_project(tmp_path)
    before = project_registry_items(root)
    general = build_literature_merge_preview(root, incoming=before)
    old_preview = (root / general["preview"]).read_bytes()
    result = _shared_fetch_api()(root, work_id="doi:10.1000/xray", allow_network=True,
                                document_class="published-public", runner=lambda cmd, **kw: _success(cmd))
    assert result["merge_preview"]["preview"] == "references/literature_material_merge_preview.json"
    assert (root / general["preview"]).read_bytes() == old_preview
    packet = json.loads((root / result["merge_preview"]["preview"]).read_text(encoding="utf-8"))
    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/literature_merge_packet_v2.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(packet)
    applied = apply_literature_merge(root, packet_hash=result["merge_preview"]["packet_hash"])
    assert applied["status"] == "applied"
    after = project_registry_items(root)[0]
    for field in ("abstract", "manual_note", "citation_weight", "relevance_score", "journal_score", "score_provenance"):
        assert after.get(field) == before[0].get(field), field
    assert after["paper_fetch_output_sha256"]
    assert (root / after["paper_fetch_markdown_path"]).is_file()
    assert "evidence_access" not in after and "core_review_state" not in after


def test_shared_material_apply_rechecks_withdrawn_receipt(tmp_path):
    from draftpaper_cli.literature_material_requests import withdraw_material_result
    from draftpaper_cli.literature_merge import apply_literature_merge
    from draftpaper_cli.literature_repository import project_registry_items

    root = _shared_material_project(tmp_path)
    before = project_registry_items(root)
    result = _shared_fetch_api()(root, work_id="doi:10.1000/xray", allow_network=True,
                                document_class="published-public", runner=lambda cmd, **kw: _success(cmd))
    assert withdraw_material_result(root, request_id=result["request_id"],
                                    receipt_sha256=result["result_ref"]["receipt_sha256"])
    with pytest.raises(ValueError, match="Material request binding"):
        apply_literature_merge(root, packet_hash=result["merge_preview"]["packet_hash"])
    assert project_registry_items(root) == before


def test_shared_material_fetch_cannot_inherit_prior_identity_without_fresh_metadata(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records

    root = _shared_material_project(tmp_path)
    rows = project_registry_items(root)
    rows[0]["identity_resolution_status"] = "resolved_exact"
    replace_literature_records(root, rows)
    before = project_registry_items(root)

    def runner(command, **kwargs):
        Path(command[command.index("--output") + 1]).write_text(
            json.dumps({"markdown": "# Methods\nAn unidentified document with no identity metadata."}),
            encoding="utf-8",
        )
        return {"returncode": 0}

    result = _shared_fetch_api()(root, work_id="doi:10.1000/xray", allow_network=True,
                                document_class="published-public", runner=runner)
    assert result["status"] == "awaiting_review"
    assert not result.get("merge_preview")
    assert project_registry_items(root) == before


def test_shared_material_fetch_keeps_later_author_note_and_releases_writer_lock(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records
    from draftpaper_cli.state_kernel import file_lock

    root = _shared_material_project(tmp_path)
    entered, release = threading.Event(), threading.Event()
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        entered.set()
        assert release.wait(30)
        return _success(command)

    api = _shared_fetch_api()
    def probe_lock():
        with file_lock(root):
            return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(api, root, work_id="doi:10.1000/xray", allow_network=True,
                            document_class="published-public", runner=runner, timeout=5)
        try:
            assert entered.wait(15)
            assert pool.submit(probe_lock).result(timeout=5)
            pending = api(root, work_id="doi:10.1000/xray", allow_network=True,
                          document_class="published-public", runner=runner, timeout=5)
            assert pending["status"] == "pending"
            rows = project_registry_items(root)
            rows[0]["manual_note"] = "Later author note"
            replace_literature_records(root, rows)
        finally:
            release.set()
        result = first.result(timeout=30)
    assert len(calls) == 1 and result["request_id"] == pending["request_id"]
    packet = json.loads((root / result["merge_preview"]["preview"]).read_text(encoding="utf-8"))
    assert packet["incoming"][0]["manual_note"] == "Later author note"


def test_shared_material_document_doi_cannot_be_overruled_by_provider_metadata(tmp_path):
    root = _shared_material_project(tmp_path)

    def runner(command, **kwargs):
        Path(command[command.index("--output") + 1]).write_text(json.dumps({
            "markdown": "# X-ray galaxy population classification methods\nDOI: 10.1000/other\nAbstract\nX-ray galaxy population classification evidence.",
            "article": {"metadata": {"doi": "10.1000/xray", "title": "X-ray galaxy population classification methods"}},
        }), encoding="utf-8")
        return {"returncode": 0}

    result = _shared_fetch_api()(root, work_id="doi:10.1000/xray", allow_network=True,
                                document_class="published-public", runner=runner)
    assert result["status"] == "awaiting_review"
    assert not result.get("merge_preview")


def test_cached_shared_material_rechecks_permission_before_reading_bytes(tmp_path, monkeypatch):
    from draftpaper_cli import literature_fetch_requests, paper_fetch_adapter
    from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records

    root = _shared_material_project(tmp_path)
    api = _shared_fetch_api()
    api(root, work_id="doi:10.1000/xray", allow_network=True,
        document_class="published-public", runner=lambda cmd, **kw: _success(cmd))
    original_query = paper_fetch_adapter._target_text

    def revoke(item):
        query = original_query(item)
        rows = project_registry_items(root)
        rows[0]["current_project_use"] = "retain_only"
        replace_literature_records(root, rows)
        return query

    def forbidden(*args, **kwargs):
        pytest.fail("Revoked material bytes were read before the current permission check")

    monkeypatch.setattr(paper_fetch_adapter, "_target_text", revoke)
    monkeypatch.setattr(literature_fetch_requests, "_cached", forbidden)
    with pytest.raises(ValueError, match="body|permission|restricted"):
        api(root, work_id="doi:10.1000/xray", runner=forbidden)


def test_material_apply_holds_receipt_guard_through_commit(tmp_path, monkeypatch):
    from draftpaper_cli import literature_merge, literature_repository, literature_transactions
    from draftpaper_cli.literature_material_requests import withdraw_material_result

    root = _shared_material_project(tmp_path)
    result = _shared_fetch_api()(root, work_id="doi:10.1000/xray", allow_network=True,
                                document_class="published-public", runner=lambda cmd, **kw: _success(cmd))
    original_write = literature_merge.write_reference_outputs
    original_replace = literature_repository.replace_literature_records
    original_publish = literature_transactions._publish
    entered, completed = threading.Event(), threading.Event()
    future = None

    def withdraw():
        entered.set()
        value = withdraw_material_result(root, request_id=result["request_id"],
                                         receipt_sha256=result["result_ref"]["receipt_sha256"])
        completed.set()
        return value

    with ThreadPoolExecutor(max_workers=1) as pool:
        def before_write():
            nonlocal future
            future = pool.submit(withdraw)
            assert entered.wait(5)
            assert not completed.wait(0.3), "Withdrawal crossed the apply dependency check"

        def writing(*args, **kwargs):
            before_write()
            return original_write(*args, **kwargs)

        def replacing(*args, **kwargs):
            before_write()
            return original_replace(*args, **kwargs)

        def publishing(*args, **kwargs):
            if kwargs.get("outcome", "committed") == "committed":
                assert not completed.is_set(), "Receipt guard ended before durable commit"
            return original_publish(*args, **kwargs)

        monkeypatch.setattr(literature_merge, "write_reference_outputs", writing)
        monkeypatch.setattr(literature_repository, "replace_literature_records", replacing)
        monkeypatch.setattr(literature_transactions, "_publish", publishing)
        literature_merge.apply_literature_merge(root, packet_hash=result["merge_preview"]["packet_hash"])
        assert future is not None and future.result(timeout=10)


def test_title_only_material_identity_cannot_validate_a_provider_doi_against_itself(tmp_path):
    from draftpaper_cli.literature_repository import project_registry_items

    root = _shared_material_project(tmp_path, doi="")
    work_id = project_registry_items(root)[0]["work_id"]

    def runner(command, **kwargs):
        Path(command[command.index("--output") + 1]).write_text(json.dumps({
            "markdown": "# X-ray galaxy population classification methods\nDOI: 10.1000/unrelated\nMethods\nX-ray galaxy population evidence.",
            "article": {"metadata": {"doi": "10.1000/unrelated"}},
        }), encoding="utf-8")
        return {"returncode": 0}

    result = _shared_fetch_api()(root, work_id=work_id, allow_network=True,
                                document_class="published-public", runner=runner)
    assert result["status"] == "awaiting_review"


@pytest.mark.parametrize("alteration", ["wrong_identity", "extra_field"])
def test_material_apply_reconstructs_identity_and_the_permitted_delta(tmp_path, alteration):
    from draftpaper_cli.literature_fetch_requests import _identity, material_merge_context
    from draftpaper_cli.literature_merge import apply_literature_merge, build_literature_merge_preview
    from draftpaper_cli.literature_repository import project_registry_items

    root = _shared_material_project(tmp_path)
    before = project_registry_items(root)
    if alteration == "wrong_identity":
        def wrong(command, **kwargs):
            Path(command[command.index("--output") + 1]).write_text(json.dumps({
                "markdown": "# X-ray galaxy population classification methods\nDOI: 10.1000/wrong\nMethods\nX-ray galaxy population evidence.",
                "article": {"metadata": {"doi": "10.1000/wrong"}},
            }), encoding="utf-8")
            return {"returncode": 0}

        decision = {"fetch": True, "query": "10.1000/xray", "work_id": before[0]["work_id"], "candidate_id": "fixture"}
        rows, manifest = _execute_fetch_decisions(root, before, [decision], {}, command=None, runner=wrong, timeout=5)
        request = manifest["requests"][0]
        _, _, context = material_merge_context(root)
        binding = {"request_id": request["request_id"], "work_id": before[0]["work_id"],
                   "result_ref": request["result_ref"], "input_identity": _identity(before[0]),
                   "document_version": None, **context}
        incoming = {**before[0], "paper_fetch_markdown_path": rows[0]["paper_fetch_markdown_path"],
                    "paper_fetch_output_sha256": rows[0]["paper_fetch_output_sha256"]}
    else:
        result = _shared_fetch_api()(root, work_id="doi:10.1000/xray", allow_network=True,
                                    document_class="published-public", runner=lambda cmd, **kw: _success(cmd))
        prepared = json.loads((root / result["merge_preview"]["preview"]).read_text(encoding="utf-8"))
        binding = prepared["source_report"]["material_request_binding"]
        incoming = {**prepared["incoming"][0], "unauthorized_material_claim": "An invented author fact"}
    packet = build_literature_merge_preview(root, incoming=[incoming], source_report={"material_request_binding": binding})
    with pytest.raises(ValueError, match="identity|delta|proposal"):
        apply_literature_merge(root, packet_hash=packet["packet_hash"])
    assert project_registry_items(root) == before


def test_material_apply_replaces_only_approved_superseded_material_fields(tmp_path):
    import hashlib
    from draftpaper_cli.literature_merge import apply_literature_merge
    from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records

    root = _shared_material_project(tmp_path)
    legacy = root / "references/fulltext/legacy.json"
    legacy.parent.mkdir(exist_ok=True)
    legacy.write_text(json.dumps({"markdown": "# Superseded material"}), encoding="utf-8")
    rows = project_registry_items(root)
    rows[0].update(paper_fetch_markdown_path="references/fulltext/legacy.json",
                   paper_fetch_output_sha256="sha256:" + hashlib.sha256(legacy.read_bytes()).hexdigest(),
                   pdf_text_excerpt="Superseded material", document_version="new-requested-version")
    replace_literature_records(root, rows)
    result = _shared_fetch_api()(root, work_id="doi:10.1000/xray", allow_network=True,
                                document_class="published-public", runner=lambda cmd, **kw: _success(cmd))
    packet = json.loads((root / result["merge_preview"]["preview"]).read_text(encoding="utf-8"))
    apply_literature_merge(root, packet_hash=result["merge_preview"]["packet_hash"])
    after = project_registry_items(root)[0]
    for field in ("paper_fetch_markdown_path", "paper_fetch_output_sha256", "pdf_text_excerpt"):
        assert after[field] == packet["incoming"][0][field], field
    assert after["manual_note"] == rows[0]["manual_note"]
    assert legacy.is_file()


@pytest.mark.parametrize("phase", ["claimed", "remote_dispatched"])
def test_shared_material_expired_pending_reaches_core_lease_handling(tmp_path, phase):
    from draftpaper_cli.literature_fetch_requests import _request_key
    from draftpaper_cli.literature_material_requests import claim_material_request, set_material_request_phase
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.paper_fetch_adapter import PAPER_FETCH_VERSION, UPSTREAM_COMMIT

    root = _shared_material_project(tmp_path)
    row = project_registry_items(root)[0]
    decision = {"fetch": True, "query": row["doi"], "work_id": row["work_id"], "candidate_id": row["work_id"]}
    runtime = {"source": "injected", "command": ["paper-fetch"], "version": PAPER_FETCH_VERSION, "upstream_commit": UPSTREAM_COMMIT}
    claim = claim_material_request(root, key=_request_key(row, decision, runtime), now=100, lease_seconds=1)
    if phase != "claimed":
        set_material_request_phase(root, claim, phase=phase, now=100)
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    result = _shared_fetch_api()(root, work_id=row["work_id"], allow_network=True,
                                document_class="published-public", runner=runner, timeout=5)
    assert result["request_id"] == claim["request_id"]
    assert result["status"] == ("awaiting_binding" if phase == "claimed" else "outcome_unknown")
    assert len(calls) == (1 if phase == "claimed" else 0)


def _items(names):
    items = [
        {"work_id": f"doi:10.1000/{name}", "doi": f"10.1000/{name}", "title": f"Research {name}", "search_context": "methods"}
        for name in names
    ]
    decisions = [{"fetch": True, "work_id": item["work_id"], "candidate_id": item["doi"], "query": item["doi"]} for item in items]
    return items, decisions


def _execute(root, runner, names):
    items, decisions = _items(names)
    return _execute_fetch_decisions(root, items, decisions, {"batch_concurrency": 1}, command=None, runner=runner, timeout=5)


def _success(command):
    if "--query-file" in command:
        queries = Path(command[command.index("--query-file") + 1]).read_text(encoding="utf-8").splitlines()
        output_dir = Path(command[command.index("--output-dir") + 1])
        output_dir.mkdir(parents=True, exist_ok=True)
        rows = []
        for index, query in enumerate(queries, start=1):
            output = output_dir / f"result-{index}.json"
            output.write_text(
                json.dumps({"markdown": f"# Methods\nEvidence for {query}", "article": {"metadata": {"doi": query}}}), encoding="utf-8"
            )
            rows.append({"index": index, "status": "ok", "output_path": str(output)})
        Path(command[command.index("--batch-results") + 1]).write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    else:
        query = command[command.index("--query") + 1]
        Path(command[command.index("--output") + 1]).write_text(
            json.dumps({"markdown": f"# Methods\nEvidence for {query}", "article": {"metadata": {"doi": query}}}), encoding="utf-8"
        )
    return {"returncode": 0}


def test_completed_fetch_reuses_per_work_receipt_after_other_batches(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    first, _ = _execute(tmp_path, runner, ["a"])
    _execute(tmp_path, runner, ["b"])
    repeated, manifest = _execute(tmp_path, runner, ["a"])
    assert len(calls) == 2, "latest global manifest cannot be the sole cache authority"
    assert manifest["attempted_count"] == 0
    assert manifest["cache_hit_count"] == 1
    assert repeated[0]["paper_fetch_markdown_path"] == first[0]["paper_fetch_markdown_path"]
    assert len(Path(first[0]["paper_fetch_markdown_path"]).name) <= 32


def test_concurrent_same_fetch_returns_pending_without_another_provider_call(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        assert len(calls) == 1, "duplicate provider execution"
        entered.set()
        assert release.wait(20)
        return _success(command)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_execute, tmp_path, runner, ["a"])
        try:
            assert entered.wait(10)
            _, pending = _execute(tmp_path, runner, ["a"])
            assert pending["attempted_count"] == 0
            assert pending["pending_count"] == 1
            assert pending["status"] == "pending"
        finally:
            release.set()
        _, completed = first.result(timeout=20)
    assert pending["requests"][0]["request_id"] == completed["requests"][0]["request_id"]


def test_overlapping_batch_fetch_claims_only_missing_work(tmp_path):
    entered = threading.Event()
    release = threading.Event()
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        if "--query-file" in command:
            entered.set()
            assert release.wait(20)
        else:
            assert command[command.index("--query") + 1] == "10.1000/d", "overlap was fetched again"
        return _success(command)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(_execute, tmp_path, runner, ["a", "b", "c"])
        try:
            assert entered.wait(10)
            _, overlap = _execute(tmp_path, runner, ["a", "b", "c", "d"])
            assert overlap["pending_count"] == 3
            assert overlap["attempted_count"] == 1
        finally:
            release.set()
        _, completed = first.result(timeout=20)
    assert completed["batch_mode"] is True
    _, cached = _execute(tmp_path, runner, ["d", "c", "b", "a"])
    assert len(calls) == 2
    assert cached["cache_hit_count"] == 4


def test_disjoint_batches_use_isolated_query_and_output_directories(tmp_path):
    barrier = threading.Barrier(2)
    files = []
    dirs = []

    def runner(command, **kwargs):
        files.append(command[command.index("--query-file") + 1])
        dirs.append(command[command.index("--output-dir") + 1])
        barrier.wait(timeout=15)
        return _success(command)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(_execute, tmp_path, runner, ["a", "b", "c"])
        b = pool.submit(_execute, tmp_path, runner, ["d", "e", "f"])
        first, first_manifest = a.result(timeout=30)
        second, second_manifest = b.result(timeout=30)
    assert len(set(files)) == 2, "batch jobs must not share a mutable query file"
    assert len(set(dirs)) == 2, "batch provider outputs must be isolated before publication"
    assert first_manifest["success_count"] == second_manifest["success_count"] == 3
    assert "10.1000/a" in first[0]["pdf_text_excerpt"]
    assert "10.1000/d" in second[0]["pdf_text_excerpt"]


def test_legacy_and_current_entrypoints_share_a_material_result(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    items, _ = _items(["a"])
    first, _ = _legacy_enrich_with_paper_fetch(tmp_path, items, runner=runner)
    second, manifest = _execute(tmp_path, runner, ["a"])
    assert len(calls) == 1
    assert manifest["cache_hit_count"] == 1
    assert first[0]["paper_fetch_markdown_path"] == second[0]["paper_fetch_markdown_path"]


def test_revoked_source_during_fetch_cannot_publish_current_material(tmp_path):
    items, decisions = _items(["a"])
    items[0]["source_records"] = [{"source_id": "local-source", "source_type": "local_import"}]
    references = tmp_path / "references"
    references.mkdir()

    def runner(command, **kwargs):
        (references / "literature_source_registry.json").write_text(
            json.dumps(
                {
                    "schema_version": "dpl.literature_source_registry.v1",
                    "sources": [{"source_id": "local-source", "retention_policy": "revoked"}],
                }
            ),
            encoding="utf-8",
        )
        return _success(command)

    result, manifest = _execute_fetch_decisions(tmp_path, items, decisions, {}, command=None, runner=runner, timeout=5)
    assert manifest["success_count"] == 0
    assert manifest["failures"][0]["reason"] == "body_access_restricted"
    assert not result[0].get("pdf_text_excerpt")


def test_duplicate_alias_checks_its_own_source_permissions(tmp_path):
    items, decisions = _items(["a", "a"])
    items[1]["current_project_use"] = "retain_only"
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    result, manifest = _execute_fetch_decisions(tmp_path, items, decisions, {}, command=None, runner=runner, timeout=5)
    assert len(calls) == 1
    assert result[0].get("pdf_text_excerpt")
    assert not result[1].get("pdf_text_excerpt"), "coalescing cannot confer another source's permission"
    assert manifest["failures"][0]["reason"] == "body_access_restricted"


def test_global_legacy_cache_cannot_bypass_current_permissions(tmp_path):
    first, _ = _execute(tmp_path, lambda command, **kwargs: _success(command), ["a"])
    manifest_path = tmp_path / "references/paper_fetch_manifest.json"
    legacy = json.loads(manifest_path.read_text(encoding="utf-8"))
    legacy.pop("requests")
    manifest_path.write_text(json.dumps(legacy), encoding="utf-8")
    items, _ = _items(["a"])
    items[0]["current_project_use"] = "retain_only"
    result, reused = _reuse_cached_fetches(tmp_path, items)
    assert reused == []
    assert not result[0].get("pdf_text_excerpt")
    assert (tmp_path / first[0]["paper_fetch_markdown_path"]).is_file()


@pytest.mark.parametrize("change_on_disk", [False, True])
def test_identity_change_during_fetch_refuses_old_binding(tmp_path, change_on_disk):
    items, decisions = _items(["a"])
    references = tmp_path / "references"
    references.mkdir()
    if change_on_disk:
        (references / "literature_items.json").write_text(json.dumps(items), encoding="utf-8")

    def runner(command, **kwargs):
        if change_on_disk:
            current = [dict(items[0], doi="10.1000/corrected")]
            (references / "literature_items.json").write_text(json.dumps(current), encoding="utf-8")
        else:
            items[0]["doi"] = "10.1000/corrected"
        return _success(command)

    result, manifest = _execute_fetch_decisions(tmp_path, items, decisions, {}, command=None, runner=runner, timeout=5)
    assert manifest["success_count"] == 0
    assert manifest["failures"][0]["reason"] == "stale_input"
    assert not result[0].get("paper_fetch_output_sha256")


def test_auth_handoff_status_is_not_reported_as_generic_failure(tmp_path):
    _, manifest = _execute(tmp_path, lambda *args, **kwargs: {"returncode": 1, "http_status": 401}, ["a"])
    assert manifest["requests"][0]["status"] == "awaiting_user"
    assert manifest["failures"][0]["reason"] == "auth_required"


def test_remote_interrupt_is_unknown_and_not_automatically_redispatched(tmp_path):
    calls = []

    def runner(*args, **kwargs):
        calls.append(1)
        raise KeyboardInterrupt("interrupted remote execution")

    with pytest.raises(KeyboardInterrupt):
        _execute(tmp_path, runner, ["a"])
    _, manifest = _execute(tmp_path, runner, ["a"])
    assert len(calls) == 1
    assert manifest["status"] == "outcome_unknown"
    assert manifest["attempted_count"] == manifest["success_count"] == 0


def test_duplicate_work_reuses_result_without_overwriting_local_fields(tmp_path):
    items, decisions = _items(["a", "a"])
    items[0]["relevance"] = 0.9
    items[1]["relevance"] = 0.5
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    result, manifest = _execute_fetch_decisions(tmp_path, items, decisions, {}, command=None, runner=runner, timeout=5)
    assert len(calls) == 1
    assert manifest["coalesced_count"] == 1
    assert result[0]["paper_fetch_markdown_path"] == result[1]["paper_fetch_markdown_path"]
    assert [item["relevance"] for item in result] == [0.9, 0.5]


def test_document_version_change_keeps_old_material_immutable(tmp_path):
    items, decisions = _items(["a"])
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        output = Path(command[command.index("--output") + 1])
        output.write_text(json.dumps({"markdown": f"# Methods\nDocument version {len(calls)}"}), encoding="utf-8")
        return {"returncode": 0}

    first, _ = _execute_fetch_decisions(tmp_path, items, decisions, {}, command=None, runner=runner, timeout=5)
    old = tmp_path / first[0]["paper_fetch_markdown_path"]
    original = old.read_bytes()
    decisions[0]["document_version"] = "v2"
    second, _ = _execute_fetch_decisions(tmp_path, items, decisions, {}, command=None, runner=runner, timeout=5)
    assert len(calls) == 2
    assert old.read_bytes() == original
    assert first[0]["paper_fetch_markdown_path"] != second[0]["paper_fetch_markdown_path"]


def test_signed_query_is_not_persisted_in_claim_or_receipt(tmp_path):
    items, decisions = _items(["a"])
    decisions[0]["query"] = "https://example.org/paper?version=2&token=secret-credential"
    _, manifest = _execute_fetch_decisions(
        tmp_path, items, decisions, {}, command=None, runner=lambda command, **kwargs: _success(command), timeout=5
    )
    assert manifest["success_count"] == 1
    paths = [
        *tmp_path.glob(".draftpaper/literature-requests/*.json"),
        *tmp_path.glob("references/fulltext/acquisition_receipts/*.json"),
        tmp_path / "references/paper_fetch_queries.txt",
    ]
    assert paths
    assert all("secret-credential" not in path.read_text(encoding="utf-8") for path in paths)


def test_acquisition_receipt_schema_is_registered_and_validates_actual_output(tmp_path):
    from importlib.resources import files
    from jsonschema import Draft202012Validator
    from draftpaper_cli.schema_registry import schema_family

    _execute(tmp_path, lambda command, **kwargs: _success(command), ["a"])
    assert schema_family("dpl.literature_acquisition_receipt.v1") == "literature_acquisition_receipt"
    schema = json.loads(
        files("draftpaper_cli").joinpath("resources/schemas/literature_acquisition_receipt_v1.json").read_text(encoding="utf-8")
    )
    receipt = json.loads(next(tmp_path.glob("references/fulltext/acquisition_receipts/*.json")).read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(receipt)
    receipt["identity_status"] = "verified"
    assert list(Draft202012Validator(schema).iter_errors(receipt))


def test_quarantining_one_work_does_not_move_another_work_material(tmp_path):
    from draftpaper_cli.postfetch_relevance import _quarantine_generated_fetches

    def runner(command, **kwargs):
        Path(command[command.index("--output") + 1]).write_text(
            json.dumps({"markdown": "# Shared generic provider response"}), encoding="utf-8"
        )
        return {"returncode": 0}

    first, _ = _execute(tmp_path, runner, ["a"])
    second, _ = _execute(tmp_path, runner, ["b"])
    _quarantine_generated_fetches(tmp_path, [first[0]])
    assert (tmp_path / second[0]["paper_fetch_markdown_path"]).is_file(), "one rejected work cannot invalidate another binding"
    reused, manifest = _execute(tmp_path, runner, ["b"])
    assert manifest["cache_hit_count"] == 1
    assert reused[0].get("pdf_text_excerpt")


def test_postfetch_rejection_requires_review_instead_of_repeated_download(tmp_path):
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch
    from draftpaper_cli.project_scaffold import create_project

    root = create_project(root=tmp_path, idea="Euclid galaxy morphology", field="astronomy").path
    contract = {
        "schema_version": "dpl.literature_query.v3",
        "entity_anchors": ["Euclid", "galaxy"],
        "discipline_hypotheses": ["astronomy"],
        "discipline_anchors": [],
        "method_anchors": [],
        "generic_terms": [],
        "optional_terms": [],
    }
    (root / "references/query_contract.json").write_text(json.dumps(contract), encoding="utf-8")
    candidate = {
        "title": "Euclid galaxy morphology",
        "doi": "10.1000/euclid",
        "authors": ["A. Author"],
        "year": "2025",
        "search_context": "methods",
    }
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        Path(command[command.index("--output") + 1]).write_text(
            json.dumps(
                {
                    "markdown": "# Ecology\nBiodiversity ecosystem research.",
                    "article": {
                        "metadata": {
                            "title": "Ecological biodiversity",
                            "doi": "10.1000/euclid",
                            "authors": ["B. Researcher"],
                            "year": "2018",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        return {"returncode": 0}

    active, _ = enrich_with_paper_fetch(root, [dict(candidate)], runner=runner)
    assert active == []
    active, manifest = enrich_with_paper_fetch(root, [dict(candidate)], runner=runner)
    assert active == []
    assert len(calls) == 1, "known rejected material requires review, not another automatic fetch"
    assert manifest["requests"][0]["status"] == "awaiting_user"


def test_provider_execution_does_not_hold_the_project_lock(tmp_path):
    from draftpaper_cli.state_kernel import file_lock

    acquired = threading.Event()

    def reader():
        with file_lock(tmp_path.resolve()):
            acquired.set()

    def runner(command, **kwargs):
        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        assert acquired.wait(5), "slow provider cannot block unrelated project reads"
        thread.join(timeout=5)
        return _success(command)

    _, manifest = _execute(tmp_path, runner, ["a"])
    assert manifest["success_count"] == 1


@pytest.mark.parametrize("status", ["pending", "outcome_unknown", "awaiting_user", "degraded"])
def test_prefetch_cache_does_not_hide_other_unfinished_work(tmp_path, monkeypatch, status):
    import draftpaper_cli.paper_fetch_adapter as adapter

    (tmp_path / "references").mkdir()
    (tmp_path / "references/query_contract.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(adapter, "load_literature_fetch_policy", lambda *args, **kwargs: {"mode": "evidence_on_demand"})
    monkeypatch.setattr(adapter, "apply_relevance_gate", lambda items, contract, *, scope_observations=None: (items, []))
    monkeypatch.setattr(adapter, "resolve_literature_identities", lambda root, items, **kwargs: (items, {}))
    monkeypatch.setattr(
        adapter,
        "_reuse_cached_fetches",
        lambda root, items: (items, [{"work_id": "cached-work", "path": "references/fulltext/cached.json"}]),
    )
    monkeypatch.setattr(
        adapter,
        "_execute_fetch_decisions",
        lambda root, items, *args, **kwargs: (
            items,
            {"status": status, "attempted_count": 0, "outputs": [], "requests": [{"work_id": "other-work", "status": status}]},
        ),
    )
    monkeypatch.setattr(adapter, "assess_postfetch_candidates", lambda root, items, *args, **kwargs: (items, [], {}))
    _, manifest = adapter.enrich_with_paper_fetch(tmp_path, [])
    assert manifest["status"] == status
    assert manifest["cache_hit_count"] == 1


def test_current_manifest_cannot_override_requested_document_version(tmp_path):
    from draftpaper_cli.paper_fetch_adapter import enrich_with_paper_fetch
    from draftpaper_cli.project_scaffold import create_project

    root = create_project(root=tmp_path, idea="Euclid galaxy morphology", field="astronomy").path
    contract = {
        "schema_version": "dpl.literature_query.v3",
        "entity_anchors": ["Euclid", "galaxy"],
        "discipline_hypotheses": ["astronomy"],
        "discipline_anchors": [],
        "method_anchors": [],
        "generic_terms": [],
        "optional_terms": [],
    }
    (root / "references/query_contract.json").write_text(json.dumps(contract), encoding="utf-8")
    candidate = {
        "title": "Euclid galaxy morphology",
        "doi": "10.1000/euclid",
        "authors": ["A. Author"],
        "year": "2025",
        "search_context": "methods",
    }
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        Path(command[command.index("--output") + 1]).write_text(
            json.dumps(
                {
                    "markdown": f"# Euclid galaxy morphology\nGalaxy redshift astrophysics version {len(calls)}.",
                    "article": {"metadata": candidate},
                }
            ),
            encoding="utf-8",
        )
        return {"returncode": 0}

    first, _ = enrich_with_paper_fetch(root, [dict(candidate)], runner=runner)
    old = root / first[0]["paper_fetch_markdown_path"]
    before = old.read_bytes()
    newer = dict(candidate, document_version="v2")
    second, _ = enrich_with_paper_fetch(root, [newer], runner=runner)
    assert len(calls) == 2, "global latest-manifest cache must not bypass semantic request keys"
    assert old.read_bytes() == before
    assert first[0]["paper_fetch_markdown_path"] != second[0]["paper_fetch_markdown_path"]


def test_material_changed_after_executor_validation_is_not_published(tmp_path, monkeypatch):
    import draftpaper_cli.paper_fetch_adapter as adapter

    original = adapter._execute_claimed_fetches

    def altered(root, items, targets, policy, **kwargs):
        result = original(root, items, targets, policy, **kwargs)
        path = root / kwargs["manifest"]["outputs"][0]["path"]
        path.write_text(json.dumps({"markdown": "# Altered after validation"}), encoding="utf-8")
        return result

    monkeypatch.setattr(adapter, "_execute_claimed_fetches", altered)
    result, manifest = _execute(tmp_path, lambda command, **kwargs: _success(command), ["a"])
    assert manifest["success_count"] == 0
    assert manifest["failures"][0]["reason"] == "invalid_content"
    assert not result[0].get("paper_fetch_output_sha256")


def test_corrected_canonical_identity_blocks_old_candidate_cache(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return _success(command)

    _execute(tmp_path, runner, ["a"])
    current, _ = _items(["a"])
    current[0]["doi"] = "10.1000/corrected"
    (tmp_path / "references/literature_items.json").write_text(json.dumps(current), encoding="utf-8")
    result, manifest = _execute(tmp_path, runner, ["a"])
    assert len(calls) == 1
    assert manifest["cache_hit_count"] == 0
    assert manifest["failures"][0]["reason"] == "identity_conflict"
    assert not result[0].get("pdf_text_excerpt")


@pytest.mark.parametrize("cached", [False, True])
def test_permission_change_between_precheck_and_claim_blocks_body_io(tmp_path, monkeypatch, cached):
    import draftpaper_cli.literature_fetch_requests as requests

    items, decisions = _items(["a"])
    items[0]["source_records"] = [{"source_id": "local-source", "source_type": "local_import"}]
    if cached:
        _execute_fetch_decisions(
            tmp_path, items, decisions, {}, command=None, runner=lambda command, **kwargs: _success(command), timeout=5
        )
    original_claim = requests.claim_material_request

    def revoke(*args, **kwargs):
        (tmp_path / "references/literature_source_registry.json").write_text(
            json.dumps(
                {
                    "schema_version": "dpl.literature_source_registry.v1",
                    "sources": [{"source_id": "local-source", "retention_policy": "revoked"}],
                }
            ),
            encoding="utf-8",
        )
        return original_claim(*args, **kwargs)

    def forbidden(*args, **kwargs):
        pytest.fail("revoked body cannot be read or fetched after the precheck")

    monkeypatch.setattr(requests, "claim_material_request", revoke)
    monkeypatch.setattr(requests, "_material", forbidden)
    result, manifest = _execute_fetch_decisions(tmp_path, items, decisions, {}, command=None, runner=forbidden, timeout=5)
    assert manifest["success_count"] == manifest["cache_hit_count"] == 0
    assert manifest["failures"][0]["reason"] == "body_access_restricted"
    assert not result[0].get("pdf_text_excerpt")
