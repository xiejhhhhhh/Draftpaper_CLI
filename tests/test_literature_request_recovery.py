from __future__ import annotations

import importlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from draftpaper_cli import literature_material_requests as requests
from draftpaper_cli.project_scaffold import create_project


def _api():
    try:
        return importlib.import_module("draftpaper_cli.literature_request_recovery")
    except ModuleNotFoundError:
        pytest.fail("Core needs an explicit hash-bound material recovery operation")


def _held(tmp_path, status="awaiting_user"):
    root = create_project(root=tmp_path, idea="Controlled material recovery", field="science").path
    key = {"kind": "test-recovery", "work_id": "doi:10.1000/recovery"}
    claim = requests.claim_material_request(root, key=key)
    requests.finish_material_request(root, claim, status=status)
    return root, key, claim


def test_recovery_preview_is_read_only_and_does_not_grant_material_access(tmp_path):
    root, _, claim = _held(tmp_path)
    path = root / claim["request_path"]
    before = path.read_bytes()
    preview = _api().recover_literature_request(root, request_id=claim["request_id"])
    assert preview["status"] == "previewed"
    assert preview["packet_hash"].startswith("sha256:")
    assert preview["next_action"] == "rerun_original_material_command"
    assert preview["release_eligible"] is False
    assert path.read_bytes() == before
    assert not (root / ".draftpaper/literature-request-recoveries").exists()


def test_unknown_result_requires_reviewed_hash_and_explicit_duplicate_ack(tmp_path):
    root, _, claim = _held(tmp_path, "outcome_unknown")
    api = _api()
    preview = api.recover_literature_request(root, request_id=claim["request_id"])
    assert preview["requires_duplicate_risk_acknowledgement"] is True
    with pytest.raises(ValueError, match="[Hh]ash|[Pp]review"):
        api.recover_literature_request(root, request_id=claim["request_id"], apply=True)
    with pytest.raises(ValueError, match="[Aa]cknowledge|[Rr]isk"):
        api.recover_literature_request(root, request_id=claim["request_id"], apply=True, packet_hash=preview["packet_hash"])
    assert requests.claim_material_request(root, key={"kind": "test-recovery", "work_id": "doi:10.1000/recovery"})["status"] == "outcome_unknown"


def test_recovery_authorizes_one_claim_fences_old_owner_and_is_idempotent(tmp_path):
    root, key, old = _held(tmp_path, "outcome_unknown")
    api = _api()
    preview = api.recover_literature_request(root, request_id=old["request_id"])
    options = dict(request_id=old["request_id"], apply=True, packet_hash=preview["packet_hash"], acknowledge_duplicate_risk=True)
    applied = api.recover_literature_request(root, **options)
    assert applied["status"] == "retry_authorized"
    assert applied["material_request_status"] == "retry_ready"
    state = (root / old["request_path"]).read_bytes()
    assert api.recover_literature_request(root, **options)["status"] == "retry_authorized"
    assert (root / old["request_path"]).read_bytes() == state
    successor = requests.claim_material_request(root, key=key)
    assert successor["status"] == "claimed" and successor["attempt"] == 2
    assert successor["owner_token"] != old["owner_token"]
    with pytest.raises(ValueError, match="[Ss]tale|[Oo]wner"):
        requests.set_material_request_phase(root, old, phase="executing")
    assert requests.claim_material_request(root, key=key)["status"] == "pending"
    with pytest.raises(ValueError, match="[Ss]tale|[Cc]hanged"):
        api.recover_literature_request(root, **options)


def test_recovery_rejects_changed_input_and_live_pending_requests(tmp_path):
    root, key, claim = _held(tmp_path)
    api = _api()
    preview = api.recover_literature_request(root, request_id=claim["request_id"])
    path = root / claim["request_path"]
    value = json.loads(path.read_text(encoding="utf-8"))
    value["updated_at"] += 1
    path.write_text(json.dumps(value), encoding="utf-8")
    with pytest.raises(ValueError, match="[Ss]tale|[Cc]hanged|[Hh]ash"):
        api.recover_literature_request(root, request_id=claim["request_id"], apply=True, packet_hash=preview["packet_hash"])
    live = requests.claim_material_request(root, key={**key, "new": True})
    blocked = api.recover_literature_request(root, request_id=live["request_id"])
    assert blocked["status"] == "blocked" and blocked["reason"] == "request_not_recoverable"


