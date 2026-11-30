import copy
import json

import pytest

from draftpaper_cli.literature_review_model import build_review_model_from_snapshot


def _snapshot():
    return {"schema_version": "dpl.shared_literature_snapshot.v1", "status": "available",
        "project_id": "bilingual", "scope": "candidates", "items": [{
            "work_id": "astronomy", "screening_summary": {"methods": "Frozen features.",
            "limitations": "样本较小。"}, "title": "Study"}]}


def test_source_bound_display_translation_survives_rebuild_without_changing_science():
    from draftpaper_cli.literature_review_localization import prepare_display_translations, apply_display_translations

    model = build_review_model_from_snapshot(_snapshot())
    before = copy.deepcopy(model)
    request = prepare_display_translations(model)
    first = next(row for row in request["entries"] if row["slot"] == "content.methods")
    first["text"] = "使用冻结特征。"
    request["entries"] = [first]
    localized = apply_display_translations(model, request)
    assert localized["items"][0]["content"]["methods"] == {"en": "Frozen features.", "zh-CN": "使用冻结特征。"}
    assert model == before
    assert localized["input_binding"] == model["input_binding"]
    assert localized["items"][0]["states"] == model["items"][0]["states"]
    changed = _snapshot()
    changed["items"][0]["screening_summary"]["methods"] = "Updated method."
    rebuilt = apply_display_translations(build_review_model_from_snapshot(changed), request)
    assert rebuilt["items"][0]["content"]["methods"]["zh-CN"] == ""
    assert rebuilt["localization"]["stale_count"] == 1


def test_display_translation_cannot_resurrect_restricted_or_overwrite_existing_locale():
    from draftpaper_cli.literature_review_localization import prepare_display_translations, apply_display_translations

    model = build_review_model_from_snapshot(_snapshot())
    request = prepare_display_translations(model)
    request["entries"][0]["text"] = "实际译文。"
    request["entries"] = request["entries"][:1]
    restricted = _snapshot()
    restricted["items"][0]["evidence_access"] = "metadata_only"
    result = apply_display_translations(build_review_model_from_snapshot(restricted), request)
    assert result["items"][0]["content"] == {}
    assert "实际译文" not in json.dumps(result, ensure_ascii=False)
    current = copy.deepcopy(model)
    slot = request["entries"][0]["slot"].split(".", 1)[1]
    locale = request["entries"][0]["target_language"]
    current["items"][0]["content"][slot][locale] = "作者后来提供的中文。"
    result = apply_display_translations(current, request)
    assert result["items"][0]["content"][slot][locale] == "作者后来提供的中文。"


def test_translation_request_rejects_source_copy_wrong_language_and_duplicate_targets():
    from draftpaper_cli.literature_review_localization import prepare_display_translations, apply_display_translations

    model = build_review_model_from_snapshot(_snapshot())
    packet = prepare_display_translations(model)
    row = next(row for row in packet["entries"] if row["target_language"] == "zh-CN")
    packet["entries"] = [row]
    row["text"] = row["source_text"]
    with pytest.raises(ValueError, match="[Ll]anguage|[Tt]ranslation"):
        apply_display_translations(model, packet)
    row["text"] = "使用冻结特征。"
    packet["entries"].append(copy.deepcopy(row))
    with pytest.raises(ValueError, match="[Dd]uplicate"):
        apply_display_translations(model, packet)


def test_main_table_has_no_admission_column_and_explicit_exclusions_are_separate(tmp_path):
    from draftpaper_cli.literature_review_html import render_literature_review

    snapshot = _snapshot()
    snapshot["items"].extend([
        {"work_id": "exclude", "title": "Ecology study", "screening_admission_suggestion": "exclude",
         "screening_admission_reason": {"zh-CN": "学科不匹配。", "en": "Discipline mismatch."}},
        {"work_id": "deferred", "title": "Pending study", "screening_admission_suggestion": "defer"},
    ])
    render_literature_review(tmp_path, build_review_model_from_snapshot(snapshot))
    html = (tmp_path / "review/index.html").read_text(encoding="utf-8")
    main, exclusions = html.split('id="excluded-literature"', 1)
    assert "准入与建议" not in html and 'class="admission-judgment"' not in html
    assert main.count('<th scope="col">') == 7
    assert "Ecology study" not in main and "Ecology study" in exclusions
    assert "Pending study" in main and "Pending study" not in exclusions
    assert "学科不匹配" in exclusions


