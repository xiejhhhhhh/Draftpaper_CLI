import hashlib
import json
from copy import deepcopy

import pytest

from draftpaper_cli.document_parse_binding import parse_storage_key
from draftpaper_cli.literature_analysis_dependencies import prepare_analysis_binding
from draftpaper_cli.literature_read_policy import readable_literature_items
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.project_state import load_project


def _sha(content):
    return "sha256:" + hashlib.sha256(content).hexdigest()


@pytest.fixture
def library(tmp_path, monkeypatch):
    from draftpaper_cli import literature_sources

    root = create_project(root=tmp_path, idea="Budgeted reading", field="science").path
    folder = tmp_path / "pdfs"
    folder.mkdir()
    parses = root / "references/document_parses"
    parses.mkdir(exist_ok=True)
    sources = []
    records = []
    for suffix in ("a", "b"):
        content = b"%PDF-small-fixture-" + suffix.encode("ascii")
        pdf = folder / f"{suffix}.pdf"
        pdf.write_bytes(content)
        identity = f"doi:10.1000/budget-{suffix}"
        source = {"source_id": suffix, "source_type": "local_folder", "path": str(folder)}
        sources.append(source)
        records.append({"work_id": identity, "title": f"Study {suffix}",
                        "local_document_id": _sha(content), "source_records": [{
                            "source_id": suffix, "file_id": _sha(content), "logical_locator": pdf.name,
                        }]})
    a, b = records
    normalized = parses / "normalized.json"
    normalized.write_bytes(json.dumps({"work_id": b["work_id"]}).encode("ascii"))
    passages = parses / "passages.jsonl"
    passages.write_bytes(b'{"page":1,"text":"Original passage not to be published without verification"}\n')
    receipt = {"work_id": b["work_id"], "input_sha256": b["local_document_id"],
               "parser": "fixture", "parser_version": "1", "status": "parsed",
               "normalized_output": normalized.relative_to(root).as_posix(),
               "passages_output": passages.relative_to(root).as_posix(),
               "normalized_file_sha256": _sha(normalized.read_bytes()),
               "passages_file_sha256": _sha(passages.read_bytes())}
    b.update(document_parses=[receipt], screening_summary={"data_used": "A separate validation cohort."})
    monkeypatch.setattr(literature_sources, "_read_registry", lambda _: {"sources": sources})
    snapshot = {"schema_version": "dpl.shared_literature_snapshot.v1", "status": "available",
                "scope": "candidates", "project_id": load_project(root).metadata["project_id"],
                "items": readable_literature_items(root, records)}
    analysis = {"methods": "The cross-work method note cites Study b."}
    binding = prepare_analysis_binding(snapshot, work_id=a["work_id"], summary_field="screening_summary",
                                       analysis=analysis, dependencies={"methods": [
                                           {"kind": "passage", "work_id": b["work_id"],
                                            "parse_key": parse_storage_key(receipt), "passage_index": 0},
                                           {"kind": "field", "work_id": a["work_id"], "field": "title"},
                                       ]})
    a.update(screening_summary=analysis, analysis_bindings={"screening_summary": [binding]})
    return root, records, (folder / "a.pdf").stat().st_size


def test_batched_review_preserves_notes_and_cross_work_analysis_without_releasing_evidence(library):
    from draftpaper_cli.literature_read_policy import literature_read_projections

    root, records, budget = library
    before = deepcopy(records)
    strict, reading = literature_read_projections(root, records, attachment_read_budget=budget, include_review=True)
    _, reordered = literature_read_projections(root, records[::-1], attachment_read_budget=budget, include_review=True)
    assert [row["screening_summary"] for row in reading] == [row["screening_summary"] for row in reordered[::-1]]
    assert reading[1]["attachment_state"] == "read_budget_exceeded"
    assert reading[0]["analysis_field_states"]["screening_summary"]["methods"]["status"] == "verification_deferred"
    assert not reading[1].get("evidence_passages") and not reading[1].get("document_parses")
    assert not reading[1].get("verified_pdf_links")
    assert not strict[0].get("screening_summary") and not strict[1].get("screening_summary")
    assert not strict[1].get("document_parses")
    assert records == before


@pytest.mark.parametrize("failure", ["revoked", "changed_input", "changed_bytes", "known_invalid_parse", "unsafe_locator"])
def test_deferred_read_does_not_resurrect_known_invalid_or_restricted_content(library, failure):
    from draftpaper_cli.literature_read_policy import literature_read_projections

    root, records, budget = library
    a, b = records
    if failure == "revoked":
        b["source_records"][0]["access_policy"] = "revoked"
    elif failure == "changed_input":
        a["title"] = "Changed context for this analysis"
    elif failure == "changed_bytes":
        (root.parent / "pdfs/b.pdf").write_bytes(b"%PDF-small-fixture-x")
        budget *= 2
    elif failure == "known_invalid_parse":
        b["document_parses"][0]["status"] = "failed"
    else:
        b["source_records"][0]["logical_locator"] = "../outside.pdf"
    _, reading = literature_read_projections(root, records, attachment_read_budget=budget, include_review=True)
    assert not reading[0].get("screening_summary")
    if failure != "changed_input":
        assert not reading[1].get("screening_summary")
    assert not reading[1].get("document_parses")
    assert not reading[1].get("verified_pdf_links")


def test_deferral_does_not_promote_a_metadata_template_to_readable_analysis(library):
    from draftpaper_cli.literature_read_policy import REVIEW_INPUT_CONTRACT, literature_read_projections
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    root, records, budget = library
    b = records[1]
    b.pop("screening_summary")
    b["deep_summary"] = {"read_status": "metadata_abstract_only", "methods": "Unreviewed metadata template"}
    _, reading = literature_read_projections(root, records, attachment_read_budget=budget, include_review=True)
    model = build_review_model_from_snapshot({"schema_version": REVIEW_INPUT_CONTRACT, "status": "available", "items": reading})
    row = next(item for item in model["items"] if item["work_id"] == b["work_id"])
    assert row["content"] == {}
    assert row["states"]["analysis"] == "pending" and row["states"]["parse"] == "read_budget_exceeded"


def test_read_budget_ignores_legacy_version_history_when_current_receipt_exists(library):
    from draftpaper_cli.literature_read_policy import literature_read_projections

    root, records, budget = library
    _, current = records
    current.update(arxiv_id="2403.01234", arxiv_version="v2")
    legacy = current["document_parses"][0]
    current["document_parses"].append({
        **legacy, "parser_version": "2",
        "arxiv_attachment_identity": {"arxiv_id": "2403.01234", "arxiv_version": "v2"},
    })
    strict, reading = literature_read_projections(root, records, attachment_read_budget=budget, include_review=True)
    assert reading[1]["screening_summary"] == {"data_used": "A separate validation cohort."}
    assert reading[1]["review_verification_deferred"]
    assert not reading[0].get("screening_summary")
    assert not reading[1].get("document_parses")
    assert not reading[1].get("verified_pdf_links")
    assert not strict[1].get("screening_summary")
