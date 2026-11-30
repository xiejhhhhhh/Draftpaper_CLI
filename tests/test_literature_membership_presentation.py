from draftpaper_cli.literature_review_html import render_literature_review
from draftpaper_cli.literature_review_model import build_review_model_from_snapshot


def test_review_explains_admission_confirmation_and_deep_reading_separately(tmp_path):
    snapshot = {
        "schema_version": "dpl.shared_literature_snapshot.v1", "status": "available",
        "project_id": "fixture", "scope": "candidates", "items": [{
            "work_id": "doi:10.1000/presentation", "title": "Known receipt-backed state",
            "core_review_state": {"admission": "accepted", "confirmation": "confirmed", "deep_reading": "not_established"},
        }],
    }
    model = build_review_model_from_snapshot(snapshot)
    references = tmp_path / "references"
    references.mkdir()
    render_literature_review(references, model)
    html = (references / "review/index.html").read_text(encoding="utf-8")
    readable, _ = html.split('<summary><span data-lang="zh-CN">技术核查', 1)
    assert 'class="scientific-states"' in readable
    assert "已准入" in readable and "Admitted" in readable
    assert "已确认" in readable and "Confirmed" in readable
    assert "深读尚未核验" in readable and "Deep reading not verified" in readable


def test_legacy_record_flags_do_not_become_scientific_state():
    model = build_review_model_from_snapshot({
        "schema_version": "dpl.shared_literature_snapshot.v1", "status": "available", "items": [{
            "work_id": "legacy", "title": "Imported flags are not receipts",
            "admission_state": "accepted", "confirmed": True, "deep_summary": {"methods": "Existing basic summary"},
        }],
    })
    row = model["items"][0]
    assert row["states"]["admission"] == row["states"]["confirmation"] == row["states"]["deep_reading"] == "not_established"