@pytest.mark.parametrize("crash_at", ["request", "completion"])
def test_recovery_replays_partial_publication_without_repeating_work(tmp_path, monkeypatch, crash_at):
    root, key, claim = _held(tmp_path)
    api = _api()
    preview = api.recover_literature_request(root, request_id=claim["request_id"])
    original = api.atomic_write_json

    def interrupted(path, value):
        if crash_at == "request" and path == root / claim["request_path"]:
            raise OSError("injected request write interruption")
        if crash_at == "completion" and value.get("schema_version") == api.SCHEMA and value.get("status") == "applied":
            raise OSError("injected recovery receipt interruption")
        return original(path, value)

    options = dict(request_id=claim["request_id"], apply=True, packet_hash=preview["packet_hash"])
    with monkeypatch.context() as patch:
        patch.setattr(api, "atomic_write_json", interrupted)
        with pytest.raises(OSError, match="injected"):
            api.recover_literature_request(root, **options)
    if crash_at == "completion":
        waiting = requests.claim_material_request(root, key=key)
        assert waiting["status"] == "pending"
        assert waiting["reason"] == "recovery_publication_incomplete"
    applied = api.recover_literature_request(root, **options)
    assert applied["status"] == "retry_authorized"
    assert requests.claim_material_request(root, key=key)["attempt"] == 2
    receipt = json.loads((root / applied["receipt_path"]).read_text(encoding="utf-8"))
    assert receipt["status"] == "applied"


def test_recovery_cannot_reset_retry_budget_or_mark_material_verified(tmp_path):
    root, key, claim = _held(tmp_path)
    path = root / claim["request_path"]
    state = json.loads(path.read_text(encoding="utf-8"))
    state["attempt"] = 3
    path.write_text(json.dumps(state), encoding="utf-8")
    before = path.read_bytes()
    preview = _api().recover_literature_request(root, request_id=claim["request_id"])
    assert preview["status"] == "blocked" and preview["reason"] == "retry_budget_exhausted"
    assert path.read_bytes() == before
    assert requests.claim_material_request(root, key=key)["status"] == "awaiting_user"


def test_recovery_command_has_narrow_write_contract_and_explicit_risk_ack():
    from draftpaper_cli.cli import build_parser
    from draftpaper_cli.command_registry import COMMAND_SPECS

    parser = build_parser()
    args = parser.parse_args(["recover-literature-request", "--project", "example", "--request-id", "a" * 64, "--apply", "--packet-hash", "sha256:" + "b" * 64, "--acknowledge-duplicate-risk"])
    assert args.acknowledge_duplicate_risk is True
    spec = COMMAND_SPECS["recover-literature-request"]
    assert spec.handler_module == "literature_request_recovery"
    assert ".draftpaper/literature-request-recoveries/*.json" in spec.allowed_write_globs
    assert ".draftpaper/**" not in spec.allowed_write_globs


def test_recovery_receipt_and_retry_ready_state_use_packaged_schemas(tmp_path):
    from importlib.resources import files
    from jsonschema import Draft202012Validator
    from draftpaper_cli.schema_registry import schema_family

    root, _, claim = _held(tmp_path)
    api = _api()
    preview = api.recover_literature_request(root, request_id=claim["request_id"])
    applied = api.recover_literature_request(root, request_id=claim["request_id"], apply=True, packet_hash=preview["packet_hash"])
    assert schema_family(api.SCHEMA) == "literature_request_recovery"
    resources = files("draftpaper_cli").joinpath("resources/schemas")
    for name, path in (("literature_request_recovery_v1.json", root / applied["receipt_path"]), ("literature_material_request_v1.json", root / claim["request_path"])):
        schema = json.loads(resources.joinpath(name).read_text(encoding="utf-8"))
        Draft202012Validator(schema).validate(json.loads(path.read_text(encoding="utf-8")))


def test_separate_process_claims_share_one_owner_without_duplicate_work(tmp_path):
    root, _, _ = _held(tmp_path)
    script = "from draftpaper_cli.literature_material_requests import claim_material_request; import json,sys; print(json.dumps(claim_material_request(sys.argv[1],key={'kind':'process-concurrency'})))"

    def run_child(_):
        result = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, text=True, timeout=30, check=True)
        return json.loads(result.stdout)

    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(run_child, range(2)))
    assert sorted(claim["status"] for claim in claims) == ["claimed", "pending"]
    assert claims[0]["request_id"] == claims[1]["request_id"]


