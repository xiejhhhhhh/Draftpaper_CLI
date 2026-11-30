import pytest

from draftpaper_cli.document_parse_quality import assess_extraction_quality


@pytest.mark.parametrize("heading", ["Method", "Methods", "Result", "Results", "Discussion"])
def test_standard_scientific_section_names_satisfy_evidence_quality(heading):
    text = f"{heading}\nThis readable synthetic research passage describes data and scientific evidence."
    report = assess_extraction_quality([{"page": 1, "text": text}], purpose="evidence")
    assert report["status"] == "passed", report


def test_plural_section_support_does_not_accept_missing_sections_or_empty_text():
    report = assess_extraction_quality([{"page": 1, "text": "A readable introduction without the requested scientific section."}], purpose="evidence")
    assert "requested_section_or_block_missing" in report["reason_codes"]
    empty = assess_extraction_quality([{"page": 1, "text": ""}], purpose="evidence")
    assert empty["status"] == "upgrade_recommended"
    assert "scan_likelihood_high" in empty["reason_codes"]


def test_parser_requests_bind_the_extraction_quality_policy(tmp_path):
    from draftpaper_cli.mineru_adapter import _parse_request_options
    from draftpaper_cli.project_scaffold import create_project

    root = create_project(root=tmp_path, idea="Quality policy cache identity", field="science").path
    options = _parse_request_options(root, use_mineru=False, parser="pypdf", mineru_route="auto", purpose="evidence", remote_consent="deny", document_class="unknown", custom_endpoint=None)
    assert options.get("extraction_quality_policy") == "dpl.extraction_quality.standard_sections.v2"
