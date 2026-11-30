from __future__ import annotations

import hashlib
import json
from unittest.mock import Mock

import pytest

from draftpaper_cli import paper_identity_resolution
from draftpaper_cli.paper_fetch_adapter import _reuse_cached_fetches_locked
from draftpaper_cli.paper_identity_resolution import resolve_literature_identities
from draftpaper_cli.project_scaffold import create_project


NATIVE = "2401.01234"
CONCEPT_DOI = f"10.48550/arXiv.{NATIVE}"
NATIVE_KEY = f"arxiv_id:{NATIVE}"
DOI_KEY = f"doi:{CONCEPT_DOI.lower()}"
NEW_KEY = "doi:10.1000/other-work"
FACET = {"query_id": "signal", "group": "signal"}
CONTRACT = {"research_queries": [FACET]}


def _candidate(**extra):
    return {
        "title": "Spectral signal quantification in stellar surveys",
        "authors": ["Ada Example", "Lin Zhang"],
        "year": "2024",
        "abstract": "The method evaluates spectral measurement quality.",
        "source_type": "online_search",
        "source_provider": "arxiv",
        "gate_state": "accepted",
        "research_evidence_scope": "method_background",
        "research_query_ids": ["signal"],
        "arxiv_id": NATIVE,
        "arxiv_version": "v1",
        "url": f"https://arxiv.org/abs/{NATIVE}v1",
        **extra,
    }


def _doi_alias(**extra):
    return _candidate(
        **{
            "arxiv_id": "",
            "arxiv_version": "",
            "doi": CONCEPT_DOI,
            "authors": ["A. Example", "L. Zhang"],
            "source_provider": "openalex",
            "url": f"https://doi.org/{CONCEPT_DOI}",
            **extra,
        },
    )


def _independent_work():
    return _doi_alias(doi="10.1000/other-work", title="An independent spectral survey method")


def _project(tmp_path):
    return create_project(root=tmp_path, idea="Spectral signal quantification", field="astronomy").path


def _resolve(root, items, *, budget=2, contract=CONTRACT, resolver=None):
    return resolve_literature_identities(
        root, items, query_contract=contract, fetch_policy={"mode": "resolve_only", "max_identity_candidates": budget},
        resolver=resolver,
    )


def _by_candidate(items):
    return {item["identity_resolution_receipt"]["candidate_id"]: item for item in items}


@pytest.mark.parametrize("alias_first", [False, True])
def test_exact_arxiv_observation_pair_uses_one_work_slot_and_never_copies_version(tmp_path, alias_first):
    root = _project(tmp_path)
    native, alias = _candidate(), _doi_alias()
    ordered = [alias, native] if alias_first else [native, alias]
    items = [*ordered, _independent_work()]
    output, summary = _resolve(root, items)
    by_id = _by_candidate(output)

    assert by_id[NATIVE_KEY]["identity_resolution_status"] == "resolved_exact"
    assert by_id[NEW_KEY]["identity_resolution_status"] == "resolved_exact"
    deferred = by_id[DOI_KEY]
    receipt = deferred["identity_resolution_receipt"]
    assert deferred["identity_resolution_status"] == "unresolved"
    assert receipt["reason_codes"] == ["arxiv_work_alias_deferred"]
    assert receipt["arxiv_work_alias"] == {"arxiv_id": NATIVE, "representative_candidate_id": NATIVE_KEY}
    assert not deferred["arxiv_version"] and not receipt.get("cache_hit")
    assert receipt["input_hash"] != by_id[NATIVE_KEY]["identity_resolution_receipt"]["input_hash"]
    assert deferred["resolved_work_id"] == DOI_KEY
    assert receipt["input"]["doi"] == CONCEPT_DOI.lower()
    assert receipt["resolved"] == receipt["checks"] == {}
    assert summary["identity_budget"]["new_candidates"] == 2
    assert summary["arxiv_alias_deferred_count"] == 1
    assert [item["arxiv_version"] for item in ordered] == (["", "v1"] if alias_first else ["v1", ""])
    assert len((root / "references/paper_identity_resolutions.jsonl").read_text(encoding="utf-8").splitlines()) == 3


