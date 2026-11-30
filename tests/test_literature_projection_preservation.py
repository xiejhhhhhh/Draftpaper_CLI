import json

import pytest

from draftpaper_cli import literature_migration, literature_transactions
from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import refresh_reference_outputs, write_reference_outputs


def _project(tmp_path):
    root = create_project(root=tmp_path, idea="Projection preservation", field="science").path
    write_reference_outputs(root, [
        {"title": "First canonical study", "doi": "10.1000/first", "bibtex_key": "First2024", "reference_origin": "manual", "abstract": "Public abstract"},
        {"title": "Second canonical study", "doi": "10.1000/second", "bibtex_key": "Second2024", "reference_origin": "manual", "abstract": "Second public abstract"},
    ])
    return root


def test_migration_preserves_canonical_works_missing_from_legacy_html(tmp_path):
    root = _project(tmp_path)
    rows = project_registry_items(root)
    rows[1].update({"citation_weight": 42, "screening_summary": {"methods": "User-authored method summary"}, "current_project_use": "method_reference"})
    replace_literature_records(root, rows)
    baseline = {item["work_id"]: item for item in project_registry_items(root)}
    index = root / "references/literature_summaries/index.html"
    index.write_text('<table><thead><tr><th>Title</th><th>Citation key</th></tr></thead><tbody><tr><td>First canonical study</td><td>First2024</td></tr></tbody></table>', encoding="utf-8")
    preview = literature_migration.build_literature_migration_preview(root)
    assert preview["proposed_item_count"] == 2
    literature_migration.apply_literature_migration(root, packet_hash=preview["packet_hash"])
    current = {item["work_id"]: item for item in project_registry_items(root)}
    assert set(current) == set(baseline)
    for field in ("citation_weight", "screening_summary", "current_project_use", "source_records"):
        assert current["doi:10.1000/second"].get(field) == baseline["doi:10.1000/second"].get(field)


def test_failed_refresh_removes_only_new_managed_detail_pages(tmp_path, monkeypatch):
    root = _project(tmp_path)
    directory = root / "references/literature_summaries"
    before = {path.name: path.read_bytes() for path in directory.glob("*.html")}
    note = directory / "user-note.md"
    note.write_text("Keep user material", encoding="utf-8")
    baseline = (root / "references/literature_work_registry.json").read_bytes()
    rows = project_registry_items(root)
    rows.append({"title": "New third study", "doi": "10.1000/third", "bibtex_key": "Third2024", "reference_origin": "manual", "abstract": "Third abstract"})

    def fail(*args, **kwargs):
        raise RuntimeError("injected final commit failure")

    monkeypatch.setattr(literature_transactions, "_publish", fail)
    with pytest.raises(RuntimeError, match="final commit failure"):
        replace_literature_records(root, rows)
    assert {path.name: path.read_bytes() for path in directory.glob("*.html")} == before
    assert note.read_text(encoding="utf-8") == "Keep user material"
    assert (root / "references/literature_work_registry.json").read_bytes() == baseline


def test_source_revocation_filters_every_reader_projection_without_deleting_records(tmp_path):
    root = _project(tmp_path)
    rows = project_registry_items(root)
    rows[0].update({"abstract": "PRIVATEBODY ABSTRACT", "pdf_text_excerpt": "PRIVATEBODY EXCERPT", "screening_summary": {"methods": "PRIVATEBODY METHOD"}, "source_records": [{"source_type": "local_import", "source_id": "withdrawn"}]})
    replace_literature_records(root, rows)
    with literature_transactions.literature_transaction(root):
        (root / "references/literature_source_registry.json").write_text(json.dumps({"schema_version": "dpl.literature_source_registry.v1", "sources": [{"source_id": "withdrawn", "retention_policy": "revoked"}]}), encoding="utf-8")
    refresh_reference_outputs(root)
    files = [root / "references/review/model.json", root / "references/review/index.html", root / "references/literature_review_notes.md", root / "references/literature_review_notes.html", *(root / "references/literature_summaries").glob("*.html")]
    for path in files:
        assert "PRIVATEBODY" not in path.read_text(encoding="utf-8"), path.name
    retained = next(item for item in project_registry_items(root) if item["work_id"] == "doi:10.1000/first")
    assert retained["abstract"] == "PRIVATEBODY ABSTRACT"
    assert retained["screening_summary"]["methods"] == "PRIVATEBODY METHOD"


def test_malformed_permission_fails_with_actionable_error(tmp_path):
    from draftpaper_cli.literature_read_policy import apply_shared_read_policy

    with pytest.raises(ValueError, match="[Pp]olicy|[Pp]ermission"):
        apply_shared_read_policy(tmp_path, {"work_id": "test", "access_policy": {"unexpected": "shape"}}, {})
