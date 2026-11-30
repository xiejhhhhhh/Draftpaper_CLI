import json
import os
from pathlib import Path

from draftpaper_cli.orchestrator import status_project
from draftpaper_cli.passport import collect_artifacts, refresh_project_passport
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.stale_sync import detect_artifact_drift


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Status resource scope", field="science").path
    material = root / "references/document_parses/work/normalized_document.json"
    material.parent.mkdir(parents=True)
    material.write_text('{"text": "original evidence"}', encoding="utf-8")
    manifest = root / "references/stage_manifest.json"
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["output_files"].append(material.relative_to(root).as_posix())
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    refresh_project_passport(root)
    return root, material


def test_status_scope_prunes_material_directories_even_when_declared(tmp_path, monkeypatch):
    root, material = _project(tmp_path)
    original = os.scandir

    def guarded(path):
        resolved = Path(path).resolve()
        assert not resolved.is_relative_to(material.parents[1]), "Status crawled a body store"
        return original(path)

    monkeypatch.setattr(os, "scandir", guarded)
    artifacts = collect_artifacts(root, include_literature_material=False)
    assert material.relative_to(root).as_posix() not in {item["path"] for item in artifacts}
    assert "references/stage_manifest.json" in {item["path"] for item in artifacts}


def test_full_drift_audit_still_checks_literature_body_bytes(tmp_path):
    root, material = _project(tmp_path)
    material.write_text('{"text": "changed evidence"}', encoding="utf-8")
    status_drift = detect_artifact_drift(root, include_literature_material=False)
    assert status_drift["verification_scope"] == "status_without_literature_material"
    assert status_drift["verification_complete"] is False
    assert not status_drift["missing_artifacts"]
    assert not status_drift["requires_reconciliation"]
    full = detect_artifact_drift(root)
    assert full["verification_complete"] is True
    assert material.relative_to(root).as_posix() in {item["path"] for item in full["changed_artifacts"]}


def test_status_defers_full_governance_without_certifying_release(tmp_path, monkeypatch):
    import draftpaper_cli.governance_contract as governance

    root, _ = _project(tmp_path)
    before = (root / "project_passport.yaml").read_bytes()

    def forbidden(*args, **kwargs):
        raise AssertionError("Status invoked the full governance audit")

    monkeypatch.setattr(governance, "evaluate_governance", forbidden)
    result = status_project(root)
    assert result["verification_complete"] is False
    assert result["release_eligible"] is False
    assert result["governance"]["status"] == "not_evaluated"
    assert result["governance"]["next_verification"]["command"] == "audit-evidence-governance"
    assert result["governance"]["action_eligibility"]["allow_release"] is False
    assert (root / "project_passport.yaml").read_bytes() == before


def test_scoped_status_keeps_method_drift_and_does_not_write_missing_passport(tmp_path):
    root, _ = _project(tmp_path)
    code = root / "methods/analysis.py"
    code.write_text("threshold = 1\n", encoding="utf-8")
    refresh_project_passport(root)
    code.write_text("threshold = 2\n", encoding="utf-8")
    result = status_project(root)
    assert result["pipeline_state"] == "drift_detected"
    assert "methods/analysis.py" in {item["path"] for item in result["drift"]["changed_artifacts"]}
    assert result["verification_complete"] is False
    passport = root / "project_passport.yaml"
    passport.unlink()
    assert status_project(root)["status"] == "reported"
    assert not passport.exists()


def test_explicit_governance_audit_still_reports_changed_body(tmp_path):
    from draftpaper_cli.governance_contract import evaluate_governance

    root, material = _project(tmp_path)
    material.write_text('{"text": "altered evidence"}', encoding="utf-8")
    report = evaluate_governance(root, purpose="audit")
    assert report["drift"]["verification_complete"] is True
    assert material.relative_to(root).as_posix() in {
        item["path"] for item in report["drift"]["changed_artifacts"]
    }
    assert report["action_eligibility"]["allow_release"] is False


def test_cli_status_uses_the_same_scoped_read(tmp_path, monkeypatch, capsys):
    from draftpaper_cli.cli import main

    root, material = _project(tmp_path)
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert not path.resolve().is_relative_to(material.parents[1]), "CLI read a body store"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    assert main(["status", "--project", str(root), "--json-full"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["verification_complete"] is False
    assert result["release_eligible"] is False


def test_status_does_not_ignore_reference_registry_changes(tmp_path):
    root, _ = _project(tmp_path)
    registry = root / "references/literature_work_registry.json"
    registry.write_text('{"records": ["first"]}', encoding="utf-8")
    refresh_project_passport(root)
    registry.write_text('{"records": ["second"]}', encoding="utf-8")
    result = status_project(root)
    assert result["pipeline_state"] == "drift_detected"
    assert registry.relative_to(root).as_posix() in {
        item["path"] for item in result["drift"]["changed_artifacts"]
    }


def test_status_manifest_pointer_cannot_indirectly_read_body_store(tmp_path, monkeypatch):
    root, material = _project(tmp_path)
    metadata_file = root / "project.json"
    metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
    metadata["stages"]["references"]["manifest"] = material.relative_to(root).as_posix()
    metadata_file.write_text(json.dumps(metadata), encoding="utf-8")
    original = Path.open

    def guarded(path, *args, **kwargs):
        assert path.resolve() != material.resolve(), "Manifest pointer read a body store"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded)
    assert status_project(root)["verification_complete"] is False
