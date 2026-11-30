from copy import deepcopy

import pytest


def _snapshot():
    return {
        "schema_version": "dpl.shared_literature_snapshot.v1", "status": "available", "producer": "Draftpaper-loop",
        "project_id": "one-project", "scope": "candidates", "registry_hash": "sha256:" + "a" * 64,
        "items": [{"work_id": "paper-a", "title": "Title A", "abstract": "Abstract A", "journal_score": 1,
                   "document_parses": [{"input_sha256": "sha256:" + "b" * 64, "parser": "pypdf", "parser_version": "1", "work_id": "paper-a",
                                        "normalized_file_sha256": "sha256:" + "c" * 64, "passages_file_sha256": "sha256:" + "d" * 64,
                                        "verified_passage_hashes": ["sha256:" + "e" * 64]}]}],
    }


def _packet(snapshot=None):
    from draftpaper_cli.literature_analysis_dependencies import prepare_analysis_binding

    return prepare_analysis_binding(snapshot or _snapshot(), work_id="paper-a", summary_field="screening_summary",
                                    analysis={"methods": "Explains the title", "research_question": "Explains the abstract"},
                                    dependencies={"methods": [{"kind": "field", "work_id": "paper-a", "field": "title"}],
                                                  "research_question": [{"kind": "field", "work_id": "paper-a", "field": "abstract"}]})


def test_field_bindings_ignore_unrelated_work_and_score_changes():
    from draftpaper_cli.literature_analysis_dependencies import assess_analysis_binding

    snapshot = _snapshot()
    packet = _packet(snapshot)
    snapshot["registry_hash"] = "sha256:" + "f" * 64
    snapshot["items"][0]["journal_score"] = 99
    snapshot["items"].append({"work_id": "paper-b", "title": "Unrelated paper"})
    result = assess_analysis_binding(snapshot, packet, analysis={"methods": "Explains the title", "research_question": "Explains the abstract"})
    assert result["status"] == "current"
    assert all(row["status"] == "current" for row in result["fields"].values())


def test_only_field_using_changed_input_becomes_stale():
    from draftpaper_cli.literature_analysis_dependencies import assess_analysis_binding

    packet = _packet()
    snapshot = _snapshot()
    snapshot["items"][0]["abstract"] = "Changed abstract"
    result = assess_analysis_binding(snapshot, packet, analysis={"methods": "Explains the title", "research_question": "Explains the abstract"})
    assert result["status"] == "stale"
    assert result["fields"]["methods"]["status"] == "current"
    assert result["fields"]["research_question"]["reason"] == "input_field_changed"


def test_basic_analysis_handoff_defaults_to_core_screening_and_preserves_legacy_text():
    from draftpaper_cli.literature_analysis_dependencies import describe_basic_analysis_handoff

    snapshot = _snapshot()
    empty = describe_basic_analysis_handoff(snapshot, work_id="paper-a", fields=["methods"])
    missing, = empty["pending_fields"]
    assert missing["summary_field"] == "screening_summary"
    assert (missing["field_state"], missing["next_action"]) == ("pending", "prepare_in_core")
    snapshot["items"][0]["screening_summary"] = {"methods": "Author's existing note"}
    before = deepcopy(snapshot)
    legacy = describe_basic_analysis_handoff(snapshot, work_id="paper-a", fields=["methods"])
    preserved, = legacy["pending_fields"]
    assert preserved["work_key"] == missing["work_key"]
    assert (preserved["field_state"], preserved["next_action"]) == ("unverified", "review_in_core")
    assert snapshot == before


@pytest.mark.parametrize("access", ["metadata_only", "not_requested"])
def test_basic_analysis_handoff_requires_current_evidence_access(access):
    from draftpaper_cli.literature_analysis_dependencies import describe_basic_analysis_handoff

    snapshot = _snapshot()
    snapshot["items"][0]["evidence_access"] = access
    with pytest.raises(ValueError, match="analysis body access denied"):
        describe_basic_analysis_handoff(snapshot, work_id="paper-a", fields=["methods"])


def test_collection_dependency_is_distinct_from_single_work_dependency():
    from draftpaper_cli.literature_analysis_dependencies import assess_analysis_binding, prepare_analysis_binding

    packet = prepare_analysis_binding(_snapshot(), work_id="paper-a", summary_field="screening_summary", analysis={"limitations": "Only one paper"},
                                      dependencies={"limitations": [{"kind": "collection", "scope": "candidates"}]})
    snapshot = _snapshot()
    snapshot["items"].append({"work_id": "paper-b", "title": "Second paper"})
    result = assess_analysis_binding(snapshot, packet, analysis={"limitations": "Only one paper"})
    assert result["fields"]["limitations"]["reason"] == "collection_membership_changed"


def test_analysis_cannot_change_under_an_old_output_binding():
    from draftpaper_cli.literature_analysis_dependencies import assess_analysis_binding

    result = assess_analysis_binding(_snapshot(), _packet(), analysis={"methods": "Changed claim", "research_question": "Explains the abstract"})
    assert result["fields"]["methods"]["reason"] == "analysis_output_changed"
    assert result["fields"]["research_question"]["status"] == "current"


@pytest.mark.parametrize("field,zh,en", [("read_status", "材料阅读状态", "Material reading status"), ("pdf_excerpt", "全文摘录", "Full-text excerpt")])
def test_material_analysis_field_changes_have_readable_bilingual_next_actions(field, zh, en):
    from draftpaper_cli.literature_review_model import build_review_model_from_snapshot

    snapshot = _snapshot()
    snapshot["items"][0]["analysis_field_states"] = {"deep_summary": {field: {"status": "stale", "reason": "input_field_changed"}}}
    model = build_review_model_from_snapshot(snapshot)
    assert model["items"][0]["states"]["analysis"] == "stale"
    assert any(zh in action["zh-CN"] and en in action["en"] for action in model["items"][0]["pending_actions"])


