from __future__ import annotations

import json
from pathlib import Path

import pytest

from draftpaper_cli.paper_fetch_adapter import _execute_fetch_decisions, _legacy_enrich_with_paper_fetch, _reuse_cached_fetches


def _execute(tmp_path, runner, count=1):
    (tmp_path / "references").mkdir(exist_ok=True)
    items = [{"title": f"Research paper {index}", "doi": f"10.1000/paper-{index}", "work_id": f"doi:10.1000/paper-{index}", "aliases": [f"local-{index}"]} for index in range(count)]
    decisions = [{"fetch": True, "query": item["doi"], "work_id": item["work_id"], "candidate_id": str(index)} for index, item in enumerate(items)]
    return _execute_fetch_decisions(tmp_path, items, decisions, {"batch_concurrency": 1}, command=None, runner=runner, timeout=5)


def _success(command):
    output = Path(command[command.index("--output") + 1])
    output.write_text(json.dumps({"markdown": "# Methods\nWe evaluate a controlled scientific benchmark.", "article": {"metadata": {"title": "Research paper 0", "doi": "10.1000/paper-0"}}}), encoding="utf-8")
    return {"returncode": 0}


def test_http_200_verification_html_is_not_counted_as_fulltext(tmp_path):
    def runner(command, **kwargs):
        output = Path(command[command.index("--output") + 1])
        output.write_text('<html><body>Verify you are human</body></html>', encoding="utf-8")
        return {"returncode": 0, "http_status": 200}

    enriched, manifest = _execute(tmp_path, runner)
    assert manifest["success_count"] == 0
    assert manifest["failures"][0]["reason"] == "invalid_content"
    assert not enriched[0].get("pdf_text_excerpt")


