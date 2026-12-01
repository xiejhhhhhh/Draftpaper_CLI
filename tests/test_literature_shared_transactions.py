from __future__ import annotations

import json
from fnmatch import fnmatchcase
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from draftpaper_cli.document_parse_binding import bind_document_parse
from draftpaper_cli.literature_merge import apply_literature_merge, build_literature_merge_preview
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Shared literature evidence", field="science").path
    items = [{"title": "Canonical shared research evidence", "doi": "10.1000/shared", "work_id": "doi:10.1000/shared", "reference_origin": "manual", "abstract": "A research study with shared evidence and reproducible methods."}]
    write_reference_outputs(root, items)
    return root


def _receipt():
    return {"input_sha256": "sha256:shared-pdf", "document_id": "sha256:shared-pdf", "work_id": "doi:10.1000/shared", "parser": "pypdf", "parser_version": "1", "route": "pypdf", "status": "parsed", "identity_status": "bound"}


def test_managed_command_can_rollback_failed_literature_publication_without_losing_author_note(tmp_path, monkeypatch):
    from draftpaper_cli.command_registry import COMMAND_SPECS
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot
    from draftpaper_cli.write_set_guard import WriteSetGuard

    root = _project(tmp_path)
    targets = [root / "references/library.bib", root / "references/literature_summaries/index.html",
               root / "references/review/index.html", root / "references/literature_items.json"]
    before = {path: path.read_bytes() for path in targets}
    note = root / "author-note.md"
    note.write_text("old note", encoding="utf-8")
    guard = WriteSetGuard(root, COMMAND_SPECS["rebuild-literature-index"])

    def late_failure(*args, **kwargs):
        note.write_text("new author edit", encoding="utf-8")
        raise RuntimeError("late managed projection failure")

    monkeypatch.setattr("draftpaper_cli.references._write_literature_output_manifest", late_failure)
    with guard.observe_managed_writes(), pytest.raises(RuntimeError, match="late managed projection failure"):
        write_reference_outputs(root, [{"title": "A changed candidate", "reference_origin": "manual"}])

    result = guard.rollback_violations(guard.assess())
    assert all(path.read_bytes() == value for path, value in before.items())
    assert note.read_text(encoding="utf-8") == "new author edit"
    assert "author-note.md" in result["preserved_unattributed"]
    assert read_shared_literature_snapshot(root)["status"] == "available"


def test_collect_sources_publishes_a_complete_readable_commit(tmp_path):
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot
    from draftpaper_cli.literature_sources import collect_literature_sources, register_literature_source
    from draftpaper_cli.literature_transactions import literature_transaction

    root = _project(tmp_path)
    source = tmp_path / "records.json"
    source.write_text(json.dumps([{"title": "Local source study"}]), encoding="utf-8")
    register_literature_source(root, source_type="structured_file", path=source)
    collect_literature_sources(root)
    with literature_transaction(root):
        pass
    before = read_shared_literature_snapshot(root)
    library = (root / "references/literature_items.json").read_bytes()
    source.write_text(json.dumps([{"title": "Local source study"}, {"title": "Second source study"}]), encoding="utf-8")
    assert collect_literature_sources(root)["item_count"] == 2
    after = read_shared_literature_snapshot(root)
    assert after["status"] == "available"
    assert after["commit_id"] != before["commit_id"]
    assert (root / "references/literature_items.json").read_bytes() == library


def test_collection_runs_unlocked_and_rejects_changed_source_configuration(tmp_path, monkeypatch):
    from draftpaper_cli import literature_sources
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot

    root = _project(tmp_path)
    source = tmp_path / "records.json"
    source.write_text("[]", encoding="utf-8")
    literature_sources.register_literature_source(root, source_type="structured_file", path=source)
    literature_sources.collect_literature_sources(root)
    output = root / "references/literature_source_collection.json"
    before = output.read_bytes()
    collect = literature_sources.collect_registered_sources

    def changed_during_collection(*args, **kwargs):
        result = collect(*args, **kwargs)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(literature_sources.register_literature_source, root, source_type="structured_file", path=source, context="methods").result(timeout=10)
        return result

    monkeypatch.setattr(literature_sources, "collect_registered_sources", changed_during_collection)
    with pytest.raises(ValueError, match="[Ss]ource.*changed"):
        literature_sources.collect_literature_sources(root)
    assert output.read_bytes() == before
    assert literature_sources._read_registry(root)["sources"][0]["context"] == "methods"
    assert read_shared_literature_snapshot(root)["status"] == "available"


