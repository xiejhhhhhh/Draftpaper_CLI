"""Parser router with pypdf baseline and optional MinerU connectors.

MinerU is never a core dependency.  The router records the actual parser,
route, quality decision and evidence binding; bibliography extraction never
becomes an automatic citation.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Callable, ContextManager, Iterator

from .document_context_budget import ensure_context_policy, estimate_input_tokens, load_context_policy, select_with_budget
from .document_identity import (
    ARXIV_VERSION_REVIEW_ISSUES, DOCUMENT_IDENTITY_POLICY,
    expected_arxiv_attachment, registered_arxiv_work_ids, resolve_work_identity,
)
from .document_normalization import load_mineru_markdown_or_json, normalize_pypdf
from .document_parse_binding import bind_document_parse
from .document_parse_quality import EXTRACTION_QUALITY_POLICY, assess_extraction_quality, extract_pypdf_pages
from .evidence_passages import select_evidence_passages
from .literature_local_attachments import PendingLocalAttachment, attach_source_to_work, select_pending_local_attachment
from .project_scaffold import _write_json
from .project_state import load_project
from .references import _extract_pdf_text_from_path, _load_existing_literature_items
from .remote_document_policy import check_remote_parse_eligibility
from .remote_parser_consent import consent_for_route


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def _verified_parse_input(source: Path, expected_hash: str) -> Iterator[Path]:
    """Give every parser the same bytes that identify the request."""
    with tempfile.TemporaryDirectory(prefix="dpl-parse-") as directory:
        snapshot = Path(directory) / source.name
        digest = hashlib.sha256()
        with source.open("rb") as original, snapshot.open("wb") as copied:
            for chunk in iter(lambda: original.read(1024 * 1024), b""):
                digest.update(chunk)
                copied.write(chunk)
        if digest.hexdigest() != expected_hash:
            raise ValueError("Stale parse input changed before extraction")
        yield snapshot


def _find_mineru_output(root: Path) -> Path | None:
    for name in ("content_list_v2.json", "content_list.json", "full.md", "content.md"):
        matches = sorted(root.rglob(name))
        if matches:
            return matches[0]
    return None


def _local_mineru_parse(source: Path, output_root: Path, timeout_seconds: int) -> tuple[Path | None, dict[str, Any]]:
    executable = os.getenv("MINERU_EXECUTABLE", "mineru").strip() or "mineru"
    if not shutil.which(executable):
        return None, {"status": "unavailable", "error_type": "executable_missing"}
    try:
        completed = subprocess.run(
            [executable, "-p", str(source), "-o", str(output_root)],
            check=False,
            capture_output=True,
            text=True,
            timeout=max(1, timeout_seconds),
        )
    except subprocess.TimeoutExpired:
        return None, {"status": "failed", "error_type": "timeout"}
    except OSError as exc:
        return None, {"status": "failed", "error_type": type(exc).__name__}
    parsed = _find_mineru_output(output_root)
    if completed.returncode == 0 and parsed:
        return parsed, {"status": "parsed", "return_code": 0, "route": "local"}
    return None, {"status": "failed", "return_code": completed.returncode, "error_type": "missing_expected_output"}


def _write_parse_receipt(output_root: Path, receipt: dict[str, Any]) -> Path:
    path = output_root / "parse_receipt.json"
    _write_json(path, receipt)
    return path


def _request_fingerprint(
    input_hash: str,
    *,
    parser: str,
    route: str,
    purpose: str,
    endpoint: str = "",
    document_class: str = "unknown",
    parser_version: str = "",
    parser_config: dict[str, Any] | None = None,
) -> str:
    payload = {
        "input_sha256": input_hash,
        "parser": parser,
        "route": route,
        "purpose": purpose,
        "endpoint": endpoint,
        "document_class": document_class,
        "parser_version": parser_version,
        "parser_config": parser_config or {},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _content_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _cached_parse(
    state_path: Path,
    output_root: Path,
    *,
    fingerprint: str,
) -> dict[str, Any] | None:
    receipt_path = output_root / "parse_receipt.json"
    if not receipt_path.is_file():
        return None
    try:
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(receipt, dict) or receipt.get("request_fingerprint") != fingerprint or receipt.get("status") not in {"parsed", "fallback"}:
        return None
    normalized_path = state_path / str(receipt["normalized_output"]) if receipt.get("normalized_output") else output_root / "normalized_document.json"
    passage_path = state_path / str(receipt["passages_output"]) if receipt.get("passages_output") else output_root / "evidence_passages.jsonl"
    boundary = (state_path / "references/document_parses").resolve()
    if not boundary.is_relative_to(state_path.resolve()) or any(not path.resolve().is_relative_to(boundary) or path.is_symlink() for path in (normalized_path, passage_path)):
        return None
    if not normalized_path.is_file():
        return None
    output = receipt.get("output")
    if output:
        output_path = (state_path / str(output)).resolve()
        if state_path not in output_path.parents and output_path != state_path:
            return None
        if not output_path.is_file() or not receipt.get("output_sha256") or _sha256(output_path) != receipt["output_sha256"]:
            return None
    receipt = {**receipt, "cache_hit": True}
    try:
        normalized = json.loads(normalized_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(normalized, dict) or not receipt.get("normalized_sha256") or _content_hash(normalized) != receipt["normalized_sha256"]:
        return None
    if normalized.get("work_id") != receipt.get("work_id") or normalized.get("document_id") != receipt.get("document_id"):
        return None
    passages: list[dict[str, Any]] = []
    if passage_path.is_file():
        for line in passage_path.read_text(encoding="utf-8").splitlines():
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                return None
            if isinstance(value, dict):
                passages.append(value)
    if not receipt.get("passages_sha256") or _content_hash(passages) != receipt["passages_sha256"]:
        return None
    return {
        "status": "cached",
        "receipt": receipt,
        "receipt_path": receipt_path.relative_to(state_path).as_posix(),
        "normalized_path": normalized_path.relative_to(state_path).as_posix(),
        "normalized": normalized,
        "passages": passages,
        "binding": {"status": "cached", "work_id": receipt.get("work_id"), "normalized_output": normalized_path.relative_to(state_path).as_posix(), "passage_count": receipt.get("evidence_passage_count", 0)},
        "citation_policy": "bibliography_candidates_require_identity_and_metadata_audit",
    }


def _append_project_record(path: Path, record: dict[str, Any], *, key: str = "records") -> None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    raw_values = payload.get(key)
    values: list[Any] = raw_values if isinstance(raw_values, list) else []
    marker = str(record.get("document_id") or record.get("input_sha256") or "")
    values = [value for value in values if not isinstance(value, dict) or str(value.get("document_id") or value.get("input_sha256") or "") != marker]
    values.append(record)
    payload["schema_version"] = payload.get("schema_version") or "dpl.document_parse_cost_report.v1"
    payload[key] = values
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_json(path, payload)


def _refresh_literature_index(project: Path) -> None:
    try:
        from .references import refresh_reference_outputs

        refresh_reference_outputs(project)
    except (OSError, json.JSONDecodeError, ValueError):
        return


def _query_anchors(project: Path) -> list[Any]:
    path = project / "references/query_contract.json"
    if not path.is_file():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not isinstance(value.get("must_preserve_terms", []), list):
        raise ValueError("Invalid query contract passage selection anchors")
    return value.get("must_preserve_terms", [])


def _parse_request_options(project: Path, *, use_mineru: bool, parser: str, mineru_route: str, purpose: str, remote_consent: str, document_class: str, custom_endpoint: str | None) -> dict[str, Any]:
    selected_parser = (parser.strip().lower() or "auto") if use_mineru else "pypdf"
    mineru_enabled = selected_parser != "pypdf"
    versions = {}
    for name in (("pypdf", "mineru") if mineru_enabled else ("pypdf",)):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = "unavailable"
    consents = {}
    for route in (("official-agent", "custom-endpoint") if mineru_enabled else ()):
        consent = consent_for_route(project, route=route, requested=remote_consent)
        consents[route] = {"decision": consent.get("decision"), "document_classes": sorted(consent.get("document_classes") or [])}
    return {
        "use_mineru": mineru_enabled, "parser": selected_parser, "route": (mineru_route.strip().lower() or "auto") if mineru_enabled else "pypdf",
        "purpose": purpose, "document_class": document_class, "versions": versions,
        "extraction_quality_policy": EXTRACTION_QUALITY_POLICY,
        "document_identity_policy": DOCUMENT_IDENTITY_POLICY,
        "context_policy": load_context_policy(project), "anchors": _query_anchors(project), "consents": consents,
        "endpoint_identity": _content_hash([custom_endpoint or os.getenv("DRAFTPAPER_MINERU_ENDPOINT", ""), os.getenv("MINERU_AGENT_ENDPOINT", ""), os.getenv("MINERU_EXECUTABLE", "")]) if mineru_enabled else "",
    }


def _work_identity_fingerprint(
    project: Path, work_id: str, *, input_sha256: str = "", pending_item: dict[str, Any] | None = None,
) -> str | None:
    from .document_identity import reference_work_id
    from .literature_merge import normalize_reference_items
    from .literature_transactions import literature_read_lock

    with literature_read_lock(project):
        items = _load_existing_literature_items(project / "references")
        registered = registered_arxiv_work_ids(items, input_sha256)
        if registered and registered != {work_id}:
            return None
        item = next((value for value in items if str(value.get("work_id") or value.get("canonical_work_id") or reference_work_id(value)) == work_id), None)
        if item is None and pending_item is not None and pending_item.get("work_id") == work_id:
            item = pending_item
        if item is None:
            return _content_hash(None)
        normalized = normalize_reference_items([item])[0]
        identity = {"work_id": work_id, "doi": normalized.get("doi"), "title": normalized.get("title"),
                    "authors": normalized.get("authors") or []}
        expected = expected_arxiv_attachment(normalized)
        if expected is not None:
            identity["expected_arxiv_attachment"] = expected
        if normalized.get("document_version"):
            identity["document_version"] = normalized["document_version"]
        return _content_hash(identity)


def parse_literature_document(
    project: str | Path,
    input_path: str | Path,
    *,
    use_mineru: bool = True,
    timeout_seconds: int = 600,
    parser: str = "auto",
    mineru_route: str = "auto",
    purpose: str = "evidence",
    work_id: str | None = None,
    remote_consent: str = "ask_once",
    document_class: str = "unknown",
    custom_endpoint: str | None = None,
) -> dict[str, Any]:
    from .literature_material_requests import claim_material_request, finish_material_request, interrupt_material_request, material_request_guard, set_material_request_phase
    from .literature_read_policy import document_body_read_issue
    from .literature_transactions import literature_read_lock

    root = load_project(project).path
    locator = Path(input_path).expanduser().absolute()
    pending = select_pending_local_attachment(root, locator, work_id)
    if pending is not None:
        if (use_mineru and parser.strip().lower() != "pypdf") or remote_consent not in {"ask_once", "deny"}:
            raise ValueError("Pending local attachments require pypdf without remote upload")
        if purpose != "evidence":
            raise ValueError("Pending local attachments require an explicit evidence parse")
        if pending.item.get("document_version") and expected_arxiv_attachment(pending.item) is None:
            return {"status": "awaiting_document_review", "reason": "pending_local_edition_not_verifiable",
                    "work_id": work_id, "release_eligible": False}
    source = locator.resolve()
    if not source.is_file() or source.suffix.lower() != ".pdf":
        raise ValueError("parse-literature-document requires an existing PDF file.")
    input_hash = pending.source["file_id"] if pending is not None else _sha256(source)
    issue = document_body_read_issue(root, work_id=work_id, input_hash=input_hash)
    if issue is not None:
        return issue
    options: dict[str, Any] = dict(use_mineru=use_mineru, timeout_seconds=timeout_seconds, parser=parser, mineru_route=mineru_route, purpose=purpose, work_id=work_id, remote_consent=remote_consent, document_class=document_class, custom_endpoint=custom_endpoint)
    semantic_options: dict[str, Any] = {key: value for key, value in options.items() if key not in {"timeout_seconds", "work_id"}}
    request_options = _parse_request_options(root, **semantic_options)
    cached_value: dict[str, Any] = {}

    def fingerprint(resolved_work: str) -> str | None:
        return _work_identity_fingerprint(
            root, resolved_work, input_sha256=input_hash, pending_item=pending.item if pending is not None else None,
        )

    def reusable(reference: dict[str, Any], *, allow_unknown_remote: bool = False) -> bool:
        if pending is not None:
            return False
        receipt_path = root / reference.get("receipt_path", "")
        if not receipt_path.is_file() or _sha256(receipt_path) != reference.get("receipt_sha256"):
            return False
        cached = _cached_parse(root, receipt_path.parent, fingerprint=str(reference.get("request_fingerprint") or ""))
        if cached is None or cached["receipt"].get("input_sha256") != input_hash:
            return False
        resolved_work = str(cached["receipt"].get("work_id") or "")
        if document_body_read_issue(root, work_id=resolved_work, input_hash=input_hash) is not None:
            return False
        if not allow_unknown_remote and cached["receipt"].get("remote_operation_status") in {"outcome_unknown", "submitted"}:
            return False
        observed = fingerprint(resolved_work)
        if not observed or reference.get("work_binding_sha256") != observed:
            return False
        cached_value.update(cached)
        return True

    def consumer_result(result: dict[str, Any]) -> dict[str, Any]:
        resolved_work = str((result.get("receipt") or {}).get("work_id") or "")
        if work_id and resolved_work and work_id != resolved_work:
            return {"status": "identity_conflict", "reason": "cached_document_conflicts_with_expected_identity", "expected_work_id": work_id, "observed_work_id": resolved_work, "request_id": claim["request_id"], "release_eligible": False}
        return result

    claim = claim_material_request(root, key={"kind": "document_parse", "content_sha256": input_hash, "options": request_options}, lease_seconds=min(86400, max(900, timeout_seconds * 2 + 300)), reuse_validator=reusable, retry_failed=True)
    fallback_reused = claim["status"] == "outcome_unknown" and bool(claim.get("result_ref")) and reusable(claim["result_ref"], allow_unknown_remote=True)
    if claim["status"] == "available" or fallback_reused:
        cached_value.pop("normalized", None)
        cached_value.pop("passages", None)
        result = {**cached_value, "request_id": claim["request_id"]}
        if fallback_reused:
            result.update(request_status="outcome_unknown", release_eligible=False)
        return consumer_result(result)
    if claim["status"] != "claimed":
        return {**claim, "release_eligible": False}
    bindings = {work_id: fingerprint(work_id)} if work_id else {}

    def observe_identity(resolved_work: str) -> None:
        observed = fingerprint(resolved_work)
        if not observed or bindings.setdefault(resolved_work, observed) != observed:
            raise ValueError("Stale work identity before parse execution")

    @contextmanager
    def commit_guard(resolved_work: str) -> Iterator[None]:
        with literature_read_lock(root):
            with material_request_guard(root, claim):
                if pending is not None and select_pending_local_attachment(root, locator, work_id) != pending:
                    raise ValueError("Pending local attachment changed before parse binding")
                current_hash = pending.verify_bytes() if pending is not None else _sha256(source)
                if current_hash != input_hash or _parse_request_options(root, **semantic_options) != request_options:
                    raise ValueError("Stale parse input or parser policy changed before binding")
                observed = fingerprint(resolved_work)
                if not observed or bindings.get(resolved_work) != observed:
                    raise ValueError("Stale work identity changed before parse binding")
                if document_body_read_issue(root, work_id=resolved_work, input_hash=input_hash) is not None:
                    raise ValueError("Document body access changed before parse binding")
                yield

    try:
        set_material_request_phase(root, claim, phase="executing")
        with (nullcontext(source) if pending is not None else _verified_parse_input(source, input_hash)) as parse_input:
            result = _parse_literature_document(root, parse_input, **options, _input_sha256=input_hash, _attempt_id=claim["owner_token"], _commit_guard=commit_guard, _observe_identity=observe_identity, _phase=lambda phase: set_material_request_phase(root, claim, phase=phase), _pending=pending)
        if result.get("receipt_path"):
            reference = {"receipt_path": result["receipt_path"], "receipt_sha256": _sha256(root / result["receipt_path"]), "request_fingerprint": result["receipt"]["request_fingerprint"], "work_binding_sha256": bindings[str(result["receipt"]["work_id"])]}
            request_status = "outcome_unknown" if result["receipt"].get("remote_operation_status") in {"outcome_unknown", "submitted"} else "available"
            finish_material_request(root, claim, status=request_status, result_ref=reference)
            if request_status == "outcome_unknown":
                result.update(request_status=request_status, release_eligible=False)
        else:
            finish_material_request(root, claim, status="failed" if work_id and result.get("status") == "identity_conflict" else "awaiting_user")
        return consumer_result({**result, "request_id": claim["request_id"]})
    except BaseException:
        interrupt_material_request(root, claim)
        raise


def _parse_literature_document(
    project: str | Path,
    input_path: str | Path,
    *,
    use_mineru: bool = True,
    timeout_seconds: int = 600,
    parser: str = "auto",
    mineru_route: str = "auto",
    purpose: str = "evidence",
    work_id: str | None = None,
    remote_consent: str = "ask_once",
    document_class: str = "unknown",
    custom_endpoint: str | None = None,
    _input_sha256: str,
    _attempt_id: str,
    _commit_guard: Callable[[str], ContextManager[None]],
    _observe_identity: Callable[[str], None],
    _phase: Callable[[str], None],
    _pending: PendingLocalAttachment | None = None,
) -> dict[str, Any]:
    state = load_project(project)
    source = Path(input_path).expanduser().resolve()
    if not source.is_file() or source.suffix.lower() != ".pdf":
        raise ValueError("parse-literature-document requires an existing PDF file.")
    input_hash = _input_sha256
    doc_id = f"sha256:{input_hash}"
    from .literature_read_policy import document_body_read_issue

    access_issue = document_body_read_issue(state.path, work_id=work_id, input_hash=input_hash)
    if access_issue is not None:
        return access_issue
    output_root = state.path / "references" / "document_parses" / input_hash[:16]
    output_root.mkdir(parents=True, exist_ok=True)
    ensure_context_policy(state.path)
    if _pending is not None:
        if select_pending_local_attachment(state.path, source, work_id) != _pending:
            raise ValueError("Pending local attachment changed before document extraction")
        with _pending.reviewed_pdf() as snapshot:
            pages = extract_pypdf_pages(snapshot)
        quick_text = "\n\n".join(str(page.get("text") or "") for page in pages[:8])[:16000]
    else:
        pages = extract_pypdf_pages(source)
        quick_text = _extract_pdf_text_from_path(str(source), max_pages=8, max_chars=16000)
    if not pages and quick_text:
        pages = [{"page": 1, "text": quick_text, "char_count": len(quick_text)}]
    quality = assess_extraction_quality(pages, purpose=purpose)
    identity = resolve_work_identity(
        state.path, str(pages[0].get("text") or "") if pages else quick_text, input_document_id=doc_id,
        explicit_work_id=work_id, pending_work=_pending.item if _pending is not None else None,
    )
    if (identity["status"] == "identity_conflict" or
            identity["status"] == "identity_pending" and (_pending is not None or identity["reason"] in ARXIV_VERSION_REVIEW_ISSUES)):
        diagnostic = {"document_id": doc_id, "identity": identity, "remote_upload": False}
        diagnostic_key = _content_hash(diagnostic)[:24]
        quarantine_path = state.path / "references/quarantine/document_identity" / (diagnostic_key + ".json")
        _write_json(quarantine_path, diagnostic)
        return {"status": identity["status"], "receipt": {"input_sha256": input_hash, "identity_status": identity["status"],
                "identity_reason": identity["reason"], "remote_upload": False},
                "diagnostic": quarantine_path.relative_to(state.path).as_posix()}
    access_issue = document_body_read_issue(state.path, work_id=identity["work_id"], input_hash=input_hash)
    if access_issue is not None:
        return access_issue
    if _pending is not None:
        if quality.get("status") != "passed":
            return {"status": "awaiting_document_review", "reason": "pending_local_quality_insufficient",
                    "work_id": work_id, "release_eligible": False}
    _observe_identity(identity["work_id"])
    receipt: dict[str, Any] = {
        "schema_version": "dpl.document_parse_receipt.v2",
        "input_sha256": input_hash,
        "input_name": source.name,
        "source_locator": "external_local_file",
        "document_id": doc_id,
        "work_id": identity["work_id"],
        "identity_status": identity["status"],
        "identity_confidence": identity["confidence"],
        "identity_reason": identity["reason"],
        "status": "metadata_only",
        "parser": "none",
        "parser_version": "",
        "route": "pypdf",
        "purpose": purpose,
        "quality": quality,
        "bibliography_auto_citation": False,
        "remote_upload": False,
    }
    if identity.get("arxiv_attachment_identity"):
        receipt["arxiv_attachment_identity"] = identity["arxiv_attachment_identity"]
    normalized: dict[str, Any]
    route_report: dict[str, Any] = {"status": "not_attempted", "reason_codes": []}
    parsed_output: Path | None = None
    selected_parser = parser.lower().strip() or "auto"
    route = mineru_route.lower().strip() or "auto"
    if not use_mineru:
        selected_parser = "pypdf"
    should_upgrade = selected_parser == "mineru" or selected_parser == "auto" and quality.get("status") != "passed"
    effective_route = "pypdf"
    if should_upgrade and selected_parser != "pypdf":
        effective_route = route
        if effective_route == "auto":
            if custom_endpoint or os.getenv("DRAFTPAPER_MINERU_ENDPOINT", "").strip():
                effective_route = "custom-endpoint"
            elif os.getenv("MINERU_EXECUTABLE", "").strip() and shutil.which(os.getenv("MINERU_EXECUTABLE", "").strip()):
                effective_route = "local"
            else:
                effective_route = "official-agent"
    endpoint_for_fingerprint = custom_endpoint or os.getenv("DRAFTPAPER_MINERU_ENDPOINT", "").strip() if effective_route == "custom-endpoint" else os.getenv("MINERU_AGENT_ENDPOINT", "") if effective_route == "official-agent" else ""
    try:
        pypdf_version = version("pypdf")
    except PackageNotFoundError:
        pypdf_version = "unavailable"
    try:
        mineru_version = version("mineru") if effective_route == "local" else "connector-v1"
    except PackageNotFoundError:
        mineru_version = "unavailable"
    parser_config = {"context_policy": load_context_policy(state.path), "pypdf_version": pypdf_version, "passage_selection_anchors": _query_anchors(state.path), "extraction_quality_policy": EXTRACTION_QUALITY_POLICY, "document_identity_policy": DOCUMENT_IDENTITY_POLICY,
                     "pending_local_material_policy": "bounded_abstract_or_body_v1"}
    if receipt.get("arxiv_attachment_identity"):
        parser_config["arxiv_attachment_identity"] = receipt["arxiv_attachment_identity"]
    if effective_route in {"official-agent", "custom-endpoint"}:
        effective_consent = consent_for_route(state.path, route=effective_route, requested=remote_consent)
        parser_config["remote_policy"] = {
            "decision": effective_consent.get("decision", "ask_once"),
            "service": effective_route,
            "document_classes": sorted(effective_consent.get("document_classes") or []),
        }
    request_fingerprint = _request_fingerprint(
        input_hash,
        parser="mineru" if should_upgrade and selected_parser != "pypdf" else "pypdf",
        route=effective_route,
        purpose=purpose,
        endpoint=endpoint_for_fingerprint,
        document_class=document_class,
        parser_version=mineru_version if should_upgrade and selected_parser != "pypdf" else pypdf_version,
        parser_config=parser_config,
    )
    output_root = output_root / request_fingerprint[:20]
    output_root.mkdir(parents=True, exist_ok=True)
    receipt["parser_config"] = parser_config
    receipt["normalized_output"] = (output_root / "normalized_document.json").relative_to(state.path).as_posix()
    receipt["passages_output"] = (output_root / "evidence_passages.jsonl").relative_to(state.path).as_posix()
    cached = _cached_parse(state.path, output_root, fingerprint=request_fingerprint)
    if cached is not None and (_pending is not None or cached["receipt"].get("work_id") != identity["work_id"]):
        cached = None
    if cached is not None:
        with _commit_guard(identity["work_id"]):
            cached["binding"] = bind_document_parse(
                state.path,
                receipt=cached["receipt"],
                normalized=cached["normalized"],
                passages=cached["passages"],
            )
        if cached["binding"].get("status") == "bound":
            from .literature_repository import write_literature_registry

            write_literature_registry(state.path, _load_existing_literature_items(state.path / "references"))
        _refresh_literature_index(state.path)
        cached.pop("normalized", None)
        cached.pop("passages", None)
        return cached
    # Keep full owner isolation without nesting another UUID below both hashes.
    output_root = state.path / "references/document_parses/attempts" / _attempt_id
    output_root.mkdir(parents=True, exist_ok=True)
    remote_operation_status = "not_attempted"
    remote_upload: bool | None = False
    remote_attempted = False
    if should_upgrade and selected_parser != "pypdf":
        if effective_route == "local":
            parsed_output, route_report = _local_mineru_parse(source, output_root, timeout_seconds)
        elif effective_route == "custom-endpoint":
            from .mineru_endpoint_client import parse_with_custom_endpoint

            endpoint = custom_endpoint or os.getenv("DRAFTPAPER_MINERU_ENDPOINT", "").strip()
            consent = consent_for_route(state.path, route="custom-endpoint", requested=remote_consent)
            eligibility = check_remote_parse_eligibility(
                source,
                page_count=len(pages),
                document_class=document_class,
                consent=consent.get("decision", "ask_once"),
                allowed_document_classes=set(consent.get("document_classes") or []),
                max_mb=200,
                max_pages=600,
                require_known_page_count=False,
            )
            eligibility["consent_source"] = consent.get("source")
            route_report = {"status": "skipped", "reason_codes": eligibility["reason_codes"], "eligibility": eligibility}
            if endpoint and eligibility["eligible"]:
                _phase("remote_dispatched")
                remote_operation_status, remote_upload, remote_attempted = "outcome_unknown", None, True
                try:
                    remote = parse_with_custom_endpoint(source, endpoint=endpoint, timeout_seconds=timeout_seconds)
                    remote_operation_status = "completed" if remote.get("markdown") else "submitted"
                    remote_upload = True
                    route_report = {**remote, "eligibility": eligibility}
                    if remote.get("markdown"):
                        (output_root / "custom_endpoint.md").write_text(str(remote["markdown"]), encoding="utf-8")
                        parsed_output = output_root / "custom_endpoint.md"
                        route_report = {**remote, "status": "parsed", "eligibility": eligibility}
                except Exception as exc:
                    remote_operation_status = "outcome_unknown"
                    route_report = {"status": "outcome_unknown", "error_type": type(exc).__name__, "eligibility": eligibility}
                else:
                    _phase("remote_completed")
        elif effective_route == "official-agent":
            consent = consent_for_route(state.path, route="official-agent", requested=remote_consent)
            eligibility = check_remote_parse_eligibility(
                source,
                page_count=len(pages),
                document_class=document_class,
                consent=consent.get("decision", "ask_once"),
                allowed_document_classes=set(consent.get("document_classes") or []),
            )
            eligibility["consent_source"] = consent.get("source")
            route_report = {"status": "skipped", "reason_codes": eligibility["reason_codes"], "eligibility": eligibility}
            if eligibility["eligible"]:
                from .mineru_agent_client import DEFAULT_ENDPOINT, installation_device_id, parse_with_official_agent

                device_id = installation_device_id(state.path / "references" / "private" / "remote_device.json")
                _phase("remote_dispatched")
                remote_operation_status, remote_upload, remote_attempted = "outcome_unknown", None, True
                try:
                    remote = parse_with_official_agent(source, endpoint=os.getenv("MINERU_AGENT_ENDPOINT", DEFAULT_ENDPOINT), device_id=device_id, timeout_seconds=timeout_seconds)
                    remote_operation_status = "completed" if remote.get("markdown") else "submitted"
                    remote_upload = True
                    route_report = {**remote, "eligibility": eligibility}
                    if remote.get("markdown"):
                        (output_root / "official_agent.md").write_text(str(remote["markdown"]), encoding="utf-8")
                        parsed_output = output_root / "official_agent.md"
                except Exception as exc:
                    remote_operation_status = "outcome_unknown"
                    route_report = {"status": "outcome_unknown", "error_type": type(exc).__name__, "eligibility": eligibility}
                else:
                    _phase("remote_completed")
        receipt["route"] = effective_route
    if parsed_output is None and should_upgrade and selected_parser != "pypdf" and route == "auto" and os.getenv("MINERU_EXECUTABLE"):
        parsed_output, route_report = _local_mineru_parse(source, output_root, timeout_seconds)
        receipt["route"] = "local"
    if parsed_output is not None and parsed_output.is_file():
        raw_path = output_root / f"raw_{parsed_output.name}"
        if parsed_output.resolve() != raw_path.resolve():
            shutil.copy2(parsed_output, raw_path)
        normalized = load_mineru_markdown_or_json(raw_path, document_id=doc_id, work_id=identity["work_id"], parser_version=str(route_report.get("parser_version") or ""), mode=str(route_report.get("route") or receipt.get("route") or "mineru"))
        receipt.update({"status": "parsed", "parser": "mineru", "parser_version": str(route_report.get("parser_version") or ""), "output": raw_path.relative_to(state.path).as_posix(), "route_report": route_report, "remote_upload": receipt.get("route") in {"official-agent", "custom-endpoint"}, "remote_attempted": receipt.get("route") in {"official-agent", "custom-endpoint"}, "request_fingerprint": request_fingerprint})
    else:
        fallback_path = output_root / "pypdf_excerpt.txt"
        if _pending is None:
            fallback_path.write_text(quick_text or "", encoding="utf-8")
        normalized = normalize_pypdf(source, pages, document_id=doc_id, work_id=identity["work_id"], quality=quality, parser_version=pypdf_version)
        receipt.update({"status": "fallback" if should_upgrade else "parsed", "parser": "pypdf", "parser_version": pypdf_version, "output": fallback_path.relative_to(state.path).as_posix(), "text_chars": len(quick_text or ""), "route_report": route_report, "upgrade_recommended": bool(should_upgrade and not parsed_output), "request_fingerprint": request_fingerprint, "remote_attempted": receipt.get("route") in {"official-agent", "custom-endpoint"}, "remote_upload": bool(receipt.get("route") in {"official-agent", "custom-endpoint"} and route_report.get("status") in {"parsed", "submitted"})})
    receipt.update(remote_operation_status=remote_operation_status, remote_upload=remote_upload, remote_attempted=remote_attempted)
    anchors = []
    contract_path = state.path / "references" / "query_contract.json"
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8")) if contract_path.is_file() else {}
        anchors = [str(value) for value in contract.get("must_preserve_terms") or []]
    except (OSError, json.JSONDecodeError):
        contract = {}
    policy = load_context_policy(state.path)
    passages = select_evidence_passages(
        normalized,
        anchors=anchors,
        max_passages=int(policy.get("max_candidate_passages_per_work") or 12),
        max_chars=int(policy.get("max_chars_per_passage") or 1800),
    )
    selected_passages, context_manifest = select_with_budget(
        passages,
        max_passages=int(policy.get("max_context_passages_per_work") or 6),
        max_chars=int(policy.get("max_total_chars_per_work") or 9000),
        max_chars_per_passage=int(policy.get("max_chars_per_passage") or 1800),
        include_sections={str(value) for value in policy.get("include_sections") or []},
        exclude_sections={str(value) for value in policy.get("exclude_sections") or ["references"]},
    )
    if receipt["parser"] == "pypdf" and quality.get("status") != "passed":
        selected_passages = []
        context_manifest.update({"selected_passage_count": 0, "selected_chars": 0, "estimated_input_tokens": 0, "quality_gate": "low_quality"})
    context_manifest.update({"document_id": doc_id, "work_id": identity["work_id"], "parser": receipt["parser"], "route": receipt["route"]})
    pending_material = None
    if _pending is not None:
        from .literature_pdf_abstract import LOCAL_ABSTRACT_FIELDS, local_pdf_abstract_fields, without_unverified_pdf_abstract
        from .postfetch_relevance import assess_postfetch_candidate

        first_pages = [str(page.get("text") or "")[:14000] for page in pages[:2]]
        abstract_fields = local_pdf_abstract_fields(
            "\f".join(first_pages), first_page=first_pages[0] if first_pages else "",
            file_sha256=input_hash, source_id=_pending.source["source_id"],
            metadata=_pending.item, known_works=[_pending.item],
        )
        assessment_record = dict(_pending.item)
        attach_source_to_work(assessment_record, _pending.source)
        verified_abstract = ""
        if abstract_fields["work_id"] == work_id and abstract_fields.get("abstract"):
            assessment_record.update({key: value for key, value in abstract_fields.items()
                                      if key == "abstract" or key in LOCAL_ABSTRACT_FIELDS})
            if abstract_fields.get("arxiv_id"):
                assessment_record.setdefault("arxiv_id", abstract_fields["arxiv_id"])
                assessment_record.setdefault("arxiv_version", abstract_fields["arxiv_version"])
            verified_abstract = str(without_unverified_pdf_abstract(assessment_record).get("abstract") or "")
        assessment_record = without_unverified_pdf_abstract(assessment_record)
        body_passages = [
            passage for passage in selected_passages
            if passage.get("section") in {"data", "method", "methods", "result", "results", "discussion", "conclusion"}
            and len(str(passage.get("text") or "")) >= 40
        ]
        body = "\n".join(passage["text"] for passage in body_passages)
        if not assessment_record.get("abstract") and not body:
            return {"status": "awaiting_document_review", "reason": "pending_local_abstract_or_body_missing",
                    "work_id": work_id, "release_eligible": False}
        assessed = assess_postfetch_candidate({**assessment_record, "pdf_text_excerpt": body}, _pending.query_contract)
        if assessed["postfetch_state"] not in {"accepted_active", "accepted_context_only"}:
            return {"status": "awaiting_document_review", "reason": "pending_local_relevance_unverified",
                    "work_id": work_id, "release_eligible": False}
        retained_passages = [
            passage for passage in selected_passages
            if passage in body_passages or (
                passage.get("section") == "abstract" and len(text := " ".join(passage["text"].split())) >= 40
                and text in verified_abstract
            )
        ]
        context_manifest["skipped_passages"].extend(
            {"passage_id": passage["passage_id"], "reason": "unverified_local_material"}
            for passage in selected_passages if passage not in retained_passages
        )
        selected_passages = retained_passages
        if not selected_passages:
            return {"status": "awaiting_document_review", "reason": "pending_local_no_evidence_passages",
                    "work_id": work_id, "release_eligible": False}
        selected_text = " ".join(passage["text"] for passage in selected_passages)
        context_manifest.update(selected_passage_count=len(selected_passages),
                                selected_chars=sum(len(passage["text"]) for passage in selected_passages),
                                estimated_input_tokens=estimate_input_tokens(selected_text))
        fields = ("postfetch_state", "postfetch_relevance", "citation_eligibility", "candidate_state")
        # The binder registers the verified attachment after normalizing the original provider record.
        pending_record = {**_pending.item, **{key: assessed[key] for key in fields}}
        pending_material = (_pending, pending_record)
        receipt["pending_discovery_binding"] = {
            "source_id": _pending.source["source_id"],
            "candidate_sha256": _pending.source["pending_candidate_sha256"],
        }
    receipt.update(evidence_passage_count=len(selected_passages), context_manifest=context_manifest,
                   normalized_sha256=_content_hash(normalized), passages_sha256=_content_hash(selected_passages))
    with _commit_guard(identity["work_id"]):
        if pending_material is not None:
            (state.path / receipt["output"]).write_text(quick_text, encoding="utf-8")
        receipt["output_sha256"] = _sha256(state.path / receipt["output"])
        receipt_path = _write_parse_receipt(output_root, receipt)
        _write_json(output_root / "extraction_quality.json", quality)
        _write_json(output_root / "document_context_manifest.json", context_manifest)
        binding = bind_document_parse(state.path, receipt=receipt, normalized=normalized, passages=selected_passages,
                                      pending_material=pending_material)
        if binding.get("status") == "bound":
            from .literature_repository import write_literature_registry

            write_literature_registry(state.path, _load_existing_literature_items(state.path / "references"))
        cost_record = {
            "document_id": doc_id,
            "input_sha256": input_hash,
            "parser": receipt["parser"],
            "route": receipt["route"],
            "remote_upload": receipt["remote_upload"],
            "remote_attempted": receipt.get("remote_attempted", False),
            "remote_operation_status": receipt["remote_operation_status"],
            "estimated_input_tokens": context_manifest.get("estimated_input_tokens", 0),
            "selected_passage_count": context_manifest.get("selected_passage_count", 0),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        _append_project_record(state.path / "references" / "document_parse_cost_report.json", {
            "schema_version": "dpl.document_parse_cost_report.v1",
            **cost_record,
            "policy": "parser_cost_is_local_resource_or_provider_quota;_llm_tokens_only_count_downstream_context",
        })
        _refresh_literature_index(state.path)
    return {
        "status": receipt["status"],
        "project_path": str(state.path),
        "receipt": receipt,
        "receipt_path": receipt_path.relative_to(state.path).as_posix(),
        "binding": binding,
        "citation_policy": "bibliography_candidates_require_identity_and_metadata_audit",
    }
