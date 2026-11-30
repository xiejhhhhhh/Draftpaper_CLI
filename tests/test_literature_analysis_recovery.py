import hashlib
import json
from pathlib import Path

import pytest

from draftpaper_cli.literature_analysis_dependencies import apply_literature_analysis, prepare_literature_analysis
from draftpaper_cli.literature_repository import project_registry_items, read_shared_literature_snapshot, replace_literature_records
from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import analyze_reference_item, write_reference_outputs


FIELD_TEXT = {
    "research_question": "Which forecast can a grower use?",
    "data_used": "Plots were sampled independently; image tiles were not independent plots.",
    "methods": "Comparison at matched planting dates.",
    "scientific_results": "The authors report results only for the inspected farms.",
    "limitations": "The study did not validate another season.",
    "relevance_to_study": "Methods background, not independent validation.",
}
REASON = "Earlier screening kept it for design context only."
AUTHOR = "Author-verified design note: two independent seasons."


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _item(key, **extra):
    return {"bibtex_key": key, "title": f"Plant forecasting study {key.upper()}",
            "doi": f"10.1000/recovery-{key}", "reference_origin": "manual",
            "abstract": "This study reports classification performance and describes a spectral model.",
            "citation_weight": 0.75, "relevance_score": 0.87, "journal_score": 0.45, **extra}


def _card(item, **extra):
    return {"key": item["bibtex_key"], "title": item["title"], "doi": item["doi"],
            "summary": {**FIELD_TEXT, "read_status": "Earlier abstract screening only.",
                        "pdf_excerpt": "UNREVIEWED RAW EXCERPT"},
            "proposed_admission": "exclude", "admission_reason": REASON, **extra}


@pytest.fixture
def library(tmp_path):
    root = create_project(root=tmp_path, idea="Legacy literature recovery", field="science").path
    a, b = _item("a"), _item("b", screening_summary={"methods": AUTHOR})
    for item in (a, b):
        item["deep_summary"] = analyze_reference_item(item)
    write_reference_outputs(root, [a, b])
    items = {item["doi"]: item for item in project_registry_items(root)}
    a, b = items[a["doi"]], items[b["doi"]]
    source = root / "references/review_sources/cards.json"
    request = root / "recovery-request.json"
    _write_json(source, [_card(a), _card(b)])
    _write_json(request, {"purpose": "legacy_review_recovery", "sources": [source.relative_to(root).as_posix()]})
    return root, a, b, source, request


def _prepare(root, request):
    return prepare_literature_analysis(root, work_id=None, request_file=str(request))


def _apply(root, prepared):
    return apply_literature_analysis(root, proposal_file=prepared["proposal_file"], binding_hash=prepared["binding_hash"])


def _review(root):
    return json.loads((root / "references/review/model.json").read_text(encoding="utf-8"))


def _bytes(root, names):
    return {name: (root / name).read_bytes() if (root / name).is_file() else None for name in names}


