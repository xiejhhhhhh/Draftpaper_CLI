import json

import pytest

from draftpaper_cli.project_scaffold import create_project
from draftpaper_cli.references import refresh_reference_outputs, write_reference_outputs


def _snapshot(items):
    return {"schema_version": "dpl.shared_literature_snapshot.v1", "producer": "Draftpaper-loop", "project_id": "shared-project", "scope": "candidates", "status": "available", "registry_hash": "sha256:records", "snapshot_hash": "sha256:scientific", "items": items}


def test_review_model_does_not_persist_private_download_credentials():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    secret = "PRIVATE_DOWNLOAD_SECRET"
    model = build_review_model_from_snapshot(_snapshot([{
        "work_id": "private-link", "title": "Public metadata",
        "url": f"https://example.org/paper?X-Amz-Signature={secret}",
        "score_provenance": {"provider": "OpenAlex", "api_key": secret, "request": {"endpoint": f"https://example.org/?token={secret}"}},
    }]))
    assert model["items"][0]["url"] == ""
    assert model["items"][0]["score_provenance"]["provider"] == "OpenAlex"
    assert secret not in json.dumps(model)


def test_review_model_keeps_basic_reading_separate_from_confirmation_and_teaching():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([
        {"work_id": "doi:10.1000/one", "title": "Shared methods", "screening_summary": {"research_question": {"zh-CN": "研究什么", "en": "Research question"}, "methods": "A documented method", "limitations": "Small sample"}, "current_project_use": "method_reference", "source_records": [{"source_type": "online_search"}, {"source_type": "local_import"}], "citation_weight": 0, "journal_score": None}
    ]))
    row = model["items"][0]
    assert row["content"]["research_question"]["zh-CN"] == "研究什么"
    assert row["content"]["methods"]["en"] == "A documented method"
    assert row["scores"]["citation_weight"]["value"] == 0
    assert row["scores"]["journal_score"]["value"] is None
    assert row["source_types"] == ["local_import", "online_search"]
    assert row["states"]["analysis"] == "available"
    assert row["states"]["confirmation"] == "not_established"
    assert row["states"]["deep_reading"] == "not_established"
    assert model["summary"]["zh-CN"] and model["summary"]["en"]


def test_review_priority_is_stable_and_missing_scores_sort_last():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    items = [
        {"work_id": "c", "title": "C", "reading_priority": 2, "citation_weight": 1},
        {"work_id": "b", "title": "B", "reading_priority": 1, "citation_weight": None},
        {"work_id": "a", "title": "A", "reading_priority": 1, "citation_weight": 0},
        {"work_id": "d", "title": "D"},
    ]
    first = build_review_model_from_snapshot(_snapshot(items))
    second = build_review_model_from_snapshot(_snapshot(list(reversed(items))))
    assert [row["work_id"] for row in first["items"]] == ["a", "b", "c", "d"]
    assert {row["work_id"]: row["anchor"] for row in first["items"]} == {row["work_id"]: row["anchor"] for row in second["items"]}


def test_review_retains_display_identity_priority_and_observed_journal_metrics():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([
        {"work_id": "a", "bibtex_key": "ncl001", "title": "First study", "screening_reading_order": 2,
         "publication": "Example Journal", "journal_metrics": {"jcr_quartile": "Q1", "impact_factor": 4.3,
         "provider": "Example metrics", "year": None}, "journal_score": 0.2},
        {"work_id": "b", "bibtex_key": "ncl002", "title": "Second study", "screening_reading_order": 1},
    ]))
    first, second = model["items"]
    assert first["display_id"] == "ncl002"
    assert second["display_id"] == "ncl001" and second["priority"] == 2
    assert second["journal_metrics"]["impact_factor"] == 4.3
    assert second["journal_metrics"]["year"] is None
    assert second["scores"]["journal_score"]["value"] == 0.2


def test_missing_translation_is_not_filled_with_the_other_language():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([{
        "work_id": "language", "title": "Source language is not a translation",
        "screening_summary": {"methods": "Frozen features with a linear classifier",
                              "research_question": {"en": "An English question"},
                              "limitations": "样本较小，需跨地区验证"},
    }]))
    content = model["items"][0]["content"]
    assert content["methods"] == {"zh-CN": "", "en": "Frozen features with a linear classifier"}
    assert content["research_question"] == {"zh-CN": "", "en": "An English question"}
    assert content["limitations"] == {"zh-CN": "样本较小，需跨地区验证", "en": ""}