@pytest.mark.parametrize("damage", ["schema", "hash", "project", "empty_dependencies", "duplicate_work"])
def test_invalid_binding_is_not_current(damage):
    from draftpaper_cli.literature_analysis_dependencies import assess_analysis_binding

    packet = _packet()
    snapshot = _snapshot()
    if damage == "schema":
        packet["schema_version"] = "unknown"
    elif damage == "hash":
        packet["binding_hash"] = "sha256:" + "0" * 64
    elif damage == "project":
        snapshot["project_id"] = "another-project"
    elif damage == "empty_dependencies":
        packet["fields"]["methods"]["dependencies"] = []
    else:
        snapshot["items"].append(deepcopy(snapshot["items"][0]))
    result = assess_analysis_binding(snapshot, packet, analysis={"methods": "Explains the title", "research_question": "Explains the abstract"})
    assert result["status"] == "invalid"


def test_parse_and_passage_bindings_do_not_depend_on_other_parse_versions():
    from draftpaper_cli.document_parse_binding import parse_storage_key
    from draftpaper_cli.literature_analysis_dependencies import assess_analysis_binding, prepare_analysis_binding

    snapshot = _snapshot()
    key = parse_storage_key(snapshot["items"][0]["document_parses"][0])
    packet = prepare_analysis_binding(snapshot, work_id="paper-a", summary_field="screening_summary", analysis={"methods": "Bound parse", "scientific_results": "Bound passage"},
                                      dependencies={"methods": [{"kind": "parse", "work_id": "paper-a", "parse_key": key}],
                                                    "scientific_results": [{"kind": "passage", "work_id": "paper-a", "parse_key": key, "passage_index": 0}]})
    snapshot["items"][0]["document_parses"].append({"input_sha256": "sha256:" + "9" * 64, "parser": "other"})
    assert assess_analysis_binding(snapshot, packet, analysis={"methods": "Bound parse", "scientific_results": "Bound passage"})["status"] == "current"
    snapshot["items"][0]["document_parses"][0]["passages_file_sha256"] = "sha256:" + "8" * 64
    result = assess_analysis_binding(snapshot, packet, analysis={"methods": "Bound parse", "scientific_results": "Bound passage"})
    assert {row["reason"] for row in result["fields"].values()} == {"parse_evidence_changed"}


def test_new_current_pdf_invalidates_old_parse_analysis_even_if_old_bytes_remain():
    from draftpaper_cli.document_parse_binding import parse_storage_key
    from draftpaper_cli.literature_analysis_dependencies import assess_analysis_binding, prepare_analysis_binding

    snapshot = _snapshot()
    key = parse_storage_key(snapshot["items"][0]["document_parses"][0])
    packet = prepare_analysis_binding(snapshot, work_id="paper-a", summary_field="screening_summary", analysis={"methods": "Old content explanation"},
                                      dependencies={"methods": [{"kind": "parse", "work_id": "paper-a", "parse_key": key}]})
    snapshot["items"][0]["last_document_parse_receipt"] = {"input_sha256": "sha256:" + "9" * 64}
    assert assess_analysis_binding(snapshot, packet, analysis={"methods": "Old content explanation"})["fields"]["methods"]["reason"] == "parse_evidence_changed"


@pytest.mark.parametrize("damage", ["not_a_list", "bad_fields", "foreign_subject"])
def test_malformed_or_foreign_record_binding_does_not_leave_analysis_visible(damage):
    from draftpaper_cli.literature_analysis_dependencies import apply_analysis_dependency_policy

    snapshot = _snapshot()
    original = deepcopy(snapshot["items"])
    packet = _packet()
    original[0]["screening_summary"] = {"methods": "Explains the title", "research_question": "Explains the abstract"}
    original[0]["analysis_bindings"] = {"screening_summary": [packet]}
    snapshot["items"] = deepcopy(original)
    if damage == "not_a_list":
        original[0]["analysis_bindings"]["screening_summary"] = "invalid"
    elif damage == "bad_fields":
        packet["fields"] = [{"malformed": True}]
    else:
        packet["work_id"] = "other-work"
    if damage != "not_a_list":
        original[0]["analysis_bindings"]["screening_summary"] = [packet]
    apply_analysis_dependency_policy(snapshot, original_items=original)
    assert not snapshot["items"][0].get("screening_summary")
    assert all(row["status"] != "current" for row in snapshot["items"][0]["analysis_field_states"]["screening_summary"].values())


@pytest.mark.parametrize("dependency", [
    {"kind": "field", "work_id": "paper-a", "field": "api_token"},
    {"kind": "field", "work_id": "missing", "field": "title"},
    {"kind": "passage", "work_id": "paper-a", "parse_key": "missing", "passage_index": 0},
    {"kind": "collection", "scope": "confirmed"},
])
def test_unavailable_or_unsupported_dependency_refuses_preparation(dependency):
    from draftpaper_cli.literature_analysis_dependencies import prepare_analysis_binding

    with pytest.raises(ValueError):
        prepare_analysis_binding(_snapshot(), work_id="paper-a", summary_field="screening_summary", analysis={"methods": "Unproven explanation"}, dependencies={"methods": [dependency]})