def test_recovery_prefers_verified_generated_baseline_only_and_keeps_science_unchanged(library, monkeypatch):
    import socket

    from draftpaper_cli.literature_review_model import build_literature_review_model

    root, a, b, source, request = library
    protected_names = ("project.json", "references/literature_work_registry.json", "references/literature_items.json",
                       "references/literature_snapshot.json", "references/library.bib", "references/literature_review_notes.md",
                       "references/literature_admission_receipt.json", "references/literature_confirmation_receipt.json",
                       "references/literature_teaching_corpus_manifest.json")
    before = _bytes(root, protected_names)
    old_view = _bytes(root, ("references/review/model.json", "references/review/index.html"))
    monkeypatch.setattr(socket.socket, "connect", lambda *args: pytest.fail("Recovery used the network"))
    prepared = _prepare(root, request)
    preview = {item["work_id"]: item for item in prepared["preview"]}
    assert preview[a["work_id"]]["placement"] == "primary"
    assert preview[b["work_id"]]["placement"] == "historical"
    assert "sha256:" + hashlib.sha256(source.read_bytes()).hexdigest() in json.dumps(prepared)
    assert preview[a["work_id"]]["changes"]["data_used"]["proposed"]["en"] == FIELD_TEXT["data_used"]
    assert _bytes(root, protected_names) == before and _bytes(root, old_view) == old_view
    applied = _apply(root, prepared)
    assert applied["scientific_confirmation"] == "unchanged"
    model = _review(root)
    rows = {row["work_id"]: row for row in model["items"]}
    first, second = rows[a["work_id"]], rows[b["work_id"]]
    assert all(first["content"][key]["en"] == value for key, value in FIELD_TEXT.items())
    assert first["states"]["analysis"] == "historical_reading"
    assert first["states"]["admission"] == "not_established" and first["admission_suggestion"] != "exclude"
    assert first["recovered_reading"]["reason"]["en"] == REASON
    assert second["content"]["methods"]["en"] == AUTHOR
    assert second["recovered_reading"]["fields"]["methods"]["en"] == FIELD_TEXT["methods"]
    assert "UNREVIEWED RAW EXCERPT" not in json.dumps(model)
    details = list((root / "references/literature_summaries").glob("*.html"))
    assert any(FIELD_TEXT["data_used"] in p.read_text(encoding="utf-8") for p in details)
    assert REASON in (root / "references/review/index.html").read_text(encoding="utf-8")
    assert build_literature_review_model(root)["items"] == model["items"]
    strict = json.dumps(read_shared_literature_snapshot(root))
    assert FIELD_TEXT["data_used"] not in strict and REASON not in strict
    assert _bytes(root, protected_names) == before
    after = _bytes(root, ("references/review/recovered_reading.json", "references/review/model.json", "references/review/index.html"))
    assert _apply(root, prepared)["idempotent"] is True
    assert _bytes(root, after) == after


@pytest.mark.parametrize("change", ["source", "analysis", "permission"])
def test_recovery_rejects_changed_source_or_target_after_review(library, change):
    root, a, b, source, request = library
    prepared = _prepare(root, request)
    if change == "source":
        _write_json(source, [_card(a, admission_reason="Later author correction"), _card(b)])
    else:
        rows = project_registry_items(root)
        row = next(item for item in rows if item["work_id"] == a["work_id"])
        if change == "analysis":
            row["screening_summary"] = {"methods": "New author analysis"}
        else:
            row["current_project_use"] = "retain_only"
        replace_literature_records(root, rows)
    protected = _bytes(root, ("references/review/recovered_reading.json", "references/review/model.json",
                              "references/literature_work_registry.json"))
    with pytest.raises(ValueError, match="[Cc]hang|[Ss]tale|[Rr]estrict"):
        _apply(root, prepared)
    assert _bytes(root, protected) == protected
    assert not (root / "references/review/recovered_reading.json").exists()


def test_recovery_reports_identity_conflicts_and_does_not_import_unmatched_works(library):
    root, a, b, source, request = library
    _write_json(source, [_card(a, doi="10.1000/unrelated"), _card(b), _card(_item("new"))])
    prepared = _prepare(root, request)
    assert [row["work_id"] for row in prepared["preview"]] == [b["work_id"]]
    assert {entry["reason"] for entry in prepared["unresolved"]} == {"identity_conflict", "not_found"}
    _apply(root, prepared)
    assert {row["work_id"] for row in _review(root)["items"]} == {a["work_id"], b["work_id"]}


def test_recovery_does_not_follow_unreviewed_paths(library):
    root, _, _, _, request = library
    _write_json(request, {"purpose": "legacy_review_recovery", "sources": ["../outside.json"]})
    with pytest.raises(ValueError, match="[Uu]nsafe|[Pp]ath"):
        _prepare(root, request)


def test_recovery_does_not_make_work_id_optional_for_ordinary_analysis(tmp_path):
    root = create_project(root=tmp_path, idea="Ordinary analysis requires an identity", field="science").path
    request = root / "ordinary.json"
    _write_json(request, {"analysis": {"methods": "Some method"}, "dependencies": {}})
    with pytest.raises(ValueError, match="work ID"):
        prepare_literature_analysis(root, work_id=None, request_file=str(request))


