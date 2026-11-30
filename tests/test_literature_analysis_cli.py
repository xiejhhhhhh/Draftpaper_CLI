import json
from pathlib import Path

import pytest


def test_agent_skill_copies_document_reviewed_analysis_workflow():
    root = Path(__file__).resolve().parents[1]
    paths = ["codex_skills/draftpaper-workflow/SKILL.md", ".claude/skills/draftpaper-workflow/SKILL.md", "draftpaper_cli/resources/draftpaper_workflow/SKILL.md"]
    contents = [(root / path).read_text(encoding="utf-8") for path in paths]
    assert contents[0] == contents[1] == contents[2]
    assert len(contents[0].split()) < 900
    for name in ("prepare-literature-analysis", "apply-literature-analysis", "--binding-hash"):
        assert name in contents[0]


def test_analysis_commands_have_authoritative_handlers_and_reviewed_hash():
    from draftpaper_cli.cli import build_parser
    from draftpaper_cli.command_registry import COMMAND_SPECS

    parser = build_parser()
    prepared = parser.parse_args(["prepare-literature-analysis", "--project", "project", "--work-id", "work", "--request-file", "request.json"])
    assert prepared.summary_field == "screening_summary"
    applied = parser.parse_args(["apply-literature-analysis", "--project", "project", "--proposal-file", "proposal.json", "--binding-hash", "sha256:" + "a" * 64])
    assert applied.binding_hash == "sha256:" + "a" * 64
    for name in ("prepare-literature-analysis", "apply-literature-analysis"):
        assert COMMAND_SPECS[name].handler_module == "literature_analysis_dependencies"
    with pytest.raises(SystemExit):
        parser.parse_args(["apply-literature-analysis", "--project", "project", "--proposal-file", "proposal.json"])


@pytest.mark.parametrize("command,required", [
    ("prepare-literature-analysis", ["--work-id", "work", "--request-file", "request.json"]),
    ("apply-literature-analysis", ["--proposal-file", "proposal.json", "--binding-hash", "sha256:" + "a" * 64]),
])
def test_analysis_cli_has_explicit_bounded_attachment_read_budget(command, required):
    from draftpaper_cli.cli import build_parser
    from draftpaper_cli.command_registry import COMMAND_SPECS

    parsed = build_parser().parse_args([command, "--project", "project", *required, "--attachment-read-budget", "128"])
    assert parsed.attachment_read_budget == 128
    assert ("attachment_read_budget", "attachment_read_budget") in COMMAND_SPECS[command].argument_bindings


