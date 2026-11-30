import pytest


def test_zotero_attachment_command_requires_exact_identity_and_file():
    from draftpaper_cli.cli import build_parser
    from draftpaper_cli.command_registry import COMMAND_SPECS

    parser = build_parser()
    parsed = parser.parse_args(["register-zotero-attachment", "--project", "project", "--work-id", "doi:10.1000/paper",
                               "--zotero-key", "ABCD1234", "--path", "paper.pdf", "--source-id", "registered-source",
                               "--attachment-read-budget", "128"])
    assert parsed.source_id == "registered-source" and parsed.attachment_read_budget == 128
    spec = COMMAND_SPECS["register-zotero-attachment"]
    assert spec.handler_module == "literature_zotero_attachments"
    assert spec.handler_name == "register_zotero_attachment"
    assert spec.mutates_project
    assert ("source_id", "source_id") in spec.argument_bindings
    with pytest.raises(SystemExit):
        parser.parse_args(["register-zotero-attachment", "--project", "project", "--path", "paper.pdf"])