def test_missing_translation_never_renders_disliked_placeholder(tmp_path):
    from draftpaper_cli.literature_review_html import render_literature_review

    render_literature_review(tmp_path, build_review_model_from_snapshot(_snapshot()))
    html = (tmp_path / "review/index.html").read_text(encoding="utf-8")
    assert "English interpretation pending;" not in html
    assert "中文解读待补充；切换 English" not in html
    assert "Frozen features." in html
    assert "data-original-language" in html


def test_pdf_links_require_exact_verified_source_and_public_safe_url(tmp_path):
    import hashlib

    from draftpaper_cli.literature_read_policy import readable_literature_items
    from draftpaper_cli.literature_review_html import render_literature_review
    from draftpaper_cli.state_kernel import atomic_write_json

    pdf = tmp_path / "papers" / "paper.pdf"
    pdf.parent.mkdir()
    pdf.write_bytes(b"%PDF-1.4\nreview-test")
    digest = hashlib.sha256(pdf.read_bytes()).hexdigest()
    atomic_write_json(tmp_path / "references/literature_source_registry.json", {
        "schema_version": "dpl.literature_source_registry.v1", "sources": [
            {"source_id": "local", "source_type": "local_folder", "path": str(pdf.parent)}]})
    item = {"work_id": "pdf", "title": "Document", "local_document_id": "sha256:" + digest,
        "source_records": [{"source_id": "local", "source_type": "local_folder", "logical_locator": "paper.pdf", "file_id": "sha256:" + digest}],
        "pdf_path": "C:/untrusted/arbitrary.pdf", "pdf_url": "https://example.org/paper.pdf"}
    read = readable_literature_items(tmp_path, [item])
    model = build_review_model_from_snapshot({**_snapshot(), "items": read})
    assert model["items"][0]["pdf_links"]
    render_literature_review(tmp_path / "references", model)
    page = (tmp_path / "references/review/index.html").read_text(encoding="utf-8")
    assert "本地 PDF" in page and "在线 PDF" in page
    assert pdf.as_uri() in page
    assert "untrusted" not in page
    pdf.write_bytes(b"%PDF-changed")
    read = readable_literature_items(tmp_path, [{**item, "pdf_url": "https://example.org/?token=secret"}])
    row = build_review_model_from_snapshot({**_snapshot(), "items": read})["items"][0]
    assert row["pdf_links"] == []