def test_merge_failure_preserves_new_unmanaged_files_without_copying_library(tmp_path, monkeypatch):
    root = _project(tmp_path)
    before = (root / "references/literature_items.json").read_bytes()
    pdf = root / "references/pdfs/original.pdf"
    pdf.parent.mkdir(exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 original")
    preview = build_literature_merge_preview(root, incoming=[{"title": "Another study", "abstract": "Shared research."}])
    sentinel = root / "references/user-note.txt"

    def fail_write(*args, **kwargs):
        sentinel.write_text("User material created during apply", encoding="utf-8")
        (root / "references/literature_items.json").write_text("[]", encoding="utf-8")
        raise RuntimeError("simulated projection failure")

    monkeypatch.setattr("draftpaper_cli.literature_merge.write_reference_outputs", fail_write)
    with pytest.raises(RuntimeError, match="projection failure"):
        apply_literature_merge(root, packet_hash=preview["packet_hash"])
    assert sentinel.read_text(encoding="utf-8") == "User material created during apply"
    assert pdf.read_bytes() == b"%PDF-1.4 original"
    assert (root / "references/literature_items.json").read_bytes() == before
    receipt = json.loads((root / "references/literature_merge_receipt.json").read_text(encoding="utf-8"))
    assert receipt["status"] == "rolled_back"
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot

    assert read_shared_literature_snapshot(root)["status"] == "available"


def test_merge_never_copies_the_pdf_library_for_rollback(tmp_path, monkeypatch):
    root = _project(tmp_path)
    preview = build_literature_merge_preview(root, incoming=[])

    def forbidden(*args, **kwargs):
        pytest.fail("whole-directory backups are forbidden")

    monkeypatch.setattr("shutil.copytree", forbidden)
    assert apply_literature_merge(root, packet_hash=preview["packet_hash"])["status"] == "applied"


def test_parse_projection_failure_restores_library_records(tmp_path, monkeypatch):
    root = _project(tmp_path)
    paths = [root / "references/literature_items.json", root / "references/literature_work_registry.json"]
    before = {path: path.read_bytes() for path in paths}

    def fail_refresh(*args, **kwargs):
        raise RuntimeError("simulated refresh failure")

    monkeypatch.setattr("draftpaper_cli.references.refresh_reference_outputs", fail_refresh)
    with pytest.raises(RuntimeError, match="refresh failure"):
        bind_document_parse(root, receipt=_receipt(), normalized={"work_id": "doi:10.1000/shared", "document_id": "sha256:shared-pdf"}, passages=[{"text": "Evidence", "page": 1}])
    assert all(path.read_bytes() == content for path, content in before.items())


def test_same_parse_key_cannot_overwrite_different_evidence(tmp_path):
    root = _project(tmp_path)
    normalized = {"work_id": "doi:10.1000/shared", "document_id": "sha256:shared-pdf"}
    first = bind_document_parse(root, receipt=_receipt(), normalized=normalized, passages=[{"text": "Original evidence", "page": 1}])
    document = root / first["normalized_output"]
    before = document.read_bytes()
    with pytest.raises(ValueError, match="[Ii]mmutable|[Cc]onflict"):
        bind_document_parse(root, receipt=_receipt(), normalized={**normalized, "changed": True}, passages=[{"text": "Different evidence", "page": 1}])
    assert document.read_bytes() == before


def test_shared_snapshot_matches_canonical_records_and_detects_projection_tamper(tmp_path):
    from draftpaper_cli import literature_repository

    root = _project(tmp_path)
    reader = getattr(literature_repository, "read_shared_literature_snapshot", None)
    assert callable(reader), "Core needs a stable shared snapshot reader"
    snapshot = reader(root)
    assert snapshot["status"] == "available"
    assert snapshot["items"][0]["work_id"] == "doi:10.1000/shared"
    assert snapshot["commit_id"]
    (root / "references/literature_items.json").write_text(json.dumps([]), encoding="utf-8")
    with pytest.raises(ValueError, match="[Cc]hanged|[Ii]ntegrity|[Pp]rojection"):
        reader(root)


def test_compatibility_drift_cannot_replace_the_authoritative_library(tmp_path):
    root = _project(tmp_path)
    registry = root / "references/literature_work_registry.json"
    before = registry.read_bytes()
    (root / "references/literature_items.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="[Cc]onflict|[Pp]rojection|[Cc]hanged"):
        write_reference_outputs(root, [])
    assert registry.read_bytes() == before


def test_shared_reader_waits_for_writer_and_nested_calls_do_not_deadlock(tmp_path):
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot
    from draftpaper_cli.literature_transactions import literature_transaction

    root = _project(tmp_path)
    holding = threading.Event()
    release = threading.Event()
    reading = threading.Event()

    def writer():
        with literature_transaction(root):
            with literature_transaction(root):
                holding.set()
                assert release.wait(5)

    def reader():
        reading.set()
        return read_shared_literature_snapshot(root)

    with ThreadPoolExecutor(max_workers=2) as pool:
        write_job = pool.submit(writer)
        assert holding.wait(5)
        read_job = pool.submit(reader)
        try:
            assert reading.wait(5)
            assert not read_job.done()
        finally:
            release.set()
        write_job.result(timeout=5)
        assert read_job.result(timeout=5)["status"] == "available"


def test_incomplete_commit_is_recovered_before_next_core_write(tmp_path, monkeypatch):
    from draftpaper_cli import literature_transactions
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot

    root = _project(tmp_path)
    path = root / "references/literature_items.json"
    before = path.read_bytes()
    restore = literature_transactions._restore

    def interrupted_restore(*args):
        raise RuntimeError("simulated interruption during rollback")

    monkeypatch.setattr(literature_transactions, "_restore", interrupted_restore)
    with pytest.raises(RuntimeError, match="interruption"):
        with literature_transactions.literature_transaction(root):
            path.write_text("[]", encoding="utf-8")
            raise RuntimeError("original projection failure")
    with pytest.raises(ValueError, match="incomplete"):
        read_shared_literature_snapshot(root)
    monkeypatch.setattr(literature_transactions, "_restore", restore)
    with literature_transactions.literature_transaction(root):
        assert path.read_bytes() == before
    assert read_shared_literature_snapshot(root)["status"] == "available"
    assert not list((root / ".draftpaper/literature-transactions").glob("*/*.bak"))


@pytest.mark.parametrize("command", ["rebuild-literature-index", "sync-literature-sources", "apply-literature-sync", "parse-literature-document"])
def test_cli_allows_only_scoped_literature_transaction_metadata(command):
    from draftpaper_cli.command_registry import COMMAND_SPECS

    globs = COMMAND_SPECS[command].allowed_write_globs
    assert any(fnmatchcase(".draftpaper/literature_transaction.json", pattern) for pattern in globs)
    assert any(fnmatchcase(".draftpaper/literature-transactions/abc/0.bak", pattern) for pattern in globs)


def test_unknown_recovery_contract_cannot_be_silently_ignored(tmp_path):
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot

    root = _project(tmp_path)
    journal = root / ".draftpaper/literature_transaction.json"
    journal.write_text(json.dumps({"schema_version": "unknown.v99", "status": "committed"}), encoding="utf-8")
    with pytest.raises(ValueError, match="[Ii]ncompatible|[Ii]nvalid"):
        read_shared_literature_snapshot(root)


def test_failed_nonproject_write_does_not_create_transaction_artifacts(tmp_path):
    root = tmp_path / "not-a-project"
    with pytest.raises(Exception):
        write_reference_outputs(root, [])
    assert not (root / ".draftpaper").exists()


def test_successful_rollback_cleans_only_its_own_backup_files(tmp_path):
    from draftpaper_cli.literature_transactions import literature_transaction

    root = _project(tmp_path)
    with pytest.raises(RuntimeError, match="projection"):
        with literature_transaction(root):
            raise RuntimeError("projection failed")
    assert not list((root / ".draftpaper/literature-transactions").glob("*/*.bak"))


def test_interrupted_rollback_receipt_keeps_recovery_backups(tmp_path, monkeypatch):
    from draftpaper_cli import literature_transactions

    root = _project(tmp_path)
    atomic = literature_transactions.atomic_write_json

    def interrupted(path, payload):
        if path.name == "literature_transaction.json" and payload.get("status") == "rolled_back":
            raise OSError("simulated interruption publishing rollback receipt")
        return atomic(path, payload)

    monkeypatch.setattr(literature_transactions, "atomic_write_json", interrupted)
    with pytest.raises(OSError, match="interruption"):
        with literature_transactions.literature_transaction(root):
            raise RuntimeError("projection failed")
    assert list((root / ".draftpaper/literature-transactions").glob("*/*.bak"))
    monkeypatch.setattr(literature_transactions, "atomic_write_json", atomic)
    with literature_transactions.literature_transaction(root):
        pass


def test_failed_projection_restores_project_and_all_stage_state(tmp_path, monkeypatch):
    root = _project(tmp_path)
    paths = [root / "project.json", root / "project.yaml", *root.glob("*/stage_manifest.json")]
    before = {path: path.read_bytes() for path in paths}

    def fail_manifest(*args, **kwargs):
        raise RuntimeError("late output manifest failure")

    monkeypatch.setattr("draftpaper_cli.references._write_literature_output_manifest", fail_manifest)
    with pytest.raises(RuntimeError, match="late output manifest"):
        write_reference_outputs(root, [])
    assert all(path.read_bytes() == content for path, content in before.items())


def test_nonliterature_stage_update_does_not_invalidate_shared_records(tmp_path):
    from draftpaper_cli.literature_repository import read_shared_literature_snapshot
    from draftpaper_cli.project_state import update_stage_status

    root = _project(tmp_path)
    before = read_shared_literature_snapshot(root)
    update_stage_status(root, "data", "draft")
    after = read_shared_literature_snapshot(root)
    assert after["status"] == "available"
    assert after["registry_hash"] == before["registry_hash"]


def test_concurrent_stage_update_is_not_lost_by_literature_rollback(tmp_path, monkeypatch):
    from draftpaper_cli import literature_transactions, project_state
    from draftpaper_cli.literature_transactions import literature_transaction
    from draftpaper_cli.project_state import load_project, update_stage_status

    root = _project(tmp_path)
    baseline_reference_state = dict(load_project(root).metadata["stages"]["references"])
    holding = threading.Event()
    release = threading.Event()
    started = threading.Event()
    state_lock_acquired = threading.Event()
    stage_thread = []
    original_lock = project_state.file_lock
    transaction_lock = literature_transactions.file_lock
    events = []
    io_phase_timeout = 60

    @contextmanager
    def track_transaction_lock(target):
        with transaction_lock(target):
            try:
                yield
            finally:
                if target == root:
                    events.append("literature_releasing")

    @contextmanager
    def track_lock(target):
        is_stage = stage_thread and threading.get_ident() == stage_thread[0] and target == root
        if is_stage:
            started.set()
        with original_lock(target):
            if is_stage:
                state_lock_acquired.set()
                events.append("stage_acquired")
            yield

    monkeypatch.setattr(project_state, "file_lock", track_lock)
    monkeypatch.setattr(literature_transactions, "file_lock", track_transaction_lock)

    def failing_writer():
        with pytest.raises(RuntimeError, match="projection"):
            with literature_transaction(root):
                update_stage_status(root, "references", "failed")
                holding.set()
                assert release.wait(2 * io_phase_timeout), "the stage writer did not reach the lock check"
                raise RuntimeError("projection failed")

    def stage_writer():
        stage_thread.append(threading.get_ident())
        return update_stage_status(root, "data", "completed")

    with ThreadPoolExecutor(max_workers=2) as pool:
        failing = pool.submit(failing_writer)
        try:
            if not holding.wait(io_phase_timeout):
                if failing.done():
                    failing.result()
                pytest.fail("The failing transaction did not reach its synchronization point")
            updating = pool.submit(stage_writer)
            assert started.wait(io_phase_timeout)
            assert not state_lock_acquired.wait(0.3), "project state must share the transaction lock"
        finally:
            release.set()
        failing.result(timeout=io_phase_timeout)
        updating.result(timeout=io_phase_timeout)
    assert events.index("literature_releasing") < events.index("stage_acquired")
    assert load_project(root).metadata["stages"]["data"]["status"] == "completed"
    assert load_project(root).metadata["stages"]["references"] == baseline_reference_state
