import json
import hashlib

import pytest

from draftpaper_cli import literature_sources
from draftpaper_cli.literature_repository import read_shared_literature_snapshot
from draftpaper_cli.literature_sources import list_literature_sources, register_literature_source
from draftpaper_cli.literature_transactions import literature_transaction
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import write_reference_outputs


@pytest.mark.parametrize("fault", ["schema", "shape", "duplicate", "count"])
def test_source_registry_rejects_invalid_contract_without_rewriting(tmp_path, fault):
    root = create_project(root=tmp_path, idea="Source registry contract", field="science").path
    path = root / "references/literature_source_registry.json"
    row = {"source_id": "one", "source_type": "local_folder", "path": str(tmp_path)}
    payload = {"schema_version": "dpl.literature_source_registry.v1", "sources": [row], "source_count": 1}
    if fault == "schema":
        payload["schema_version"] = "dpl.literature_source_registry.v999"
    elif fault == "shape":
        payload["sources"] = ["not a source"]
    elif fault == "duplicate":
        payload["sources"] = [row, row]
        payload["source_count"] = 2
    else:
        payload["source_count"] = 2
    path.write_text(json.dumps(payload), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="[Ss]chema|[Ii]nvalid|[Dd]uplicate|[Cc]ount"):
        list_literature_sources(root)
    with pytest.raises(ValueError):
        register_literature_source(root, source_type="local_folder", path=tmp_path)
    assert path.read_bytes() == before


def test_registering_a_source_keeps_the_shared_snapshot_committed(tmp_path):
    root = create_project(root=tmp_path / "projects", idea="Shared source", field="science").path
    write_reference_outputs(root, [{"title": "Shared source evidence", "doi": "10.1000/source", "reference_origin": "manual"}])
    sources = tmp_path / "pdfs"
    sources.mkdir()
    register_literature_source(root, source_type="local_folder", path=sources)
    first = read_shared_literature_snapshot(root)
    register_literature_source(root, source_type="local_folder", path=sources, recursive=False)
    second = read_shared_literature_snapshot(root)
    assert first["status"] == second["status"] == "available"
    assert first["registry_hash"] == second["registry_hash"]
    assert first["commit_id"] != second["commit_id"]
    manifest = json.loads((root / "references/literature_output_manifest.json").read_text(encoding="utf-8"))
    expected = "sha256:" + hashlib.sha256((root / "references/literature_source_registry.json").read_bytes()).hexdigest()
    assert manifest["source_registry_sha256"] == expected


def _restrict_source(root, source_id):
    with literature_transaction(root):
        registry = literature_sources._read_registry(root)
        source = next(row for row in registry["sources"] if row["source_id"] == source_id)
        source.update(retention_policy="revoked", access_policy="metadata_only")
        literature_sources._write_registry(root, registry)


def test_reregistering_local_source_keeps_existing_permissions(tmp_path):
    root = create_project(root=tmp_path / "projects", idea="Existing source policy", field="science").path
    folder = tmp_path / "materials"
    folder.mkdir()
    source = register_literature_source(root, source_type="local_folder", path=folder)["source"]
    _restrict_source(root, source["source_id"])

    result = register_literature_source(root, source_type="local_folder", path=folder, context="methods", recursive=False)

    saved, = list_literature_sources(root)["sources"]
    assert result["status"] == "updated" and saved["source_id"] == source["source_id"]
    assert saved["context"] == "methods" and saved["recursive"] is False
    assert saved["retention_policy"] == "revoked" and saved["access_policy"] == "metadata_only"


@pytest.mark.parametrize("source_type", ["local_folder", "structured_file"])
def test_collect_skips_restricted_source_and_keeps_allowed_items(tmp_path, monkeypatch, source_type):
    root = create_project(root=tmp_path / "projects", idea="Authorized source collection", field="science").path
    restricted = tmp_path / "restricted"
    if source_type == "local_folder":
        restricted.mkdir()
    else:
        restricted = restricted.with_suffix(".json")
        restricted.write_text('[{"title":"Restricted test record"}]', encoding="utf-8")
    source_id = register_literature_source(root, source_type=source_type, path=restricted)["source"]["source_id"]
    _restrict_source(root, source_id)
    allowed = tmp_path / "allowed.json"
    allowed.write_text('[{"title":"Allowed test record"}]', encoding="utf-8")
    register_literature_source(root, source_type="structured_file", path=allowed)
    parse_structured = literature_sources._parse_structured_file

    def collect_folder(*args, **kwargs):
        pytest.fail("Restricted folder should not be enumerated")

    def read_structured(path, source):
        assert path == allowed
        return parse_structured(path, source)

    monkeypatch.setattr(literature_sources, "collect_local_folder_source", collect_folder)
    monkeypatch.setattr(literature_sources, "_parse_structured_file", read_structured)
    items, report = literature_sources.collect_registered_sources(root)

    assert [row["title"] for row in items] == ["Allowed test record"]
    restricted_report = next(row for row in report["source_reports"] if row["source_id"] == source_id)
    assert restricted_report["status"] == "skipped"
    assert restricted_report["reason_code"] == "source_permission_restricted"
    assert str(restricted) not in json.dumps(restricted_report)


def test_batch_parser_skips_restricted_folder_before_hashing(tmp_path, monkeypatch):
    root = create_project(root=tmp_path / "projects", idea="Authorized batch parsing", field="science").path
    folder = tmp_path / "materials"
    folder.mkdir()
    (folder / "synthetic.pdf").write_bytes(b"%PDF-1.7\n")
    source = register_literature_source(root, source_type="local_folder", path=folder)["source"]
    _restrict_source(root, source["source_id"])

    def no_document_read(path):
        pytest.fail("Restricted PDF should not be opened for hashing")

    monkeypatch.setattr(literature_sources, "_file_hash", no_document_read)
    result = literature_sources.parse_registered_literature_documents(root, use_mineru=False)

    assert result["document_count"] == 0
    info, = result["skipped_sources"]
    assert info["source_id"] == source["source_id"] and info["reason_code"] == "source_permission_restricted"
    report = json.loads((root / result["report"]).read_bytes())
    assert report["skipped_sources"] == [info]


@pytest.mark.parametrize("writer", ["usage", "admission", "confirmation_packet", "teaching_manifest", "coverage"])
def test_core_metadata_writers_join_the_shared_commit(tmp_path, writer):
    from draftpaper_cli.literature_admission import build_literature_admission_packet
    from draftpaper_cli.literature_confirmation import build_literature_confirmation_packet
    from draftpaper_cli.literature_teaching_corpus import write_literature_teaching_corpus
    from draftpaper_cli.reference_usage import build_reference_usage_plan
    from draftpaper_cli.literature_coverage import review_literature_coverage

    root = create_project(root=tmp_path, idea="Metadata writers", field="science").path
    write_reference_outputs(root, [{"title": "Shared source evidence", "doi": "10.1000/source", "reference_origin": "manual"}])
    before = read_shared_literature_snapshot(root)
    writers = {"usage": build_reference_usage_plan, "admission": build_literature_admission_packet, "confirmation_packet": build_literature_confirmation_packet, "teaching_manifest": write_literature_teaching_corpus, "coverage": review_literature_coverage}
    writers[writer](root)
    after = read_shared_literature_snapshot(root)
    assert after["status"] == "available"
    assert after["commit_id"] != before["commit_id"]