def test_crashed_remote_process_stays_unknown_until_explicit_recovery(tmp_path):
    root, _, _ = _held(tmp_path)
    key = {"kind": "process-crash"}
    script = "from draftpaper_cli.literature_material_requests import claim_material_request,set_material_request_phase; import os,sys; c=claim_material_request(sys.argv[1],key={'kind':'process-crash'},now=100,lease_seconds=5); set_material_request_phase(sys.argv[1],c,phase='remote_dispatched',now=101); os._exit(27)"
    crashed = subprocess.run([sys.executable, "-c", script, str(root)], capture_output=True, text=True, timeout=30)
    assert crashed.returncode == 27
    unknown = requests.claim_material_request(root, key=key, now=106)
    assert unknown["status"] == "outcome_unknown"
    api = _api()
    preview = api.recover_literature_request(root, request_id=unknown["request_id"])
    api.recover_literature_request(root, request_id=unknown["request_id"], apply=True, packet_hash=preview["packet_hash"], acknowledge_duplicate_risk=True)
    assert requests.claim_material_request(root, key=key)["attempt"] == 2


def test_explicit_recovery_resumes_original_fetch_without_automatic_redispatch(tmp_path):
    from pathlib import Path
    from draftpaper_cli.paper_fetch_adapter import _execute_fetch_decisions

    root = create_project(root=tmp_path, idea="Recovered acquisition", field="science").path
    item = {"work_id": "doi:10.1000/resume", "doi": "10.1000/resume", "title": "Recovered acquisition"}
    decision = {"fetch": True, "work_id": item["work_id"], "candidate_id": "resume", "query": item["doi"]}
    calls = []

    def runner(command, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise KeyboardInterrupt("interrupted remote call")
        Path(command[command.index("--output") + 1]).write_text(json.dumps({"markdown": "# Methods\nRecovered article evidence"}), encoding="utf-8")
        return {"returncode": 0}

    def execute():
        return _execute_fetch_decisions(root, [item], [decision], {}, command=None, runner=runner, timeout=5)

    with pytest.raises(KeyboardInterrupt):
        execute()
    _, blocked = execute()
    assert blocked["status"] == "outcome_unknown" and len(calls) == 1
    request_id = blocked["requests"][0]["request_id"]
    api = _api()
    preview = api.recover_literature_request(root, request_id=request_id)
    api.recover_literature_request(root, request_id=request_id, apply=True, packet_hash=preview["packet_hash"], acknowledge_duplicate_risk=True)
    assert len(calls) == 1
    _, resumed = execute()
    assert resumed["success_count"] == 1 and len(calls) == 2
    _, cached = execute()
    assert cached["cache_hit_count"] == 1 and len(calls) == 2


def test_retry_ready_rechecks_a_valid_receipt_before_claiming_more_work(tmp_path):
    root, key, claim = _held(tmp_path)
    api = _api()
    path = root / claim["request_path"]
    value = json.loads(path.read_text(encoding="utf-8"))
    reference = {"receipt_path": "references/existing.json", "receipt_sha256": "a" * 64}
    value["result_ref"] = reference
    path.write_text(json.dumps(value), encoding="utf-8")
    preview = api.recover_literature_request(root, request_id=claim["request_id"])
    api.recover_literature_request(root, request_id=claim["request_id"], apply=True, packet_hash=preview["packet_hash"])
    reused = requests.claim_material_request(root, key=key, reuse_validator=lambda current: current == reference)
    assert reused["status"] == "available" and reused["attempt"] == 1


def test_recovery_does_not_bypass_current_document_permissions(tmp_path):
    from draftpaper_cli.paper_fetch_adapter import _execute_fetch_decisions

    root, _, held = _held(tmp_path)
    item = {"work_id": "doi:10.1000/restricted", "doi": "10.1000/restricted", "title": "Restricted material"}
    decision = {"fetch": True, "work_id": item["work_id"], "candidate_id": "restricted", "query": item["doi"]}
    calls = []

    def runner(*args, **kwargs):
        calls.append(1)
        return {"returncode": 1, "reason": "auth_required"}

    _, failed = _execute_fetch_decisions(root, [item], [decision], {}, command=None, runner=runner, timeout=5)
    request_id = failed["requests"][0]["request_id"]
    api = _api()
    preview = api.recover_literature_request(root, request_id=request_id)
    api.recover_literature_request(root, request_id=request_id, apply=True, packet_hash=preview["packet_hash"])
    item["current_project_use"] = "retain_only"
    before = len(calls)
    _, denied = _execute_fetch_decisions(root, [item], [decision], {}, command=None, runner=runner, timeout=5)
    assert len(calls) == before and denied["success_count"] == 0
    assert denied["failures"][0]["reason"] == "body_access_restricted"


@pytest.mark.parametrize("field,value", [("status", {}), ("previous_status", []), ("previous_phase", {}), ("acknowledge_duplicate_risk", False)])
def test_corrupt_recovery_receipt_fails_closed_with_typed_diagnostic(tmp_path, field, value):
    root, _, claim = _held(tmp_path, "outcome_unknown")
    api = _api()
    preview = api.recover_literature_request(root, request_id=claim["request_id"])
    options = dict(request_id=claim["request_id"], apply=True, packet_hash=preview["packet_hash"], acknowledge_duplicate_risk=True)
    applied = api.recover_literature_request(root, **options)
    path = root / applied["receipt_path"]
    receipt = json.loads(path.read_text(encoding="utf-8"))
    receipt[field] = value
    path.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(ValueError, match="[Rr]eceipt|[Rr]ecovery"):
        api.recover_literature_request(root, **options)


def test_material_recovery_preview_is_allowed_during_unrelated_artifact_drift(tmp_path, monkeypatch, capsys):
    from draftpaper_cli.cli import main

    root, _, claim = _held(tmp_path)
    before = (root / claim["request_path"]).read_bytes()
    refreshed = []
    monkeypatch.setattr("draftpaper_cli.cli.refresh_project_passport", lambda *args, **kwargs: refreshed.append(True))
    monkeypatch.setattr("draftpaper_cli.cli.detect_artifact_drift", lambda *args, **kwargs: {"status": "drift_detected", "hard_reconciliation_required": True})
    monkeypatch.setattr("draftpaper_cli.runtime_handshake.check_runtime_for_command", lambda *args, **kwargs: {"status": "passed"})
    code = main(["recover-literature-request", "--project", str(root), "--request-id", claim["request_id"]])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert json.loads(captured.out)["status"] == "previewed"
    assert (root / claim["request_path"]).read_bytes() == before
    assert refreshed == [], "request recovery must not adopt an unrelated scientific drift as a new baseline"


def test_all_workflow_skill_copies_document_guarded_recovery():
    from pathlib import Path

    copies = [Path(path).read_text(encoding="utf-8") for path in (
        "codex_skills/draftpaper-workflow/SKILL.md",
        ".claude/skills/draftpaper-workflow/SKILL.md",
        "draftpaper_cli/resources/draftpaper_workflow/SKILL.md",
    )]
    assert len(set(copies)) == 1
    for content in copies:
        assert "recover-literature-request" in content
        assert "--acknowledge-duplicate-risk" in content
        assert len(content.split()) < 900


@pytest.mark.parametrize("previous", ["invalid_available", "expired_undispatched"])
def test_request_recovery_budget_cannot_be_bypassed_by_cache_or_lease(previous, tmp_path):
    key = {"kind": "bounded-recovery"}
    claim = requests.claim_material_request(tmp_path, key=key, now=100, lease_seconds=5)
    for attempt in range(1, 4):
        assert claim["attempt"] == attempt
        if previous == "invalid_available":
            requests.finish_material_request(tmp_path, claim, status="available", result_ref={"receipt_path": "references/invalid.json"}, now=100 + (attempt - 1) * 10 + 1)
        next_claim = requests.claim_material_request(tmp_path, key=key, now=100 + attempt * 10, lease_seconds=5, reuse_validator=lambda _: False, retry_failed=True)
        if attempt < 3:
            claim = next_claim
    assert next_claim["status"] == "failed"
    assert next_claim["reason"] == "retry_budget_exhausted"
    assert next_claim["attempt"] == 3
    assert "owner_token" not in next_claim
