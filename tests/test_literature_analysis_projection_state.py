from copy import deepcopy

import pytest

from draftpaper_cli.literature_analysis_dependencies import (
    apply_analysis_dependency_policy,
    prepare_analysis_binding,
)


@pytest.mark.parametrize("changed,legacy_state,expected", [(False, "stale", "current"), (True, "current", "stale")])
def test_shared_analysis_state_matches_assessed_fields_without_rewriting_canonical(changed, legacy_state, expected):
    snapshot = {"schema_version": "dpl.shared_literature_snapshot.v1", "status": "available",
                "project_id": "projection-project", "scope": "candidates",
                "items": [{"work_id": "paper-a", "title": "Original title"}]}
    analysis = {"methods": "An explanation bound to the original title"}
    packet = prepare_analysis_binding(
        snapshot, work_id="paper-a", summary_field="screening_summary", analysis=analysis,
        dependencies={"methods": [{"kind": "field", "work_id": "paper-a", "field": "title"}]},
    )
    snapshot["items"][0].update({"screening_summary": {**analysis, "limitations": "Keep my note"},
                                 "analysis_bindings": {"screening_summary": [packet]},
                                 "basic_analysis_state": legacy_state})
    if changed:
        snapshot["items"][0]["title"] = "A genuinely changed title"
    originals = deepcopy(snapshot["items"])
    before = deepcopy(originals)
    apply_analysis_dependency_policy(snapshot, original_items=originals)
    item = snapshot["items"][0]
    assert item["analysis_field_states"]["screening_summary"]["methods"]["status"] == expected
    assert item["basic_analysis_state"] == expected
    assert item["screening_summary"]["limitations"] == "Keep my note"
    assert originals == before


def test_legacy_unbound_analysis_is_not_upgraded_by_shared_read_policy():
    item = {"work_id": "legacy", "screening_summary": {"methods": "Old manual explanation"},
            "basic_analysis_state": "stale"}
    originals = [deepcopy(item)]
    snapshot = {"items": [item]}
    apply_analysis_dependency_policy(snapshot, original_items=originals)
    assert snapshot["items"][0] == originals[0]