def test_agent_translation_prepare_apply_is_display_only_and_incremental(tmp_path, monkeypatch):
    from draftpaper_cli.literature_analysis_dependencies import prepare_literature_analysis, apply_literature_analysis
    from draftpaper_cli.literature_code_enrichment import enrich_literature_code_leads
    from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records
    from draftpaper_cli.literature_review_localization import prepare_display_translations
    from draftpaper_cli.literature_review_model import build_literature_review_model
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs, refresh_reference_outputs
    from draftpaper_cli.state_kernel import atomic_write_json

    project = create_project(root=tmp_path, idea="Evidence translation", field="science")
    root = project.path
    write_reference_outputs(root, [{**item, "reference_origin": "manual"} for item in _snapshot()["items"]])
    stage_manifest = json.loads((root / "references/stage_manifest.json").read_text(encoding="utf-8"))
    assert "references/review/translations.json" not in stage_manifest["output_files"]
    before = project_registry_items(root)
    model = build_literature_review_model(root)
    packet = prepare_display_translations(model)
    entry = next(entry for entry in packet["entries"] if entry["slot"] == "content.methods")
    entry["text"] = "使用冻结特征。"
    request = root / "request.json"
    atomic_write_json(request, {"purpose": "display_translation", "entries": [entry]})
    proposal = prepare_literature_analysis(root, work_id="astronomy", request_file=str(request))
    guarded = {str(path.relative_to(root)): path.read_bytes() for path in [root / "project.json", root / "references/stage_manifest.json"]}
    import draftpaper_cli.literature_review_html as review_html
    import draftpaper_cli.literature_html as detail_html

    original_render = review_html.render_literature_review
    original_detail_render = detail_html.render_literature_html
    page_before = (root / "references/review/index.html").read_bytes()
    detail, = [path for path in (root / "references/literature_summaries").glob("*.html") if path.name != "index.html"]
    detail_before = detail.read_bytes()

    def fail_render(*args, **kwargs):
        raise RuntimeError("injected translation page failure")

    monkeypatch.setattr(review_html, "render_literature_review", fail_render)
    with pytest.raises(RuntimeError, match="injected"):
        apply_literature_analysis(root, proposal_file=proposal["proposal_file"], binding_hash=proposal["binding_hash"])
    assert not (root / "references/review/translations.json").exists()
    assert (root / "references/review/index.html").read_bytes() == page_before
    monkeypatch.setattr(review_html, "render_literature_review", original_render)
    monkeypatch.setattr(detail_html, "render_literature_html", fail_render)
    with pytest.raises(RuntimeError, match="injected"):
        apply_literature_analysis(root, proposal_file=proposal["proposal_file"], binding_hash=proposal["binding_hash"])
    assert not (root / "references/review/translations.json").exists()
    assert (root / "references/review/index.html").read_bytes() == page_before
    assert detail.read_bytes() == detail_before
    monkeypatch.setattr(detail_html, "render_literature_html", original_detail_render)
    receipt = apply_literature_analysis(root, proposal_file=proposal["proposal_file"], binding_hash=proposal["binding_hash"])
    assert receipt["scientific_confirmation"] == "unchanged"
    assert project_registry_items(root) == before
    assert all((root / path).read_bytes() == data for path, data in guarded.items())
    assert 'data-dpl-zh="使用冻结特征。"' in detail.read_text(encoding="utf-8")
    assert detail.relative_to(root).as_posix() in receipt["outputs"]
    import hashlib

    manifest = json.loads((root / "references/literature_output_manifest.json").read_text(encoding="utf-8"))
    for artifact in manifest["artifacts"]:
        if artifact["path"].startswith("references/review/"):
            assert artifact["sha256"] == "sha256:" + hashlib.sha256((root / artifact["path"]).read_bytes()).hexdigest()
    from draftpaper_cli.literature_integrity import _audit_snapshot_output_binding

    assert _audit_snapshot_output_binding(root, manifest["snapshot_hash"])["status"] == "passed"
    assert build_literature_review_model(root)["items"][0]["content"]["methods"]["zh-CN"] == "使用冻结特征。"
    refresh_reference_outputs(root)
    assert "使用冻结特征。" in (root / "references/review/index.html").read_text(encoding="utf-8")
    assert 'data-dpl-zh="使用冻结特征。"' in detail.read_text(encoding="utf-8")
    enrich_literature_code_leads(root)
    assert 'data-dpl-zh="使用冻结特征。"' in detail.read_text(encoding="utf-8")
    assert project_registry_items(root) == before
    repeated = apply_literature_analysis(root, proposal_file=proposal["proposal_file"], binding_hash=proposal["binding_hash"])
    assert repeated["status"] == "bound"
    items = project_registry_items(root)
    items[0]["screening_summary"]["methods"] = "Author's updated method."
    replace_literature_records(root, items)
    for page in (root / "references/review/index.html", detail):
        html = page.read_text(encoding="utf-8")
        assert "Author&#x27;s updated method." in html
        assert "使用冻结特征。" not in html


