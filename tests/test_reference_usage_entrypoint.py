import json

from draftpaper_cli.cli import build_parser
from draftpaper_cli.reference_usage import build_reference_usage_plan


def test_reference_usage_plan_has_a_literature_stage_cli_entrypoint():
    args = build_parser().parse_args(["build-reference-usage-plan", "--project", "example"])
    assert args.project == "example"


def test_explicit_candidate_usage_overrides_broad_search_context(tmp_path):
    references = tmp_path / "references"
    references.mkdir()
    (references / "literature_items.json").write_text(json.dumps([{
        "bibtex_key": "Model2026", "title": "A model paper",
        "project_citation_usage": {
            "target_section": "methods", "citation_role": "method_or_tool_background",
            "claim_scope": "Architecture precedent, not disease-specific performance evidence",
        },
    }]), encoding="utf-8")
    plan = build_reference_usage_plan(tmp_path)
    entry = plan["entries"][0]
    assert entry["target_section"] == "methods"
    assert entry["citation_role"] == "method_or_tool_background"
    assert entry["claim_scope"].startswith("Architecture precedent")
    assert entry["role_assignment_source"] == "explicit_project_candidate_usage"
