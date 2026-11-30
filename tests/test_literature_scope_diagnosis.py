from __future__ import annotations

import json

import pytest

from draftpaper_cli import literature_search
from draftpaper_cli.cli_output import compact_payload
from draftpaper_cli.literature_default_plan import derive_literature_plan
from draftpaper_cli.literature_research_queries import METHOD, PRIMARY, research_scope_assessment
from draftpaper_cli.project_scaffold import create_project


def _assess(row, title, abstract):
    return research_scope_assessment(
        {"title": title, "abstract": abstract, "research_query_ids": [row["query_id"]]},
        {"research_queries": [row]},
    )


@pytest.mark.parametrize(("idea", "title", "abstract"), [
    ("Measurement of marsh temperature", "Marsh temperature measurements",
     "We measured marsh temperature at four field stations."),
    ("Mapping estuary water quality using remote sensing", "Mapping estuary water quality",
     "We mapped estuary water quality using remote sensing at four survey sites."),
    ("Classification of astronomical transients", "Classification performance of astronomical transients",
     "This study classified astronomical transients in three seasons."),
    ("Classification of astronomical transients", "Classification performance of astronomical transients",
     "Astronomical transients were classified independently in three seasons."),
    ("面向河口水质监测的遥感观测", "遥感河口水质监测", "本研究监测了河口水质，并报告了三个观测站的结果。"),
])
def test_default_task_anchor_can_be_the_studys_own_completed_verb(tmp_path, idea, title, abstract):
    row = derive_literature_plan(tmp_path, {"idea": idea})["queries"][0]
    result = _assess(row, title, abstract)
    assert result["status"] == "matched" and result["purpose"] == PRIMARY


@pytest.mark.parametrize("abstract", [
    "We measured marsh temperature in prior work. This study compared public reports.",
    "We previously measured marsh temperature. This study compared public reports.",
    "We did not measure marsh temperature. This study compared public reports.",
    "We plan to measure marsh temperature in later work.",
    "Researchers measured marsh temperature. This study compared public reports.",
    "We compared field budgets.\nAn earlier review discussed marsh temperature measurements.",
])
def test_current_work_gate_still_requires_a_completed_current_task(tmp_path, abstract):
    row = derive_literature_plan(tmp_path, {"idea": "Measurement of marsh temperature"})["queries"][0]
    result = _assess(row, "Marsh temperature measurements", abstract)
    assert result["status"] == "pending_material"
    assert result["primary_evidence_anchor_checks"][row["query_id"]]["missing"] == [2]


def test_named_resource_spelling_does_not_require_one_long_title_phrase(tmp_path):
    idea = "Classification of RAD/OBS flaring AGN and XRBs using spectroscopy"
    row = derive_literature_plan(tmp_path, {"idea": idea})["queries"][0]
    title = "Flaring AGNs and X-ray binaries in the RAD-OBS survey"
    body = "We classified flaring AGNs and XRBs in the RAD-OBS survey with independent test partitions."
    assert _assess(row, title, body)["status"] == "matched"
    assert _assess(row, title.replace("RAD-OBS", "OTHER"), body.replace("RAD-OBS", "OTHER"))["status"] == "mismatch"


def test_platform_background_has_its_own_domain_not_the_authors_audit_word(tmp_path):
    metadata = {"idea": "An auditable wetland workflow", "research_objective": {
        "working_title": "An auditable workflow for heterogeneous wetland evidence in Google Earth Engine",
        "scientific_objective": "Develop and evaluate an auditable Earth-observation workflow for wetlands.",
    }}
    rows = derive_literature_plan(tmp_path, metadata)["queries"]
    primary = next(row for row in rows if row["purpose"] == PRIMARY)
    rows = [row for row in rows if row["purpose"] == METHOD]
    title = "Remote sensing models in Google Earth Engine"
    body = "We implemented a remote sensing model in Google Earth Engine and tested it against regional measurements."
    assert any(_assess(row, title, body)["purpose"] == METHOD for row in rows)
    assert _assess(primary, title, body)["status"] == "mismatch"
    assert not any(_assess(row, title, "This overview explains the project's funding model.")["purpose"] == METHOD for row in rows)
    assert _assess(primary, "Wetland audit of funding", "We audited the wetland funding and archived the budget.")["status"] == "mismatch"


