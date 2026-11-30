from __future__ import annotations

import json
import subprocess
import sys

import pytest

from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot
from draftpaper_cli.literature_transactions import COMMIT_PATH, JOURNAL_PATH, _outputs, literature_transaction
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


CRASH_WRITER = r'''
import os
import sys
from pathlib import Path
from draftpaper_cli import literature_transactions as tx
from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records

root, point = Path(sys.argv[1]), sys.argv[2]
with tx.literature_transaction(root):
    rows = project_registry_items(root)
    rows[0]["abstract"] = "Candidate material after controlled mutation"
    if point == "during_projection":
        from draftpaper_cli import literature_repository as repository
        original = repository._atomic_json
        def stop_after_compatibility_write(path, value):
            original(path, value)
            if path.name == "literature_items.json":
                os._exit(75)
        repository._atomic_json = stop_after_compatibility_write
    elif point == "before_commit":
        tx._publish = lambda *args, **kwargs: os._exit(71)
    elif point == "after_commit":
        tx._finish = lambda *args, **kwargs: os._exit(72)
    elif point == "during_rollback":
        def fail_publish(*args, **kwargs):
            raise RuntimeError("controlled publication failure")
        def partial_restore(root, journal):
            index, entry = next((i, entry) for i, entry in enumerate(journal["outputs"])
                                if entry["path"] == "references/literature_work_registry.json")
            tx.atomic_write_bytes(root / entry["path"], (tx._backup_dir(root, journal["transaction_id"]) / f"{index}.bak").read_bytes())
            os._exit(73)
        tx._publish, tx._restore = fail_publish, partial_restore
    elif point == "after_terminal":
        tx._cleanup_backups = lambda *args, **kwargs: os._exit(74)
    replace_literature_records(root, rows)
raise AssertionError("Expected controlled hard exit")
'''


@pytest.mark.parametrize("point,exit_code,keep_new", [
    ("during_projection", 75, False),
    ("before_commit", 71, False),
    ("after_commit", 72, True),
    ("during_rollback", 73, False),
    ("after_terminal", 74, True),
])
def test_hard_process_exit_recovers_one_complete_literature_version(tmp_path, point, exit_code, keep_new):
    root = create_project(root=tmp_path, idea="Hard-exit literature recovery", field="science").path
    write_reference_outputs(root, [{
        "title": "Controlled recovery evidence", "doi": "10.1000/hard-exit",
        "reference_origin": "manual", "abstract": "Original material before controlled mutation",
    }])
    sentinels = {"references/fulltext/user-sentinel.pdf": b"Keep external attachment bytes",
                 "references/user-notes.md": b"Keep author notes"}
    for relative, content in sentinels.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    before = {name: (root / name).read_bytes() for name in _outputs(root) if (root / name).is_file() and name != COMMIT_PATH}
    crashed = subprocess.run([sys.executable, "-c", CRASH_WRITER, str(root), point], capture_output=True, text=True, timeout=60)
    assert crashed.returncode == exit_code, crashed.stderr
    journal = json.loads((root / JOURNAL_PATH).read_text(encoding="utf-8"))
    assert journal["status"] == ("committed" if point == "after_terminal" else "applying")
    if point != "after_terminal":
        with pytest.raises(ValueError, match="incomplete"):
            read_shared_literature_snapshot(root)
    with literature_transaction(root):
        pass
    current = read_shared_literature_snapshot(root)
    assert current["status"] == "available" and len(current["items"]) == 1
    expected = "Candidate material after controlled mutation" if keep_new else "Original material before controlled mutation"
    assert project_registry_items(root)[0]["abstract"] == expected
    if not keep_new:
        for name, content in before.items():
            assert (root / name).read_bytes() == content, name
    for name, content in sentinels.items():
        assert (root / name).read_bytes() == content
    assert not list((root / ".draftpaper/literature-transactions").glob("*/*.bak"))
    committed = json.loads((root / COMMIT_PATH).read_text(encoding="utf-8"))
    assert committed["status"] == "complete"
    for relative in ("references/review/model.json", "references/literature_items.json"):
        assert expected in (root / relative).read_text(encoding="utf-8")