@pytest.mark.parametrize("alias_first", [False, True])
def test_arxiv_alias_does_not_spend_a_second_research_group_turn(tmp_path, alias_first):
    native, alias = _candidate(), _doi_alias()
    other = {"query_id": "calibration", "group": "calibration"}
    peer = [
        _doi_alias(doi=f"10.1000/stellar-calibration-{index}", research_query_ids=[other["query_id"]])
        for index in (1, 2)
    ]
    pair = [alias, native] if alias_first else [native, alias]

    output, summary = _resolve(_project(tmp_path), [*pair, _independent_work(), *peer],
                               budget=3, contract={"research_queries": [FACET, other]})

    assert [row["candidate_id"] for row in (item["identity_resolution_receipt"] for item in output)
            if row["status"] == "resolved_exact"] == [NATIVE_KEY, "doi:10.1000/stellar-calibration-1", NEW_KEY]
    records = _by_candidate(output)
    assert records["doi:10.1000/stellar-calibration-2"]["identity_resolution_receipt"]["reason_codes"] == [
        "identity_candidate_limit_exceeded",
    ]
    assert records[DOI_KEY]["identity_resolution_receipt"]["reason_codes"] == ["arxiv_work_alias_deferred"]
    assert not records[DOI_KEY]["arxiv_version"]
    assert summary["identity_budget"]["new_candidates"] == 3
    assert summary["arxiv_alias_deferred_count"] == 1


def test_arxiv_alias_does_not_spend_a_turn_for_either_facet_in_its_group(tmp_path):
    second = {"query_id": "polarization", "group": FACET["group"]}
    peer = {"query_id": "calibration", "group": "calibration"}
    candidates = [
        _candidate(), _doi_alias(), _independent_work(),
        _doi_alias(doi="10.1000/stellar-polarization", research_query_ids=[second["query_id"]]),
        *(_doi_alias(doi=f"10.1000/stellar-calibration-{index}", research_query_ids=[peer["query_id"]])
          for index in (1, 2, 3)),
    ]

    output, summary = _resolve(_project(tmp_path), candidates, budget=5,
                               contract={"research_queries": [FACET, second, peer]})

    assert [row["candidate_id"] for row in (item["identity_resolution_receipt"] for item in output)
            if row["status"] == "resolved_exact"] == [
        NATIVE_KEY, "doi:10.1000/stellar-calibration-1", "doi:10.1000/stellar-polarization",
        "doi:10.1000/stellar-calibration-2", NEW_KEY,
    ]
    assert summary["identity_budget"]["new_candidates"] == 5


@pytest.mark.parametrize("different", [
    {"arxiv_version": "v2"},
    {"url": f"https://arxiv.org/abs/{NATIVE}v2"},
    {"arxiv_id": "2401.05678"},
    {"title": "Different publication despite an overlapping identifier"},
    {"authors": ["A. Different", "L. Zhang"]},
    {"year": "2025"},
    {"reference_origin": "manual", "retained": True},
    {"research_query_ids": ["other"]},
    {"research_evidence_scope": "primary_evidence"},
    {"document_version": "published version"},
    {"document_type": "dataset"},
])
def test_explicit_versions_conflicting_evidence_and_different_scope_are_not_coalesced(tmp_path, different):
    root = _project(tmp_path)
    other = {"query_id": "other", "group": "other"}
    items = [_candidate(), _doi_alias(**different)]
    output, summary = _resolve(root, items, contract={"research_queries": [FACET, other]})
    assert len(output) == 2
    assert all("arxiv_work_alias" not in item["identity_resolution_receipt"] for item in output)
    assert summary["identity_budget"]["new_candidates"] == 2


