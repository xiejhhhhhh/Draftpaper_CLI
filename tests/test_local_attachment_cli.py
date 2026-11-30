import pytest


def test_local_attachment_command_requires_work_file_and_reviewed_content_hash():
    from draftpaper_cli.cli import build_parser
    from draftpaper_cli.command_registry import COMMAND_SPECS

    parser = build_parser()
    parsed = parser.parse_args([
        "register-local-attachment", "--project", "project", "--work-id", "doi:10.1000/paper",
        "--path", "selected.pdf", "--expected-content-sha256", "a" * 64,
        "--source-id", "existing", "--attachment-read-budget", "128",
    ])
    assert parsed.expected_content_sha256 == "a" * 64
    assert parsed.source_id == "existing" and parsed.attachment_read_budget == 128
    spec = COMMAND_SPECS["register-local-attachment"]
    assert spec.handler_module == "literature_local_attachments"
    assert spec.handler_name == "register_local_attachment"
    assert spec.mutates_project
    assert ("expected_content_sha256", "expected_content_sha256") in spec.argument_bindings
    assert ("previous_content_sha256", "previous_content_sha256") in spec.argument_bindings
    with pytest.raises(SystemExit):
        parser.parse_args(["register-local-attachment", "--project", "project", "--work-id", "id", "--path", "paper.pdf"])


def test_local_mapping_official_command_publishes_only_the_reviewed_file(tmp_path, capsys):
    import json

    from draftpaper_cli.cli import main
    from draftpaper_cli.literature_repository import project_registry_items
    from draftpaper_cli.passport import refresh_project_passport
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs

    root = create_project(root=tmp_path, idea="Official selected attachment mapping", field="science").path
    write_reference_outputs(root, [{"title": "Official selected attachment mapping", "doi": "10.1000/official-local", "reference_origin": "manual"}])
    pdf = tmp_path / "selected.pdf"
    pdf.write_bytes(b"%PDF-official-local-mapping\n")
    row = project_registry_items(root)[0]
    refresh_project_passport(root)
    import hashlib

    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert main([
        "register-local-attachment", "--project", str(root), "--work-id", row["work_id"],
        "--path", str(pdf), "--expected-content-sha256", digest, "--json-full",
    ]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "registered" and result["content_sha256"] == digest
    assert project_registry_items(root)[0]["local_file_id"] == digest

    replacement = tmp_path / "v2.pdf"
    replacement.write_bytes(b"%PDF-reviewed-replacement\n")
    new_digest = hashlib.sha256(replacement.read_bytes()).hexdigest()
    assert main([
        "register-local-attachment", "--project", str(root), "--work-id", row["work_id"],
        "--path", str(replacement), "--expected-content-sha256", new_digest,
        "--previous-content-sha256", digest, "--json-full",
    ]) == 0
    changed = json.loads(capsys.readouterr().out)
    assert changed["status"] == "version_registered" and changed["content_sha256"] == new_digest
    assert project_registry_items(root)[0]["local_file_id"] == new_digest
