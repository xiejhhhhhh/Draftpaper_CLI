"""Summary navigation must follow Core's explicit pointers, not display order."""

from __future__ import annotations

import copy
import hashlib

import pytest

from draftpaper_cli.literature_html import render_literature_html
from draftpaper_cli.references import (
    _items_for_literature_summary_projection,
    _render_literature_html_summaries,
)


def fixture_items():
    return [
        {"bibtex_key": "Zeta", "doi": "10.1000/zeta", "title": "Zeta measurement study"},
        {"bibtex_key": "Alpha", "doi": "10.1000/alpha", "title": "Alpha measurement study"},
        {"bibtex_key": "Extra", "doi": "10.1000/extra", "title": "Extra metadata record"},
    ]


def test_unconfirmed_summary_paths_stay_bound_when_operational_order_differs(tmp_path, monkeypatch):
    refs = tmp_path / "references"
    refs.mkdir()
    corpus = {"schema_version": "dpl.literature_teaching_corpus.v1",
              "project_id": "fixture", "corpus_status": "confirmation_pending",
              "corpus_snapshot_hash": "sha256:unconfirmed-set",
              "accepted_works": [
                  {"canonical_work_id": "doi:10.1000/alpha", "citation_key": "Alpha",
                   "summary_detail_path": "references/literature_summaries/01_alpha.html"},
                  {"canonical_work_id": "doi:10.1000/zeta", "citation_key": "Zeta",
                   "summary_detail_path": "references/literature_summaries/02_zeta.html"},
              ]}
    original = copy.deepcopy(corpus)
    monkeypatch.setattr("draftpaper_cli.literature_teaching_corpus.write_literature_teaching_corpus", lambda _: corpus)
    items = fixture_items()
    original_items = copy.deepcopy(items)
    outputs = _render_literature_html_summaries(refs, items)
    for work in corpus["accepted_works"]:
        target = tmp_path / work["summary_detail_path"]
        assert target.is_file(), work
        assert work["citation_key"] in target.read_text(encoding="utf-8")
        assert work["summary_detail_path"] in outputs
    assert (refs / "literature_summaries/03_extra.html").is_file()
    assert corpus == original  # Navigation does not rewrite scientific membership.
    assert items == original_items


@pytest.mark.parametrize("pointer", [
    "../outside.html", "references/literature_summaries/../outside.html",
    "references/literature_summaries/nested/file.html", "https://host/file.html",
    "references/literature_summaries/index.html",
])
def test_renderer_rejects_unsafe_or_index_overwriting_explicit_pointer(tmp_path, pointer):
    refs = tmp_path / "references"
    refs.mkdir()
    old = refs / "literature_summaries"
    old.mkdir()
    (old / "index.html").write_text("Keep old publication", encoding="utf-8")
    item = {**fixture_items()[0], "summary_detail_path": pointer}
    with pytest.raises(ValueError):
        render_literature_html(refs, [item])
    assert (old / "index.html").read_text(encoding="utf-8") == "Keep old publication"


def test_duplicate_explicit_destinations_do_not_replace_old_publication(tmp_path):
    refs = tmp_path / "references"
    refs.mkdir()
    old = refs / "literature_summaries"
    old.mkdir()
    (old / "index.html").write_text("Keep old publication", encoding="utf-8")
    items = [{**item, "summary_detail_path": "references/literature_summaries/same.html"}
             for item in fixture_items()[:2]]
    with pytest.raises(ValueError):
        render_literature_html(refs, items)
    assert (old / "index.html").read_text(encoding="utf-8") == "Keep old publication"


def test_same_key_with_different_canonical_identity_has_no_registered_pointer():
    items = fixture_items()
    items[0]["summary_detail_path"] = "references/literature_summaries/untrusted.html"
    before = copy.deepcopy(items)
    corpus = {"corpus_status": "confirmation_pending", "accepted_works": [
        {"citation_key": "Zeta", "canonical_work_id": "doi:10.1000/some-other-work",
         "summary_detail_path": "references/literature_summaries/wrong.html"}]}
    projected = _items_for_literature_summary_projection(items, corpus)
    assert "summary_detail_path" not in projected[0]
    assert items == before


def legacy_title_pair():
    title = "Crop monitoring through remote sensing"
    item = {"bibtex_key": "Thesis", "title": title, "authors": ["A Researcher"],
            "year": "2025", "url": "https://example.edu/theses/123"}
    identity = hashlib.sha256(b"cropmonitoringthroughremotesensing").hexdigest()[:20]
    work = {"citation_key": "Thesis", "title": title, "year": "2025",
            "canonical_work_id": "title:" + identity,
            "identifiers": {"url": item["url"]},
            "summary_detail_path": "references/literature_summaries/51_thesis.html"}
    return item, work


def test_legacy_title_registry_summary_uses_exact_url_title_year_binding():
    item, work = legacy_title_pair()
    before = copy.deepcopy((item, work))
    corpus = {"corpus_status": "confirmation_pending", "accepted_works": [work]}
    projected = _items_for_literature_summary_projection([item], corpus)
    assert projected[0]["summary_detail_path"] == work["summary_detail_path"]
    assert (item, work) == before


@pytest.mark.parametrize("change", ["title", "year", "url", "missing_url", "id", "doi", "key", "arxiv", "explicit_id_with_doi"])
def test_legacy_summary_binding_rejects_incomplete_or_conflicting_metadata(change):
    item, work = legacy_title_pair()
    if change == "title":
        item["title"] = "Another study"
    elif change == "year":
        item["year"] = "2024"
    elif change == "url":
        item["url"] = "https://example.edu/theses/456"
    elif change == "missing_url":
        work["identifiers"] = {}
    elif change == "id":
        work["canonical_work_id"] = "title:unrelated"
    elif change == "doi":
        item["doi"] = "10.1000/unrelated"
    elif change == "arxiv":
        work["identifiers"]["arxiv"] = "2501.12345"
    elif change == "explicit_id_with_doi":
        item["work_id"] = "title:crop monitoring|author:a researcher|year:2025"
        item["doi"] = "10.1000/unrelated"
    else:
        work["citation_key"] = "AnotherKey"
    corpus = {"corpus_status": "confirmation_pending", "accepted_works": [work]}
    assert "summary_detail_path" not in _items_for_literature_summary_projection([item], corpus)[0]


@pytest.mark.parametrize("identifier", ["bibcode", "openalex_id"])
def test_explicit_title_identity_does_not_hide_other_strong_identifiers(identifier):
    item, work = legacy_title_pair()
    item["work_id"] = "title:crop monitoring|author:a researcher|year:2025"
    item[identifier] = "conflicting-record"
    corpus = {"corpus_status": "confirmation_pending", "accepted_works": [work]}
    assert "summary_detail_path" not in _items_for_literature_summary_projection([item], corpus)[0]


@pytest.mark.parametrize("destinations", [
    ("same.html", "SAME.html"),
    ("02_alpha.html", None),
])
def test_case_and_explicit_fallback_collisions_preserve_previous_index(tmp_path, destinations):
    refs = tmp_path / "references"
    refs.mkdir()
    old = refs / "literature_summaries"
    old.mkdir()
    (old / "index.html").write_text("Old", encoding="utf-8")
    items = fixture_items()[:2]
    for item, name in zip(items, destinations):
        if name:
            item["summary_detail_path"] = "references/literature_summaries/" + name
    with pytest.raises(ValueError):
        render_literature_html(refs, items)
    assert (old / "index.html").read_text(encoding="utf-8") == "Old"