def test_stale_translation_apply_refuses_without_overwriting_the_author(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import prepare_literature_analysis, apply_literature_analysis
    from draftpaper_cli.literature_repository import project_registry_items, replace_literature_records
    from draftpaper_cli.literature_review_localization import prepare_display_translations
    from draftpaper_cli.literature_review_model import build_literature_review_model
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs
    from draftpaper_cli.state_kernel import atomic_write_json

    root = create_project(root=tmp_path, idea="Local source change", field="science").path
    write_reference_outputs(root, [{**item, "reference_origin": "manual"} for item in _snapshot()["items"]])
    request = prepare_display_translations(build_literature_review_model(root))
    entry = next(row for row in request["entries"] if row["slot"] == "content.methods")
    entry["text"] = "使用冻结特征。"
    atomic_write_json(root / "request.json", {"purpose": "display_translation", "entries": [entry]})
    proposal = prepare_literature_analysis(root, work_id="astronomy", request_file="request.json")
    items = project_registry_items(root)
    items[0]["screening_summary"]["methods"] = "Author's updated method."
    replace_literature_records(root, items)
    before = project_registry_items(root)
    with pytest.raises(ValueError, match="source changed"):
        apply_literature_analysis(root, proposal_file=proposal["proposal_file"], binding_hash=proposal["binding_hash"])
    assert project_registry_items(root) == before
    assert not (root / "references/review/translations.json").exists()


def test_verified_pdf_paths_do_not_leak_another_works_identical_attachment(tmp_path):
    import hashlib

    from draftpaper_cli.literature_attachment_integrity import AttachmentVerifier

    first, second = tmp_path / "first.pdf", tmp_path / "second.pdf"
    first.write_bytes(b"%PDF-same-content")
    second.write_bytes(first.read_bytes())
    digest = "sha256:" + hashlib.sha256(first.read_bytes()).hexdigest()
    verifier = AttachmentVerifier()
    for name in (first, second):
        item = {"work_id": name.stem, "current_document_content": digest, "source_records": [
            {"source_id": name.stem, "logical_locator": name.name, "file_id": digest}]}
        assert verifier.verify(tmp_path, item, {name.stem: {"source_type": "local_folder", "path": str(tmp_path)}}) == "content_verified"
        assert verifier.verified_paths(digest) == [name]


@pytest.mark.parametrize("url", ["https://example.org/p.pdf?sig=PRIVATE", "https://example.org/p.pdf?%74oken=PRIVATE",
    "https://example.org/p.pdf?%73%69%67=PRIVATE", "https://example.org/p.pdf#sig=PRIVATE"])
def test_credential_bearing_pdf_urls_are_not_published(url):
    from draftpaper_cli.literature_review_model import public_literature_url

    assert public_literature_url(url) == ""


def test_older_translation_proposal_cannot_replace_a_newer_correction(tmp_path):
    from draftpaper_cli.literature_analysis_dependencies import prepare_literature_analysis, apply_literature_analysis
    from draftpaper_cli.literature_review_localization import prepare_display_translations
    from draftpaper_cli.literature_review_model import build_literature_review_model
    from draftpaper_cli.project_scaffold import create_project
    from draftpaper_cli.references import write_reference_outputs
    from draftpaper_cli.state_kernel import atomic_write_json

    root = create_project(root=tmp_path, idea="Translation correction fencing", field="science").path
    write_reference_outputs(root, [{**item, "reference_origin": "manual"} for item in _snapshot()["items"]])
    entries = prepare_display_translations(build_literature_review_model(root))["entries"]
    entry = next(row for row in entries if row["slot"] == "content.methods")
    proposals = []
    for text in ("使用冻结特征。", "采用冻结特征。"):
        atomic_write_json(root / "request.json", {"purpose": "display_translation", "entries": [{**entry, "text": text}]})
        proposals.append(prepare_literature_analysis(root, work_id="astronomy", request_file="request.json"))
    newer, older = proposals[1], proposals[0]
    apply_literature_analysis(root, proposal_file=newer["proposal_file"], binding_hash=newer["binding_hash"])
    before = (root / "references/review/translations.json").read_bytes()
    with pytest.raises(ValueError, match="[Tt]ranslation target changed"):
        apply_literature_analysis(root, proposal_file=older["proposal_file"], binding_hash=older["binding_hash"])
    assert (root / "references/review/translations.json").read_bytes() == before