@pytest.mark.parametrize("prefix", ["<!-- gateway -->\n", "\ufeff<?xml version='1.0'?>\n", "Gateway response follows:\n"])
def test_nested_verification_document_is_rejected_by_fresh_and_cached_readers(tmp_path, prefix):
    import hashlib

    from draftpaper_cli.literature_fetch_requests import _material

    text = prefix + '<!DOCTYPE html><html><head><title>Just a moment</title></head><body>Verify you are human</body></html>'

    def runner(command, **kwargs):
        output = Path(command[command.index("--output") + 1])
        output.write_text(json.dumps({"markdown": text}), encoding="utf-8")
        return {"returncode": 0, "http_status": 200}

    enriched, manifest = _execute(tmp_path, runner)
    assert manifest["success_count"] == 0
    assert manifest["failures"][0]["reason"] == "invalid_content"
    assert not enriched[0].get("pdf_text_excerpt")

    path = tmp_path / "references/fulltext/nested.json"
    path.write_text(json.dumps({"markdown": text}), encoding="utf-8")
    prior = {"outputs": [{"work_id": "doi:10.1000/paper-0", "path": "references/fulltext/nested.json", "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}]}
    (tmp_path / "references/paper_fetch_manifest.json").write_text(json.dumps(prior), encoding="utf-8")
    _, reused = _reuse_cached_fetches(tmp_path, [{"work_id": "doi:10.1000/paper-0", "title": "Research paper 0"}])
    assert reused == []
    with pytest.raises(ValueError, match="not article text"):
        _material(tmp_path, "references/fulltext/nested.json")


def test_article_markdown_with_html_tables_and_code_examples_remains_usable(tmp_path):
    from draftpaper_cli.literature_fetch_requests import _material

    text = '# Methods\nWe evaluate CAPTCHA classification.\n<table><tr><td>Accuracy</td><td>0.8</td></tr></table>\n```html\n<html><body>Example</body></html>\n```\n# Results\nThe model improves.'

    def runner(command, **kwargs):
        output = Path(command[command.index("--output") + 1])
        output.write_text(json.dumps({"markdown": text}), encoding="utf-8")
        return {"returncode": 0}

    enriched, manifest = _execute(tmp_path, runner)
    assert manifest["success_count"] == 1
    _, payload = _material(tmp_path, enriched[0]["paper_fetch_markdown_path"])
    assert payload["markdown"] == text


def test_temporary_network_failures_retry_at_most_twice(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return {"returncode": 1, "reason": "network_error", "stderr": "connection reset"}

    _, manifest = _execute(tmp_path, runner)
    assert len(calls) == 3
    assert manifest["failures"][0]["attempts"] == 3
    assert manifest["failures"][0]["reason"] == "network_error"


def test_retry_success_does_not_leave_a_false_failure(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        if len(calls) == 1:
            raise TimeoutError("temporary network timeout")
        return _success(command)

    _, manifest = _execute(tmp_path, runner)
    assert len(calls) == 2
    assert manifest["success_count"] == 1
    assert manifest["failures"] == []
    assert manifest["outputs"][0]["attempts"] == 2


@pytest.mark.parametrize("status,reason", [(401, "auth_required"), (403, "access_restricted"), (404, "not_found"), (410, "provider_unavailable")])
def test_non_retryable_errors_include_an_actionable_safe_handoff(tmp_path, status, reason):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return {"returncode": 1, "http_status": status, "stderr": 'Authorization: Bearer secret-value https://host/file?X-Amz-Signature=secret-signature Cookie: session=secret-cookie'}

    _, manifest = _execute(tmp_path, runner)
    failure = manifest["failures"][0]
    assert len(calls) == 1
    assert failure["reason"] == reason
    handoff = failure["handoff"]
    assert handoff["work_id"] == "doi:10.1000/paper-0"
    assert handoff["title"] == "Research paper 0"
    assert handoff["aliases"] == ["local-0"]
    assert handoff["landing_url"] == "https://doi.org/10.1000/paper-0"
    assert handoff["save_to"].startswith("references/")
    assert handoff["next_action"]
    serialized = json.dumps(manifest)
    assert "secret-value" not in serialized
    assert "secret-signature" not in serialized
    assert "secret-cookie" not in serialized


def test_long_retry_after_is_deferred_not_ignored(tmp_path):
    calls = []

    def runner(command, **kwargs):
        calls.append(command)
        return {"returncode": 1, "http_status": 429, "headers": {"Retry-After": "3600"}}

    _, manifest = _execute(tmp_path, runner)
    failure = manifest["failures"][0]
    assert len(calls) == 1
    assert failure["reason"] == "rate_limited"
    assert failure["retry_after_seconds"] == 3600


def test_batch_cannot_register_an_output_outside_managed_fulltext(tmp_path):
    external = tmp_path / "private.json"
    external.write_text(json.dumps({"markdown": "Private unrelated text"}), encoding="utf-8")

    def runner(command, **kwargs):
        results = Path(command[command.index("--batch-results") + 1])
        results.write_text("\n".join(json.dumps({"index": index, "status": "ok", "output_path": str(external)}) for index in (1, 2, 3)), encoding="utf-8")
        return {"returncode": 0}

    enriched, manifest = _execute(tmp_path, runner, count=3)
    assert manifest["success_count"] == 0
    assert len(manifest["failures"]) == 3
    assert all(failure["reason"] == "invalid_content" for failure in manifest["failures"])
    assert all(not item.get("pdf_text_excerpt") for item in enriched)
    assert external.is_file()


def test_legacy_project_gets_the_same_safe_failure_handoff(tmp_path):
    def runner(command, **kwargs):
        return {"returncode": 1, "http_status": 401, "stderr": "Authorization: Bearer legacy-secret"}

    _, manifest = _legacy_enrich_with_paper_fetch(tmp_path, [{"title": "Legacy paper", "doi": "10.1000/legacy", "search_context": "methods"}], runner=runner)
    assert manifest["failures"][0]["reason"] == "auth_required"
    assert "legacy-secret" not in json.dumps(manifest)


def test_cached_verification_page_is_not_reused_as_valid_fulltext(tmp_path):
    import hashlib

    fulltext = tmp_path / "references/fulltext"
    fulltext.mkdir(parents=True)
    path = fulltext / "bad.json"
    path.write_text(json.dumps({"markdown": "<html>Verification page</html>"}), encoding="utf-8")
    manifest = {"outputs": [{"work_id": "doi:10.1000/paper-0", "path": "references/fulltext/bad.json", "sha256": "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()}]}
    (tmp_path / "references/paper_fetch_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    enriched, reused = _reuse_cached_fetches(tmp_path, [{"work_id": "doi:10.1000/paper-0", "title": "Research paper 0"}])
    assert reused == []
    assert not enriched[0].get("paper_fetch_cache_hit")


def test_batch_only_retries_failed_transient_works(tmp_path):
    queries = []

    def runner(command, **kwargs):
        if "--batch-results" in command:
            results = Path(command[command.index("--batch-results") + 1])
            output = tmp_path / "references/fulltext/batch-success.json"
            output.write_text(json.dumps({"markdown": "# Results\nValid controlled benchmark evidence."}), encoding="utf-8")
            rows = [{"index": 1, "status": "ok", "output_path": str(output)}]
            rows += [{"index": index, "status": "error", "reason": "network_error"} for index in (2, 3)]
            results.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
            return {"returncode": 0}
        queries.append(command[command.index("--query") + 1])
        return _success(command)

    _, manifest = _execute(tmp_path, runner, count=3)
    assert manifest["success_count"] == 3
    assert manifest["failures"] == []
    assert queries == ["10.1000/paper-1", "10.1000/paper-2"]
    assert [output["attempts"] for output in manifest["outputs"]] == [1, 2, 2]


def test_a_stale_file_cannot_make_a_no_output_request_successful(tmp_path):
    fulltext = tmp_path / "references/fulltext"
    fulltext.mkdir(parents=True)
    old = fulltext / "01_research_paper_0.json"
    old.write_text(json.dumps({"markdown": "Previous valid full text"}), encoding="utf-8")
    before = old.read_bytes()
    _, manifest = _execute(tmp_path, lambda *args, **kwargs: {"returncode": 0})
    assert manifest["success_count"] == 0
    assert old.read_bytes() == before
    assert not list(fulltext.glob(".fetch-*"))


def test_stale_batch_results_cannot_make_a_new_request_successful(tmp_path):
    fulltext = tmp_path / "references/fulltext"
    fulltext.mkdir(parents=True)
    old = fulltext / "previous.json"
    old.write_text(json.dumps({"markdown": "Previous valid full text"}), encoding="utf-8")
    rows = [{"index": index, "status": "ok", "output_path": str(old)} for index in (1, 2, 3)]
    (tmp_path / "references/paper_fetch_batch_results.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    _, manifest = _execute(tmp_path, lambda *args, **kwargs: {"returncode": 0}, count=3)
    assert manifest["success_count"] == 0
    assert old.is_file()
    assert not list((tmp_path / "references").glob(".fetch-batch-*"))