def test_validation_background_requires_more_than_a_future_use_mention():
    query = {"query_id": "validation", "group": "validation", "purpose": METHOD,
             "query": "spatial cross validation", "anchors": [["spatial"], ["cross validation"]]}
    title = "Spatial cross validation"
    assert _assess(query, title, "The review shows that cross-validation yields optimistic errors with spatial dependence.")["purpose"] == METHOD
    assert _assess(query, title, "Future work will consider spatial cross-validation.")["status"] == "mismatch"


def test_declared_technique_and_modality_are_usable_as_a_method_scope(tmp_path):
    metadata = {"idea": "Classification of flaring sources", "field": "astronomy_machine_learning_xray"}
    rows = derive_literature_plan(tmp_path, metadata)["queries"]
    method = next(row for row in rows if row["purpose"] == METHOD)
    title = "Classification of X-ray objects from an independent telescope"
    body = "We classified X-ray observations with a machine learning classifier and evaluated the method."
    assert _assess(method, title, body)["purpose"] == METHOD
    assert _assess(method, title.replace("X-ray", "optical"), body.replace("X-ray", "optical"))["status"] == "mismatch"
    assert _assess(rows[0], title, body)["status"] == "mismatch"


@pytest.mark.parametrize("direct_result", [False, True])
def test_scope_report_separates_method_only_results_from_primary_gaps(tmp_path, monkeypatch, direct_result):
    project = create_project(root=tmp_path, idea="Mapping estuary water quality using remote sensing",
                             field="coastal Earth observation").path
    source = {"title": "Methods of mapping estuary water quality", "authors": ["A. Example"], "year": "2024",
              "doi": "10.1000/scope-report", "source": "crossref",
              "abstract": "We developed a remote sensing mapping algorithm for coastal water quality."}

    def discovery(query, **_kwargs):
        empirical = {
            **source, "doi": "10.1000/scope-confirmed",
            "title": "Remote sensing maps of estuary water quality",
            "abstract": "We mapped estuary water quality using remote sensing at four independent field stations.",
        }
        return [dict(source), empirical] if direct_result else [dict(source)]

    monkeypatch.setattr(literature_search, "search_free_literature", discovery)
    monkeypatch.setenv("DRAFTPAPER_DISABLE_SPECIALIZED_PROVIDERS", "1")
    monkeypatch.setenv("DRAFTPAPER_DISABLE_IDENTITY_NETWORK", "1")
    result = literature_search.search_literature_for_project(
        project, fetch_policy_mode="resolve_only", enrich_code_sources=False,
    )
    assert result["literature_plan"]["status"] == "ready"
    scope = compact_payload(result)["research_scope_screening"]
    assert scope["status"] == ("candidates_screened_in" if direct_result else "primary_not_screened_in")
    assert scope["primary_evidence"]["accepted"] == int(direct_result)
    assert scope["method_background"]["accepted"] == 1
    report = json.loads((project / "references/prefetch_relevance_report.json").read_text(encoding="utf-8"))
    rows = {row["purpose"]: row for row in report["research_scope_queries"]}
    assert rows[PRIMARY]["reason_counts"] == {"primary_task_evidence_missing": 1}
    assert rows[METHOD]["accepted"] == 1
    records = json.loads((project / "references/literature_items.json").read_text(encoding="utf-8"))
    assert {row["doi"]: row["citation_eligibility"] for row in records if row["postfetch_state"].startswith("accepted")} == {
        "10.1000/scope-report": "context_only",
        **({"10.1000/scope-confirmed": "eligible_for_declared_role"} if direct_result else {}),
    }