def test_file_workflow_preserves_reviewed_payload_and_refuses_wrong_hash(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import apply_literature_analysis, prepare_literature_analysis
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Explicit field analysis commands", field="science").path
    write_reference_outputs(root, [{"title": "A canonical paper", "doi": "10.1000/cli-analysis", "reference_origin": "manual"}])
    work = project_registry_items(root)[0]["work_id"]
    request = root / "analysis-request.json"
    request.write_text(json.dumps({"analysis": {"methods": "Reviewed method explanation"}, "dependencies": {"methods": [{"kind": "field", "work_id": work, "field": "title"}]}}), encoding="utf-8")
    before = project_registry_items(root)
    prepared = prepare_literature_analysis(root, work_id=work, request_file=str(request))
    assert project_registry_items(root) == before
    proposal = root / prepared["proposal_file"]
    assert json.loads(proposal.read_text(encoding="utf-8"))["analysis"]["methods"] == "Reviewed method explanation"
    with pytest.raises(ValueError, match="[Hh]ash"):
        apply_literature_analysis(root, proposal_file=str(proposal), binding_hash="sha256:" + "0" * 64)
    result = apply_literature_analysis(root, proposal_file=str(proposal), binding_hash=prepared["binding_hash"])
    assert result["status"] == "bound" and result["scientific_confirmation"] == "unchanged"
    assert project_registry_items(root)[0]["screening_summary"]["methods"] == "Reviewed method explanation"


@pytest.mark.parametrize("damage", ["outside_path", "payload", "input", "target", "oversized"])
def test_proposal_apply_rejects_unsafe_or_changed_reviewed_inputs(tmp_path, damage):
    from draftpaper_cli.literature_analysis_dependencies import MAX_PROPOSAL_BYTES, apply_literature_analysis, prepare_literature_analysis
    from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Reviewed analysis proposal integrity", field="science").path
    write_reference_outputs(root, [{"title": "Canonical title", "doi": "10.1000/guarded-analysis", "reference_origin": "manual"}])
    work = project_registry_items(root)[0]["work_id"]
    request = root / "request.json"
    request.write_text(json.dumps({"analysis": {"methods": "Proposed explanation"}, "dependencies": {"methods": [{"kind": "field", "work_id": work, "field": "title"}]}}), encoding="utf-8")
    prepared = prepare_literature_analysis(root, work_id=work, request_file=str(request))
    proposal = root / prepared["proposal_file"]
    if damage == "outside_path":
        outside = tmp_path / "outside.json"
        outside.write_bytes(proposal.read_bytes())
        proposal = outside
    elif damage == "payload":
        envelope = json.loads(proposal.read_text(encoding="utf-8"))
        envelope["analysis"]["methods"] = "Changed explanation"
        proposal.write_text(json.dumps(envelope), encoding="utf-8")
    elif damage == "oversized":
        proposal.write_bytes(b" " * (MAX_PROPOSAL_BYTES + 1))
    else:
        rows = project_registry_items(root)
        if damage == "input":
            rows[0]["title"] = "Revised title"
        else:
            rows[0]["screening_summary"] = {"methods": "Author's later explanation"}
        replace_literature_records(root, rows)
    before = project_registry_items(root)
    with pytest.raises(ValueError):
        apply_literature_analysis(root, proposal_file=str(proposal), binding_hash=prepared["binding_hash"])
    assert project_registry_items(root) == before


def test_prepare_refuses_proposal_directory_redirected_outside_project(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import prepare_literature_analysis
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Proposal path boundary", field="science").path
    write_reference_outputs(root, [{"title": "Canonical title", "doi": "10.1000/path-analysis", "reference_origin": "manual"}])
    work = project_registry_items(root)[0]["work_id"]
    outside = tmp_path / "not-project-owned"
    outside.mkdir()
    try:
        (root / "references/analysis_proposals").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks require unavailable OS privileges")
    request = root / "request.json"
    request.write_text(json.dumps({"analysis": {"methods": "Proposed explanation"}, "dependencies": {"methods": [{"kind": "field", "work_id": work, "field": "title"}]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="[Uu]nsafe|[Pp]ath"):
        prepare_literature_analysis(root, work_id=work, request_file=str(request))
    assert not list(outside.iterdir())


def test_prepare_checks_resolved_proposal_boundary_before_writing(tmp_path, monkeypatch):
    from draftpaper_cli.literature_analysis_dependencies import prepare_literature_analysis
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Resolved proposal directory boundary", field="science").path
    write_reference_outputs(root, [{"title": "Canonical title", "doi": "10.1000/resolved-path", "reference_origin": "manual"}])
    work = project_registry_items(root)[0]["work_id"]
    request = root / "request.json"
    request.write_text(json.dumps({"analysis": {"methods": "Explanation"}, "dependencies": {"methods": [{"kind": "field", "work_id": work, "field": "title"}]}}), encoding="utf-8")
    boundary = root / "references/analysis_proposals"
    real_resolve = Path.resolve

    def redirected(path, *args, **kwargs):
        if path.is_relative_to(boundary):
            return tmp_path / "outside-boundary" / path.relative_to(boundary)
        return real_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirected)
    with pytest.raises(ValueError, match="[Uu]nsafe|[Pp]ath"):
        prepare_literature_analysis(root, work_id=work, request_file=str(request))
    assert not boundary.exists()
