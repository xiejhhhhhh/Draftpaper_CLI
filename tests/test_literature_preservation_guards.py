from __future__ import annotations

import json

import pytest

from draftpaper_cli.literature_merge import apply_literature_merge, build_literature_merge_preview
from draftpaper_cli.literature_repository import load_literature_registry
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import normalize_reference_items, write_reference_outputs


def _item(**updates):
    return {
        "title": "A stable multimodal benchmark",
        "authors": ["A. Author"],
        "year": "2024",
        "doi": "10.1000/stable-work",
        "abstract": "A benchmark with methods, data, and validation details.",
        "source": "manual",
        "retained": True,
        **updates,
    }


def test_preserved_score_keeps_its_provenance_and_context():
    old = _item(
        citation_weight=0.73,
        score_status={"citation_weight": "computed"},
        score_provenance={"policy_id": "old-policy", "context_hash": "old-context"},
        score_context_hash="old-context",
    )
    incoming = _item(
        citation_weight=0.12,
        score_status={"citation_weight": "computed"},
        score_provenance={"policy_id": "new-policy", "context_hash": "new-context"},
        score_context_hash="new-context",
    )
    merged = normalize_reference_items([old, incoming])[0]
    assert merged["citation_weight"] == 0.73
    assert merged["score_provenance"]["policy_id"] == "old-policy"
    assert merged["score_provenance"]["context_hash"] == merged["score_context_hash"]


def test_pdf_refresh_preserves_existing_human_summary(tmp_path):
    project = create_project(root=tmp_path, idea="A benchmark study", field="science").path
    summary = {"author": "user", "question": "A carefully reviewed research question", "read_status": "human_reviewed"}
    write_reference_outputs(
        project,
        [_item(deep_summary=summary, document_parses=[{"input_sha256": "pdf-one"}])],
        query="A benchmark study",
    )
    stored = json.loads((project / "references/literature_items.json").read_text(encoding="utf-8"))
    assert stored[0]["deep_summary"] == summary
    write_reference_outputs(project, [_item(source="local_folder")], query="A benchmark study")
    stored = json.loads((project / "references/literature_items.json").read_text(encoding="utf-8"))
    assert stored[0]["deep_summary"] == summary


@pytest.mark.parametrize("content", ["{truncated", '{"records": null}'])
def test_invalid_registry_does_not_fall_back_to_a_different_library(tmp_path, content):
    project = create_project(root=tmp_path, idea="Library safety", field="science").path
    path = project / "references/literature_work_registry.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="registry"):
        load_literature_registry(project)
    assert path.read_text(encoding="utf-8") == content


@pytest.mark.parametrize("content", ["[truncated", '{"items": null}'])
def test_invalid_compatibility_library_cannot_be_silently_overwritten(tmp_path, content):
    project = create_project(root=tmp_path, idea="Library safety", field="science").path
    path = project / "references/literature_items.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError, match="literature_items"):
        write_reference_outputs(project, [_item()], query="Library safety")
    assert path.read_text(encoding="utf-8") == content


def test_merge_rejects_a_preview_after_the_library_changes(tmp_path):
    project = create_project(root=tmp_path, idea="Library safety", field="science").path
    write_reference_outputs(project, [_item()], query="Library safety")
    preview = build_literature_merge_preview(project, incoming=[_item(doi="10.1000/second", title="Second paper")])
    path = project / "references/literature_items.json"
    items = json.loads(path.read_text(encoding="utf-8"))
    items[0]["screening_summary"] = {"summary": "Author's newer assessment"}
    path.write_text(json.dumps(items), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="baseline|changed"):
        apply_literature_merge(project, packet_hash=preview["packet_hash"])
    assert path.read_bytes() == before


def test_invalid_canonical_registry_blocks_an_ordinary_augment_write(tmp_path):
    project = create_project(root=tmp_path, idea="Library safety", field="science").path
    write_reference_outputs(project, [_item()], query="Library safety")
    path = project / "references/literature_work_registry.json"
    path.write_text("{incomplete", encoding="utf-8")
    items_path = project / "references/literature_items.json"
    before = items_path.read_bytes()
    with pytest.raises(ValueError, match="registry"):
        write_reference_outputs(project, [_item(doi="10.1000/new", title="New source")], query="Library safety")
    assert path.read_text(encoding="utf-8") == "{incomplete"
    assert items_path.read_bytes() == before