STAGED_FETCH_WRITER = r'''
import json
import os
import sys
from pathlib import Path
from draftpaper_cli import literature_fetch_requests as fetch, literature_material_requests as requests
from draftpaper_cli.paper_fetch_adapter import _execute_fetch_decisions

root = Path(sys.argv[1])
requests.time.time = lambda: 100
item = {"work_id": "doi:10.1000/staged-crash", "doi": "10.1000/staged-crash", "title": "Staged acquisition evidence"}
decision = {"fetch": True, "work_id": item["work_id"], "candidate_id": "staged", "query": item["doi"]}
original = fetch.atomic_write_bytes
def stop_after_receipt(path, content):
    original(path, content)
    if path.parent.name == "acquisition_receipts":
        os._exit(78)
fetch.atomic_write_bytes = stop_after_receipt
def runner(command, **kwargs):
    Path(command[command.index("--output") + 1]).write_text(json.dumps({"markdown": "# Methods\nSaved article evidence after a successful bounded call."}), encoding="utf-8")
    (root / "provider-call-count.txt").write_text("1", encoding="ascii")
    return {"returncode": 0}
_execute_fetch_decisions(root, [item], [decision], {}, command=None, runner=runner, timeout=5)
raise AssertionError("Expected controlled hard exit after receipt publication")
'''


@pytest.mark.parametrize("restriction", ["none", "retain_only", "ambiguous", "unsafe"])
def test_reviewed_recovery_uses_completed_staged_material_without_redispatch(tmp_path, monkeypatch, restriction):
    from draftpaper_cli.literature_request_recovery import recover_literature_request
    from draftpaper_cli.paper_fetch_adapter import _execute_fetch_decisions

    root = create_project(root=tmp_path, idea="Staged acquisition recovery", field="science").path
    item = {"work_id": "doi:10.1000/staged-crash", "doi": "10.1000/staged-crash", "title": "Staged acquisition evidence"}
    decision = {"fetch": True, "work_id": item["work_id"], "candidate_id": "staged", "query": item["doi"]}
    crashed = subprocess.run([sys.executable, "-c", STAGED_FETCH_WRITER, str(root)], capture_output=True, text=True, timeout=60)
    assert crashed.returncode == 78, crashed.stderr
    calls = []

    def forbidden_runner(*args, **kwargs):
        calls.append(1)
        raise AssertionError("Completed local material must not be fetched again")

    def execute():
        return _execute_fetch_decisions(root, [item], [decision], {}, command=None, runner=forbidden_runner, timeout=5)

    _, waiting = execute()
    assert waiting["status"] == "outcome_unknown" and calls == []
    request_id = waiting["requests"][0]["request_id"]
    prepared = recover_literature_request(root, request_id=request_id)
    recover_literature_request(root, request_id=request_id, apply=True, packet_hash=prepared["packet_hash"], acknowledge_duplicate_risk=True)
    if restriction == "retain_only":
        item["current_project_use"] = "retain_only"
    elif restriction == "ambiguous":
        receipt = next((root / "references/fulltext/acquisition_receipts").glob("*.json"))
        receipt.with_name(request_id[:16] + "-0000000000000000.json").write_bytes(receipt.read_bytes())
    elif restriction == "unsafe":
        from draftpaper_cli import literature_fetch_requests as fetch

        original = fetch._material_path
        def reject_unsafe_directory(root, relative):
            if str(relative).endswith("acquisition_receipts/probe.json"):
                raise ValueError("Unsafe acquisition material path")
            return original(root, relative)
        monkeypatch.setattr(fetch, "_material_path", reject_unsafe_directory)
    _, resumed = execute()
    assert calls == [] and (root / "provider-call-count.txt").read_text(encoding="ascii") == "1"
    if restriction == "none":
        assert resumed["cache_hit_count"] == 1 and len(resumed["outputs"]) == 1
        assert resumed["attempted_count"] == resumed["success_count"] == 0
        assert resumed["requests"][0]["attempt"] == 1
        _, replay = execute()
        assert replay["cache_hit_count"] == 1 and calls == []
    else:
        assert resumed["success_count"] == 0
        reason = {"retain_only": "body_access_restricted", "ambiguous": "ambiguous_staged_material", "unsafe": "unsafe_staged_material"}[restriction]
        assert resumed["failures"][0]["reason"] == reason
        if restriction != "retain_only":
            assert "staged" in resumed["failures"][0]["handoff"]["next_action"].lower()