def test_previously_verified_alias_is_not_demoted_by_a_new_native_observation(tmp_path):
    root = _project(tmp_path)
    _resolve(root, [_doi_alias()])
    output, summary = _resolve(root, [_candidate(), _doi_alias(), _independent_work()])
    by_id = _by_candidate(output)
    assert by_id[DOI_KEY]["identity_resolution_status"] == "resolved_exact"
    assert by_id[DOI_KEY]["identity_resolution_receipt"]["cache_hit"]
    assert by_id[NEW_KEY]["identity_resolution_status"] == "resolved_exact"
    assert summary["identity_budget"]["new_candidates"] == 2


def test_alias_is_not_deferred_on_the_basis_of_an_unprocessed_representative(tmp_path, monkeypatch):
    root = _project(tmp_path)
    resolve = Mock(wraps=paper_identity_resolution.resolve_candidate_identity)
    monkeypatch.setattr(paper_identity_resolution, "resolve_candidate_identity", resolve)

    output, summary = _resolve(root, [_candidate(), _doi_alias()], budget=0)

    assert summary["identity_budget"]["new_candidates"] == 0
    resolve.assert_not_called()
    assert all(item["identity_resolution_receipt"]["reason_codes"] == ["identity_candidate_limit_exceeded"] for item in output)
    for item in output:
        receipt = item["identity_resolution_receipt"]
        assert receipt["status"] == item["identity_resolution_status"] == "unresolved"
        assert receipt["resolved"] == receipt["checks"] == {}
        assert receipt["input_hash"]
        assert not receipt["cache_hit"]


def test_custom_identity_resolver_keeps_its_existing_candidate_budget(tmp_path):
    root = _project(tmp_path)
    calls = []

    def resolver(row):
        calls.append(row.get("doi") or row["arxiv_id"])
        return {**row, "confidence": 1.0, "resolution_basis": "normalized_test_input"}

    output, summary = _resolve(root, [_candidate(), _doi_alias()], resolver=resolver)
    assert calls == [NATIVE, CONCEPT_DOI]
    assert summary["identity_budget"]["new_candidates"] == 2
    assert all(row["identity_resolution_status"] == "resolved_exact" for row in output)


@pytest.mark.parametrize("change", [
    {"work_id": "local-work:another"},
    {"document_version": "candidate-replacement"},
])
def test_identity_cache_cannot_transfer_a_receipt_to_another_key_or_document_version(tmp_path, change):
    root = _project(tmp_path)
    original = _independent_work()
    _resolve(root, [original])
    output, _ = _resolve(root, [{**original, **change}], budget=0)
    row, = output
    assert row["identity_resolution_status"] == "unresolved"
    assert not row["identity_resolution_receipt"]["cache_hit"]


def test_deferred_alias_cannot_acquire_a_legacy_cached_payload(tmp_path, monkeypatch):
    root = _project(tmp_path)
    refs = root / "references"
    cached = refs / "fulltext" / "alias.json"
    cached.parent.mkdir(exist_ok=True)
    cached.write_bytes(b"{}")
    (refs / "paper_fetch_manifest.json").write_text(
        json.dumps({"outputs": [{"work_id": DOI_KEY, "path": "references/fulltext/alias.json",
                                 "sha256": hashlib.sha256(cached.read_bytes()).hexdigest()}]}),
        encoding="utf-8",
    )
    alias = {
        **_doi_alias(),
        "resolved_work_id": DOI_KEY,
        "identity_resolution_status": "unresolved",
        "identity_resolution_receipt": {
            "candidate_id": DOI_KEY, "status": "unresolved", "reason_codes": ["arxiv_work_alias_deferred"],
        },
    }

    def forbid(*args, **kwargs):
        pytest.fail("Deferred alias reached cached full-text handling")

    monkeypatch.setattr("draftpaper_cli.paper_fetch_adapter._binding_issue", forbid)
    output, reused = _reuse_cached_fetches_locked(root, [alias])
    assert output == [alias] and reused == []
    assert cached.read_bytes() == b"{}"