def test_recovery_without_work_id_is_available_in_public_parser():
    from draftpaper_cli.cli import build_parser

    args = build_parser().parse_args(["prepare-literature-analysis", "--project", ".", "--request-file", str(Path("request.json"))])
    assert args.work_id is None


@pytest.mark.parametrize("extension", ["html", "md"])
def test_explicit_legacy_table_and_structured_markdown_keep_source_location(library, extension):
    root, a, _, _, request = library
    source = root / f"references/review_sources/notes.{extension}"
    if extension == "md":
        source.write_text(f'# Old screening\n\n## {a["bibtex_key"]} | {a["title"]}\n- DOI：{a["doi"]}\n'
                          '- methods：Use the reported weather observations.\n- limitations：It covers one site.\n'
                          f'```markdown\n## {a["bibtex_key"]} | {a["title"]}\n- methods: Not an actual note.\n```\n', encoding="utf-8")
    else:
        source.write_text(f'''<table><tr><th>优先级</th><th>论文与初筛内容</th><th>限定引用角色</th><th>阅读证据状态</th>
          <th>建议准入</th><th>引用权重</th><th>相关性</th><th>期刊名称与权威性</th></tr>
          <tr><td>1</td><td><b>{a['bibtex_key']}</b><br>{a['title']}<br><a href="https://doi.org/{a['doi']}">DOI</a>
          <details><h3>方法</h3><p>Use the reported weather observations.</p><h3>限制与待核查</h3><p>It covers one site.</p></details></td>
          <td>Background</td><td>Historical</td><td>exclude</td><td>0.99</td><td>0.99</td><td>Journal</td></tr></table>''', encoding="utf-8")
    _write_json(request, {"purpose": "legacy_review_recovery", "sources": [source.relative_to(root).as_posix()]})
    prepared = _prepare(root, request)
    assert len(prepared["preview"]) == 1
    proposal = prepared["preview"][0]
    assert proposal["source"]["record"] == 1 and proposal["work_id"] == a["work_id"]
    if extension == "md":
        assert proposal["source"]["line"] == 3
    _apply(root, prepared)
    row = next(item for item in _review(root)["items"] if item["work_id"] == a["work_id"])
    assert row["content"]["methods"]["en"] == "Use the reported weather observations."
    assert row["admission_suggestion"] != "exclude"
    assert project_registry_items(root)[0].get("citation_weight") != 0.99


def test_rebuild_keeps_later_author_analysis_and_hides_recovery_after_revocation(library):
    root, a, _, _, request = library
    _apply(root, _prepare(root, request))
    rows = project_registry_items(root)
    target = next(item for item in rows if item["work_id"] == a["work_id"])
    target["screening_summary"] = {"methods": "A later author analysis becomes the current reading."}
    replace_literature_records(root, rows)
    row = next(item for item in _review(root)["items"] if item["work_id"] == a["work_id"])
    assert row["content"]["methods"]["en"] == "A later author analysis becomes the current reading."
    assert row["recovered_reading"]["placement"] == "historical"
    target["current_project_use"] = "retain_only"
    replace_literature_records(root, rows)
    row = next(item for item in _review(root)["items"] if item["work_id"] == a["work_id"])
    assert not row["recovered_reading"] and row["states"]["analysis"] == "blocked"
    assert (root / "references/review/recovered_reading.json").is_file()


def test_failed_second_view_publication_restores_recovery_and_existing_page(library, monkeypatch):
    from draftpaper_cli import references

    root, _, _, _, request = library
    prepared = _prepare(root, request)
    names = ("references/review/recovered_reading.json", "references/review/model.json",
             "references/review/index.html", "references/literature_output_manifest.json")
    before = _bytes(root, names)

    def fail(*args, **kwargs):
        raise RuntimeError("Second view unavailable")

    monkeypatch.setattr(references, "_render_literature_html_summaries", fail)
    with pytest.raises(RuntimeError, match="Second view unavailable"):
        _apply(root, prepared)
    assert _bytes(root, names) == before