def test_chinese_only_abstract_is_available_without_fabricating_english():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    row = build_review_model_from_snapshot(_snapshot([{
        "work_id": "chinese", "title": "中文来源", "abstract": {"zh-CN": "本研究分析观测数据。"},
    }]))["items"][0]
    assert row["states"]["analysis"] == "abstract_only"
    assert row["abstract"]["en"] == ""


@pytest.mark.parametrize("restriction", ["retain_only", "quarantined", "identity_conflict"])
def test_restricted_records_never_inject_body_or_analysis_into_model(restriction):
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    item = {"work_id": "restricted", "title": "Metadata remains", "abstract": "SECRET ABSTRACT", "screening_summary": {"methods": "SECRET METHOD"}, "evidence_passages": [{"text": "SECRET BODY"}], "document_parses": [{"normalized_output": "secret.json"}], "screening_admission_suggestion": "SECRET FREE-TEXT SUGGESTION", "screening_admission_reason": "SECRET RATIONALE"}
    item["current_project_use" if restriction == "retain_only" else "candidate_state"] = restriction
    model = build_review_model_from_snapshot(_snapshot([item]))
    assert "SECRET" not in json.dumps(model)
    assert model["items"][0]["states"]["analysis"] == "blocked"
    assert model["items"][0]["evidence"] == []


def test_parsed_without_summary_reports_analysis_pending():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([{"work_id": "parsed", "title": "Already parsed", "parser_state": "parsed", "document_parses": [{"status": "parsed", "normalized_output": "references/document_parses/one.json"}]}]))
    assert model["items"][0]["states"]["analysis"] == "pending"
    assert model["items"][0]["evidence"][0]["path"] == "references/document_parses/one.json"
    assert model["items"][0]["pending_actions"]


def test_local_fallback_is_not_presented_as_a_known_remote_success():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    item = {"work_id": "fallback", "title": "Local text with remote uncertainty", "parser_state": "parsed",
            "document_parses": [{"status": "fallback", "parser": "pypdf", "remote_operation_status": "outcome_unknown",
                                 "remote_upload": None, "normalized_output": "references/document_parses/local.json"}]}
    row = build_review_model_from_snapshot(_snapshot([item]))["items"][0]
    assert row["evidence"][0]["remote_operation_status"] == "outcome_unknown"
    messages = row["pending_actions"]
    assert any("远端结果未知" in entry["zh-CN"] and "本地" in entry["zh-CN"] for entry in messages)
    assert any("remote outcome is unknown" in entry["en"] and "local" in entry["en"] for entry in messages)
    assert row["states"]["confirmation"] == "not_established"


@pytest.mark.parametrize("field_state,expected", [(None, "stale"), ("current", "available"), ("stale", "stale")])
def test_explicit_analysis_assessment_takes_precedence_over_legacy_stale_flag(field_state, expected):
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    item = {"work_id": "rebound", "title": "Rebound method", "basic_analysis_state": "stale",
            "screening_summary": {"methods": "A visible method", "limitations": "Author note"}}
    if field_state is not None:
        item["analysis_field_states"] = {"screening_summary": {"methods": {"status": field_state}}}
    model = build_review_model_from_snapshot(_snapshot([item]))
    assert model["items"][0]["states"]["analysis"] == expected
    assert model["items"][0]["content"]["limitations"]["en"] == "Author note"
    assert model["items"][0]["states"]["confirmation"] == "not_established"


def test_review_explains_passage_read_budget_without_requesting_redownload():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([{"work_id": "large-parse", "title": "Large parsed material", "parser_state": "read_budget_exceeded", "evidence_issues": ["parse_evidence_read_budget_exceeded"]}]))
    actions = model["items"][0]["pending_actions"]
    assert any("读取预算" in action["zh-CN"] and "read budget" in action["en"] for action in actions)


def test_review_explains_capability_gap_without_claiming_pdf_is_missing():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([{
        "work_id": "text-only", "title": "Parsed text", "parser_state": "capability_required",
        "parse_requirement_state": {"required": ["tables", "formulas"], "status": "unavailable", "reason": "requested_parse_capability_unavailable"},
    }]))
    actions = model["items"][0]["pending_actions"]
    assert any("表格" in action["zh-CN"] and "公式" in action["zh-CN"] and "tables" in action["en"] for action in actions)
    assert not any("No full text is registered" in action["en"] for action in actions)


def test_review_normalized_budget_explains_the_actual_file_and_fixed_limit():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([{
        "work_id": "large-normalized", "title": "Large structured material", "parser_state": "read_budget_exceeded",
        "evidence_issues": ["normalized_evidence_read_budget_exceeded"],
    }]))
    actions = model["items"][0]["pending_actions"]
    assert any("8 MiB" in action["en"] and "normalized" in action["en"] for action in actions)
    assert not any("The passage file exceeds" in action["en"] for action in actions)
    assert any("重新下载" in action["zh-CN"] and "redownload" in action["en"] for action in actions)


def test_review_explains_unusable_receipt_without_claiming_missing_pdf():
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    model = build_review_model_from_snapshot(_snapshot([{
        "work_id": "unfinished-parse", "title": "Retained material", "parser_state": "verification_required",
        "evidence_issues": ["parse_receipt_not_usable"],
    }]))
    actions = model["items"][0]["pending_actions"]
    assert any("解析回执" in action["zh-CN"] and "receipt" in action["en"] for action in actions)
    assert any("重新下载" in action["zh-CN"] and "redownload" in action["en"] for action in actions)
    assert not any("No full text is registered" in action["en"] for action in actions)


def test_shared_review_generation_is_offline_idempotent_and_manifest_bound(tmp_path):
    from draftpaper_cli.literature_review_model import build_literature_review_model

    root = create_project(root=tmp_path, idea="Independent review", field="science").path
    written = write_reference_outputs(root, [{"title": "A manual research paper", "doi": "10.1000/review", "reference_origin": "manual", "screening_summary": {"methods": "METHOD MARKER"}}])
    page = root / "references/review/index.html"
    model_path = page.with_name("model.json")
    assert page.is_file() and model_path.is_file()
    model = json.loads(model_path.read_text(encoding="utf-8"))
    shared_model = build_literature_review_model(root)
    assert shared_model["items"] == model["items"]
    assert written["review_index"] == str(page)
    before = page.read_bytes(), model_path.read_bytes()
    records_before = json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))
    refreshed = refresh_reference_outputs(root)
    after_model = json.loads(model_path.read_text(encoding="utf-8"))
    records_after = json.loads((root / "references/literature_items.json").read_text(encoding="utf-8"))
    differences = {key: (records_before[0].get(key), records_after[0].get(key)) for key in set(records_before[0]) | set(records_after[0]) if key != "snapshot_hash" and records_before[0].get(key) != records_after[0].get(key)}
    assert differences == {}
    assert after_model["items"] == model["items"]
    assert after_model["input_binding"] == model["input_binding"]
    assert (page.read_bytes(), model_path.read_bytes()) == before
    assert refreshed["review_index"] == str(page)
    manifest = json.loads((root / "references/literature_output_manifest.json").read_text(encoding="utf-8"))
    assert {"references/review/model.json", "references/review/index.html"} <= {row["path"] for row in manifest["artifacts"]}
    from draftpaper_cli.literature_integrity import _snapshot_markers

    assert _snapshot_markers(page) == {model["input_binding"]["snapshot_hash"]}
    assert _snapshot_markers(model_path) == {model["input_binding"]["snapshot_hash"]}


def test_unmanaged_review_page_is_not_overwritten(tmp_path):
    root = create_project(root=tmp_path, idea="Keep user page", field="science").path
    page = root / "references/review/index.html"
    page.parent.mkdir()
    page.write_text("Handmade user content", encoding="utf-8")
    with pytest.raises(ValueError, match="[Uu]nmanaged|[Cc]onflict|[Mm]igration"):
        write_reference_outputs(root, [{"title": "A manual paper", "reference_origin": "manual"}])
    assert page.read_text(encoding="utf-8") == "Handmade user content"


def test_failed_projection_does_not_leave_a_new_review_page(tmp_path, monkeypatch):
    root = create_project(root=tmp_path, idea="Rollback new review", field="science").path

    def fail(*args, **kwargs):
        raise RuntimeError("late projection failure")

    monkeypatch.setattr("draftpaper_cli.references._write_literature_output_manifest", fail)
    with pytest.raises(RuntimeError, match="late projection failure"):
        write_reference_outputs(root, [{"title": "A manual paper", "reference_origin": "manual"}])
    assert not (root / "references/review/index.html").exists()
    assert not (root / "references/review/model.json").exists()
