# Copyright (c) 2026 Jinray Xie
# Contact: xiejinhui22@mails.ucas.ac.cn
# Source-available for non-commercial use only; commercial use requires written authorization.

from __future__ import annotations

import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from ._vendor.paper_fetch_skill.provenance import PAPER_FETCH_VERSION, UPSTREAM_COMMIT
from .literature_discipline_policy import ontology_snapshot
from .literature_acquisition import RETRYABLE, acquisition_failure, failure_reason, public_locator, retry_after_seconds
from .literature_fetch_policy import load_literature_fetch_policy
from .literature_fetch_requests import _binding_issue, coordinate_fulltext_fetch
from .literature_material_requests import withdraw_material_result
from .literature_identity import canonical_work_id
from .literature_relevance import apply_relevance_gate
from .literature_research_queries import METHOD, PRIMARY, needs_primary_task_material
from .paper_identity_resolution import ARXIV_ALIAS_DEFERRED, IdentityResolver, resolve_literature_identities
from .postfetch_relevance import assess_postfetch_candidates
from .project_scaffold import _write_json, utc_now
from .state_kernel import atomic_write_bytes


Runner = Callable[..., dict[str, Any]]
TARGET_CONTEXTS = {"data", "methods"}
MIN_CONTEXT_ITEMS = 5


def request_literature_fulltext(
    project: str | Path, *, work_id: str, allow_network: bool = False,
    document_class: str = "unknown", connection: dict[str, Any] | None = None,
    command: list[str] | None = None, runner: Runner | None = None, timeout: int = 90,
) -> dict[str, Any]:
    """Explicit known-work acquisition; material adoption remains a reviewed merge."""
    from .literature_fetch_requests import (
        _cached, _identity, _request_key, material_merge_context, material_proposal, pending_material_candidate,
    )
    from .literature_material_requests import material_result_guard, refresh_material_request_state
    from .literature_merge import build_literature_merge_preview
    from .literature_repository import project_registry_items, read_shared_literature_snapshot
    from .literature_transactions import literature_read_lock, literature_transaction
    from .project_state import load_project

    if type(allow_network) is not bool or type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError("Explicit network permission and a 1-600 second timeout required")
    root = load_project(project).path

    def current() -> tuple[dict[str, Any], str | None] | None:
        with literature_read_lock(root):
            if connection is None and not any(row["work_id"] == work_id for row in project_registry_items(root)):
                contract, _, _ = material_merge_context(root)
                return pending_material_candidate(root, work_id, contract)
            snapshot = read_shared_literature_snapshot(root, evidence_work_ids={work_id}, connection=connection)
            if snapshot["status"] != "available":
                raise ValueError("Core literature unavailable; migration or recovery required")
            row = next(row for row in snapshot["items"] if row["work_id"] == work_id)
            if row.get("evidence_access") in {"metadata_only", "not_requested"}:
                raise ValueError("Core literature body access restricted")
            return row, None

    selection = current()
    if selection is None:
        return {"status": "work_unavailable", "reason": "no_current_verified_material_candidate",
                "work_id": work_id, "release_eligible": False}
    item, pending_hash = selection
    if item.get("document_parses") and item.get("parser_state") not in {"low_quality", "verification_required", "read_budget_exceeded"}:
        return {"status": "existing_material", "work_id": work_id, "material_kind": "existing_parse", "receipts": item["document_parses"], "capability_assessment_required": True, "release_eligible": False}
    if _binding_issue(root, item, work_id):
        raise ValueError("Core literature body access restricted")
    contract, policy, context = material_merge_context(root)
    if runner is not None and command is None:
        base_command, extra_env, runtime_source = ["paper-fetch"], {}, "injected"
    else:
        base_command, extra_env, runtime_source = resolve_paper_fetch_command(command)
    runtime = {"source": runtime_source, "command": base_command, "version": PAPER_FETCH_VERSION, "upstream_commit": UPSTREAM_COMMIT}
    decision = {"fetch": True, "query": _target_text(item), "work_id": work_id, "candidate_id": work_id}
    key = _request_key(item, decision, runtime)
    request_id = hashlib.sha256(json.dumps(key, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    observed = refresh_material_request_state(root, request_id=request_id)
    result_ref = observed.get("result_ref") or {}
    if observed["status"] in {"outcome_unknown", "awaiting_user", "failed"} or observed["status"] == "pending" and not observed.get("expired_before_dispatch"):
        status = "awaiting_review" if observed["status"] == "awaiting_user" else observed["status"]
        return {"status": status, "request_id": request_id, "work_id": work_id, "result_ref": result_ref, "release_eligible": False}
    if observed["status"] != "available":
        if not allow_network or document_class != "published-public":
            return {"status": "awaiting_permission", "reason": "expired_before_dispatch" if observed.get("expired_before_dispatch") else "explicit_network_permission_required", "work_id": work_id, "request_id": request_id, "release_eligible": False}
        if policy["mode"] in {"off", "resolve_only", "local_only"}:
            return {"status": "awaiting_permission", "reason": "fetch_policy_disallows_network", "work_id": work_id, "request_id": request_id, "release_eligible": False}
        if not base_command:
            return {"status": "provider_unavailable", "work_id": work_id, "request_id": request_id, "release_eligible": False}
        (root / "references/fulltext").mkdir(parents=True, exist_ok=True)
        manifest: dict[str, Any] = {"failures": [], "outputs": [], "success_count": 0, "policy_hash": policy["policy_hash"]}
        run = runner or _default_runner

        def execute(owned: list[tuple[int, dict[str, Any]]], guarded_run: Runner) -> list[dict[str, Any]]:
            return _execute_claimed_fetches(root, [item], owned, policy, base_command=base_command, extra_env=extra_env, run=guarded_run, timeout=timeout, manifest=manifest)

        values = coordinate_fulltext_fetch(root, [item], [(0, decision)], runtime=runtime, timeout=timeout, manifest=manifest, run=run, execute=execute)
        public = next((row for row in manifest["requests"] if row["request_id"] == request_id), {})
        result_ref = public.get("result_ref") or {}
        if not values[0].get("paper_fetch_output_sha256") or not result_ref:
            status = "awaiting_review" if public.get("status") == "awaiting_user" else public.get("status") or manifest["status"]
            return {"status": status, "request_id": request_id, "work_id": work_id, "failures": manifest["failures"], "release_eligible": False}
    # Downloads run outside the writer transaction. Re-read the target before
    # preparing a field-limited proposal, retaining any intervening author edits.
    with literature_read_lock(root), material_result_guard(root, request_id=request_id, result_ref=result_ref), literature_transaction(root):
        selection = current()
        if selection is None:
            raise ValueError("Material request candidate changed; review the current discovery result")
        latest, latest_pending_hash = selection
        if _binding_issue(root, latest, work_id):
            raise ValueError("Core literature body permission changed")
        _, _, latest_context = material_merge_context(root)
        if (latest_pending_hash != pending_hash or _identity(latest) != _identity(item)
                or latest.get("document_version") != item.get("document_version") or latest_context != context):
            raise ValueError("Material request input changed; review a new proposal")
        canonical = latest if pending_hash else next(row for row in project_registry_items(root) if row["work_id"] == work_id)
        receipt, _, payload = _cached(root, result_ref, work_id, request_id)
        incoming, assessment = material_proposal(root, canonical, receipt, payload, contract, pending=pending_hash is not None)
        if incoming is None:
            withdraw_material_result(root, request_id=request_id, receipt_sha256=result_ref["receipt_sha256"])
            return {"status": "awaiting_review", "request_id": request_id, "work_id": work_id, "assessment": assessment, "release_eligible": False}
        binding = {"request_id": request_id, "work_id": work_id, "result_ref": result_ref, "input_identity": _identity(latest), "document_version": latest.get("document_version"), **context}
        if pending_hash:
            binding["pending_candidate_sha256"] = pending_hash
        preview = build_literature_merge_preview(root, incoming=[incoming], source_report={"material_request_binding": binding})
    return {"status": "awaiting_binding", "work_id": work_id, "request_id": request_id, "result_ref": result_ref, "merge_preview": preview, "assessment": assessment, "release_eligible": False}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _vendored_source() -> Path | None:
    packaged = Path(__file__).resolve().parent / "_vendor" / "paper_fetch_skill"
    if (packaged / "paper_fetch" / "cli.py").exists():
        return packaged
    source_tree = _repo_root() / "third_party" / "paper-fetch-skill" / "src"
    return source_tree if source_tree.exists() else None


def resolve_paper_fetch_command(command: list[str] | None = None) -> tuple[list[str] | None, dict[str, str], str]:
    env: dict[str, str] = {}
    if command:
        executable = command[0]
        if Path(executable).exists() or shutil.which(executable):
            return command, env, "explicit"
        return None, env, "explicit_missing"
    path_command = shutil.which("paper-fetch")
    if path_command:
        return [path_command], env, "path"
    source = _vendored_source()
    if source:
        env["PYTHONPATH"] = str(source)
        return [sys.executable, "-m", "paper_fetch.cli"], env, "vendored"
    return None, env, "missing"


def _default_runner(command: list[str], *, cwd: Path, env: dict[str, str], timeout: int) -> dict[str, Any]:
    completed = subprocess.run(
        command,
        cwd=cwd,
        env={**os.environ, **env},
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return {
        "returncode": completed.returncode,
        "stdout": completed.stdout[-4000:],
        "stderr": completed.stderr[-4000:],
    }


def _target_text(item: dict[str, Any]) -> str:
    return str(item.get("doi") or item.get("url") or item.get("title") or "").strip()


def _has_readable_text(item: dict[str, Any]) -> bool:
    return bool(str(item.get("abstract") or item.get("pdf_text_excerpt") or "").strip())


def _context_counts(items: list[dict[str, Any]]) -> dict[str, int]:
    counts = {context: 0 for context in TARGET_CONTEXTS}
    for item in items:
        context = str(item.get("search_context") or "").lower()
        if context in counts and _has_readable_text(item):
            counts[context] += 1
    return counts


def _select_targets(items: list[dict[str, Any]], *, min_per_context: int) -> list[tuple[int, dict[str, Any]]]:
    counts = _context_counts(items)
    targets = []
    for index, item in enumerate(items):
        context = str(item.get("search_context") or "").lower()
        if context not in TARGET_CONTEXTS or counts[context] >= min_per_context or _has_readable_text(item):
            continue
        if not _target_text(item):
            continue
        targets.append((index, item))
        counts[context] += 1
    return targets


def _safe_stem(text: str, fallback: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "_", text or "").strip("_").lower()
    return (stem[:48].strip("_") or fallback)


def _extract_metadata(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    article = payload.get("article")
    if not isinstance(article, dict):
        article = payload
    metadata = article.get("metadata") if isinstance(article.get("metadata"), dict) else {}
    return metadata if isinstance(metadata, dict) else {}


def _extract_markdown(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    markdown = payload.get("markdown")
    if isinstance(markdown, str):
        return markdown
    article = payload.get("article")
    if isinstance(article, dict):
        sections = article.get("sections")
        if isinstance(sections, list):
            parts = []
            for section in sections:
                if isinstance(section, dict):
                    parts.append(str(section.get("text") or section.get("content") or ""))
            return "\n\n".join(part for part in parts if part)
    return ""


def _apply_payload(item: dict[str, Any], payload_path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(payload_path.read_text(encoding="utf-8-sig"))
    except Exception:
        return item
    enriched = _apply_payload_value(item, payload)
    enriched["paper_fetch_markdown_path"] = str(payload_path)
    return enriched


def _apply_payload_value(item: dict[str, Any], payload: Any) -> dict[str, Any]:
    metadata = _extract_metadata(payload)
    markdown = _extract_markdown(payload)
    abstract = str(metadata.get("abstract") or "").strip()
    enriched = dict(item)
    enriched["paper_fetch_resolved_metadata"] = {
        key: metadata.get(key)
        for key in ("doi", "title", "authors", "year", "journal", "publication", "landing_page_url")
        if metadata.get(key)
    }
    if metadata.get("title") and not enriched.get("title"):
        enriched["title"] = metadata.get("title")
    if metadata.get("doi") and not enriched.get("doi"):
        enriched["doi"] = metadata.get("doi")
    if metadata.get("year") and not enriched.get("year"):
        enriched["year"] = str(metadata.get("year"))
    if abstract:
        enriched["abstract"] = abstract
    if markdown:
        enriched["pdf_text_excerpt"] = re.sub(r"\s+", " ", markdown).strip()[:5000]
    enriched["paper_fetch_status"] = "enriched" if (abstract or markdown) else "metadata_only"
    return enriched


def _legacy_enrich_with_paper_fetch(
    project: str | Path,
    items: list[dict[str, Any]],
    *,
    min_per_context: int = MIN_CONTEXT_ITEMS,
    command: list[str] | None = None,
    runner: Runner | None = None,
    timeout: int = 90,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    project_path = Path(project).resolve()
    targets = _select_targets(items, min_per_context=min_per_context)
    selected = dict(targets)
    decisions = [
        {"fetch": index in selected, "query": _target_text(item), "work_id": canonical_work_id(item), "candidate_id": ""}
        for index, item in enumerate(items)
    ]
    enriched, manifest = _execute_fetch_decisions(project_path, items, decisions, {}, command=command, runner=runner, timeout=timeout)
    manifest["outputs"] = [entry["path"] for entry in manifest["outputs"]]
    _write_json(project_path / "references/paper_fetch_manifest.json", manifest)
    return enriched, manifest


def _canonical_hash(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def _load_json_object(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _scope_screening(
    queries: list[dict[str, Any]], observations: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    fields = ("observations", "accepted", "review_required", "rejected")
    groups = {purpose: dict.fromkeys(fields, 0) for purpose in (PRIMARY, METHOD)}
    by_query = {
        row["query_id"]: {
            "query_id": row["query_id"], "purpose": row["purpose"], **dict.fromkeys(fields, 0),
            "reason_counts": {}, "missing_anchor_counts": {},
        }
        for row in queries
    }
    for observed in observations:
        for query_id, check in observed["query_checks"].items():
            row = by_query[query_id]
            gate_state = observed["gate_state"]
            if check["status"] == "mismatch" or gate_state == "rejected":
                outcome = "rejected"
            elif check["status"] == "pending_material" or gate_state == "review_required":
                outcome = "review_required"
            else:
                outcome = "accepted"
            row["observations"] += 1
            row[outcome] += 1
            if outcome != "accepted":
                reasons = [check["reason"]] if check["status"] != "matched" else observed["gate_reasons"]
                for code in dict.fromkeys(reasons):
                    row["reason_counts"][code] = row["reason_counts"].get(code, 0) + 1
                for index in check["missing_anchor_groups"]:
                    key = str(index)
                    row["missing_anchor_counts"][key] = row["missing_anchor_counts"].get(key, 0) + 1
    for row in by_query.values():
        for field in fields:
            groups[row["purpose"]][field] += row[field]
    if not observations:
        status = "no_scoped_observations"
    elif any(row["purpose"] == PRIMARY for row in queries) and not groups[PRIMARY]["accepted"]:
        status = "primary_not_screened_in"
    elif not any(group["accepted"] for group in groups.values()):
        status = "no_candidates_screened_in"
    else:
        status = "candidates_screened_in"
    return {"stage": "prefetch", "status": status, **groups}, list(by_query.values())


def _write_prefetch_outputs(
    references_dir: Path,
    shortlist: list[dict[str, Any]],
    rejected: list[dict[str, Any]],
    contract: dict[str, Any],
    scope_observations: list[dict[str, Any]],
) -> dict[str, Any]:
    candidate_set_hash = _canonical_hash([*shortlist, *rejected])
    report = {
        "schema_version": "dpl.prefetch_relevance_assessment.v1",
        "status": "completed",
        "candidate_count": len(shortlist) + len(rejected),
        "shortlist_count": len(shortlist),
        "rejected_count": len(rejected),
        "accepted_count": sum(item.get("gate_state") == "accepted" for item in shortlist),
        "review_required_count": sum(item.get("gate_state") == "review_required" for item in shortlist),
        "candidate_set_hash": candidate_set_hash,
        "query_contract_hash": _canonical_hash(contract),
        "generated_at": utc_now(),
        "shortlist": [
            {
                "title": item.get("title"),
                "doi": item.get("doi"),
                "candidate_state": item.get("candidate_state"),
                "gate_state": item.get("gate_state"),
                "topic_relevance_score": item.get("topic_relevance_score"),
                "discipline_match_score": item.get("discipline_match_score"),
                "review_codes": item.get("review_codes") or [],
            }
            for item in shortlist
        ],
        "rejections": [
            {
                "title": item.get("title"),
                "doi": item.get("doi"),
                "rejection_codes": item.get("rejection_codes") or [],
                "topic_relevance_score": item.get("topic_relevance_score"),
                "discipline_match_score": item.get("discipline_match_score"),
            }
            for item in rejected
        ],
    }
    if queries := contract.get("research_queries"):
        report["research_scope_screening"], report["research_scope_queries"] = _scope_screening(queries, scope_observations)
    _write_json(references_dir / "prefetch_relevance_report.json", report)
    (references_dir / "prefetch_literature_candidates.jsonl").write_text(
        "\n".join(json.dumps(item, ensure_ascii=False, sort_keys=True) for item in shortlist) + ("\n" if shortlist else ""),
        encoding="utf-8",
    )
    ontology = ontology_snapshot()
    ontology["ontology_hash"] = _canonical_hash(ontology)
    ontology["generated_at"] = utc_now()
    _write_json(references_dir / "discipline_ontology_snapshot.json", ontology)
    _write_json(
        references_dir / "discipline_conflict_matrix.json",
        {
            "schema_version": "dpl.discipline_conflict_matrix.v1",
            "policy": "symmetric_parent_overlap_or_explicit_cross_discipline_role",
            "symmetric": True,
            "unknown_state": "review_required",
            "hard_conflict": "disjoint_known_disciplines_without_an_explicit_cross_discipline_role",
            "allowed_roles": ["method_transfer", "comparison", "general_methodology", "statistical_method"],
            "ontology_schema": "dpl.literature_discipline_ontology.v1",
            "ontology_hash": ontology["ontology_hash"],
            "generated_at": utc_now(),
        },
    )
    return report


def _build_fetch_decisions(
    items: list[dict[str, Any]],
    policy: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    decisions: list[dict[str, Any]] = []
    mode = str(policy.get("mode") or "resolve_then_fetch_on_demand")
    remaining = int(policy.get("max_fulltext_candidates") or 0)
    for index, item in enumerate(items):
        identity_status = str(item.get("identity_resolution_status") or "unresolved")
        has_text = _has_readable_text(item)
        has_local_parse = bool(item.get("document_parses") or item.get("local_attachment_path"))
        declared_need = bool(item.get("requires_fulltext") or item.get("evidence_required") or item.get("citation_intent"))
        fetch = False
        reason = "not_required"
        if item.get("paper_fetch_cache_hit"):
            reason = "verified_fulltext_cache_hit"
        elif mode in {"off", "resolve_only", "local_only"}:
            reason = f"policy_{mode}"
        elif identity_status not in {"resolved_exact", "resolved_probable"}:
            reason = f"identity_{identity_status}"
        elif has_local_parse:
            reason = "local_evidence_available"
        elif mode == "fulltext_eager":
            fetch = True
            reason = "policy_fulltext_eager"
        elif needs_primary_task_material(item):
            fetch = declared_need
            reason = "declared_evidence_requirement" if fetch else "primary_task_evidence_required"
        elif not has_text:
            fetch = True
            reason = "missing_readable_abstract_or_text"
        elif declared_need:
            fetch = True
            reason = "declared_evidence_requirement"
        elif item.get("gate_state") == "review_required" and not item.get("pdf_text_excerpt"):
            fetch = True
            reason = "fulltext_can_resolve_prefetch_review"
        if fetch and remaining <= 0:
            fetch = False
            reason = "fulltext_candidate_limit_exceeded"
        elif fetch:
            remaining -= 1
        base = {
            "index": index,
            "candidate_id": str((item.get("identity_resolution_receipt") or {}).get("candidate_id") or ""),
            "work_id": str(item.get("resolved_work_id") or item.get("work_id") or ""),
            "query": _target_text(item),
            "fetch": fetch,
            "reason": reason,
            "identity_status": identity_status,
            "asset_profile": "none",
            "policy_hash": policy.get("policy_hash"),
        }
        base["decision_hash"] = _canonical_hash(base)
        decisions.append(base)
    packet_hash = _canonical_hash(decisions)
    return decisions, packet_hash


def _reuse_cached_fetches(project_path: Path, items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    from .literature_transactions import literature_read_lock

    with literature_read_lock(project_path):
        return _reuse_cached_fetches_locked(project_path, items)


def _reuse_cached_fetches_locked(project_path: Path, items: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    references_dir = project_path / "references"
    manifest = _load_json_object(references_dir / "paper_fetch_manifest.json")
    # New material results are resolved by their complete intent/runtime key,
    # never by whichever work entries happen to be in the latest projection.
    if "requests" in manifest:
        return items, []
    cached_by_work: dict[str, dict[str, Any]] = {}
    for output in manifest.get("outputs") or []:
        if not isinstance(output, dict):
            continue
        work_id = str(output.get("work_id") or "")
        if work_id and output.get("path") and output.get("sha256"):
            cached_by_work[work_id] = output
    fulltext_root = (references_dir / "fulltext").resolve()
    enriched = list(items)
    reused: list[dict[str, Any]] = []
    for index, item in enumerate(enriched):
        receipt = item.get("identity_resolution_receipt")
        if isinstance(receipt, dict) and ARXIV_ALIAS_DEFERRED in (receipt.get("reason_codes") or []):
            continue
        work_id = str(item.get("resolved_work_id") or item.get("work_id") or canonical_work_id(item))
        cached = cached_by_work.get(work_id)
        if not cached:
            continue
        if item.get("document_version"):
            continue
        if _binding_issue(project_path.resolve(), item, work_id):
            continue
        path = Path(str(cached.get("path") or ""))
        if not path.is_absolute():
            path = project_path / path
        if not path.is_file() or fulltext_root not in path.resolve().parents:
            continue
        if _file_sha256(path) != cached.get("sha256"):
            continue
        if _validate_fetch_output(path, fulltext_root):
            continue
        enriched[index] = _apply_fetched_payload(item, path, project_path)
        enriched[index]["paper_fetch_cache_hit"] = True
        enriched[index]["paper_fetch_status"] = "cached"
        reused.append(
            {
                "candidate_id": str((item.get("identity_resolution_receipt") or {}).get("candidate_id") or ""),
                "work_id": work_id,
                "path": enriched[index]["paper_fetch_markdown_path"],
                "sha256": enriched[index]["paper_fetch_output_sha256"],
            }
        )
    return enriched, reused


def _apply_fetched_payload(item: dict[str, Any], output_path: Path, project_path: Path) -> dict[str, Any]:
    enriched = _apply_payload(item, output_path)
    try:
        relative = output_path.resolve().relative_to(project_path.resolve()).as_posix()
    except ValueError:
        relative = str(output_path)
    enriched["paper_fetch_markdown_path"] = relative
    enriched["paper_fetch_output_sha256"] = _file_sha256(output_path)
    return enriched


def _validate_fetch_output(output_path: Path, fulltext_dir: Path) -> str | None:
    if not output_path.is_file() or not output_path.resolve().is_relative_to(fulltext_dir.resolve()):
        return "invalid_content"
    if output_path.stat().st_size > 32_000_000:
        return "invalid_content"
    try:
        payload = json.loads(output_path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return "invalid_content"
    if not isinstance(payload, dict):
        return "invalid_content"
    markdown = _extract_markdown(payload).strip()
    from .literature_acquisition import article_text_failure

    return article_text_failure(markdown)


def _fetch_with_retries(
    run: Runner, command: list[str], *, project_path: Path, extra_env: dict[str, str], timeout: int, max_attempts: int = 3, output_path: Path | None = None,
) -> tuple[dict[str, Any] | BaseException, int]:
    deadline = time.monotonic() + max(1, timeout)
    for attempt in range(1, max_attempts + 1):
        if output_path is not None:
            output_path.unlink(missing_ok=True)
        remaining = max(1, int(deadline - time.monotonic()))
        try:
            result: dict[str, Any] | BaseException = run(command, cwd=project_path, env=extra_env, timeout=remaining)
        except Exception as exc:
            result = exc
        if isinstance(result, dict) and int(result.get("returncode") or 0) == 0 and int(result.get("http_status") or 200) < 400:
            return result, attempt
        reason = failure_reason(result)
        wait = retry_after_seconds(result)
        if attempt == max_attempts or reason not in RETRYABLE or time.monotonic() + wait >= deadline:
            return result, attempt
        if wait:
            time.sleep(wait)
    raise AssertionError("bounded fetch retry loop did not return")


def _execute_batch_fetch(
    project_path: Path,
    items: list[dict[str, Any]],
    targets: list[tuple[int, dict[str, Any]]],
    *,
    base_command: list[str],
    extra_env: dict[str, str],
    run: Runner,
    timeout: int,
    concurrency: int,
    manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    references_dir = project_path / "references"
    fulltext_dir = references_dir / "fulltext"
    job_id = uuid4().hex
    query_file = references_dir / f".fetch-queries-{job_id}.txt"
    batch_results = references_dir / f".fetch-batch-{job_id}.jsonl"
    staging_dir = fulltext_dir / f".fetch-batch-{job_id}"
    staging_dir.mkdir()
    query_file.write_text("\n".join(decision["query"] for _, decision in targets) + "\n", encoding="utf-8")
    command = [
        *base_command,
        "--query-file",
        str(query_file),
        "--format",
        "both",
        "--output-dir",
        str(staging_dir),
        "--batch-results",
        str(batch_results),
        "--batch-concurrency",
        str(concurrency),
        "--asset-profile",
        "none",
        "--artifact-mode",
        "markdown-assets",
        "--no-download",
    ]
    try:
        result = run(command, cwd=project_path, env=extra_env, timeout=min(600, max(timeout, timeout * len(targets))))
    except Exception as exc:
        batch_results.unlink(missing_ok=True)
        for item_index, decision in targets:
            manifest["failures"].append(acquisition_failure(items[item_index], decision, reason=failure_reason(exc), attempts=1, retry_after=retry_after_seconds(exc)))
        return items
    finally:
        # Query files may contain temporary signed URLs; only keep public
        # locators once the child has consumed the request.
        query_file.unlink(missing_ok=True)
        atomic_write_bytes(references_dir / "paper_fetch_queries.txt", ("\n".join(public_locator(decision["query"]) for _, decision in targets) + "\n").encode("utf-8"))
        try:
            staging_dir.rmdir()
        except OSError:
            pass
    manifest["batch_mode"] = True
    manifest["batch_returncode"] = result.get("returncode")
    rows: list[dict[str, Any]] = []
    try:
        if batch_results.is_file():
            for line in batch_results.read_text(encoding="utf-8-sig").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    finally:
        batch_results.unlink(missing_ok=True)
    atomic_write_bytes(references_dir / "paper_fetch_batch_results.jsonl", "\n".join(json.dumps({"index": row.get("index"), "status": row.get("status"), "reason": None if row.get("status") == "ok" else failure_reason(row)}) for row in rows).encode("utf-8"))
    by_index = {int(row.get("index") or 0): row for row in rows}
    enriched = list(items)
    for batch_index, (item_index, decision) in enumerate(targets, start=1):
        row = by_index.get(batch_index, {})
        output_value = str(row.get("output_path") or "")
        output_path = Path(output_value) if output_value else Path()
        if output_value and not output_path.is_absolute():
            output_path = project_path / output_path
        if row.get("status") != "ok" or not output_value or not output_path.is_file():
            manifest["failures"].append(
                acquisition_failure(items[item_index], decision, reason=failure_reason(row or result), attempts=1, retry_after=retry_after_seconds(row or result))
            )
            continue
        invalid_reason = _validate_fetch_output(output_path, fulltext_dir)
        if invalid_reason:
            manifest["failures"].append(acquisition_failure(items[item_index], decision, reason=invalid_reason, attempts=1))
            continue
        enriched[item_index] = _apply_fetched_payload(enriched[item_index], output_path, project_path)
        manifest["success_count"] += 1
        manifest["outputs"].append(
            {
                "candidate_id": decision["candidate_id"],
                "work_id": decision["work_id"],
                "path": enriched[item_index]["paper_fetch_markdown_path"],
                "sha256": enriched[item_index]["paper_fetch_output_sha256"],
                "attempts": 1,
            }
        )
    return enriched


def _execute_sequential_fetch(
    project_path: Path,
    items: list[dict[str, Any]],
    targets: list[tuple[int, dict[str, Any]]],
    *,
    base_command: list[str],
    extra_env: dict[str, str],
    run: Runner,
    timeout: int,
    manifest: dict[str, Any],
    prior_attempts: int = 0,
) -> list[dict[str, Any]]:
    fulltext_dir = project_path / "references" / "fulltext"
    enriched = list(items)
    for item_index, decision in targets:
        item = enriched[item_index]
        output_path = fulltext_dir / f".fetch-result-{uuid4().hex}.json"
        staging_path = fulltext_dir / f".fetch-{uuid4().hex}.json"
        command = [
            *base_command,
            "--query",
            decision["query"],
            "--format",
            "both",
            "--output",
            str(staging_path),
            "--output-dir",
            str(fulltext_dir),
            "--asset-profile",
            "none",
            "--artifact-mode",
            "markdown-assets",
            "--no-download",
        ]
        try:
            result, attempts = _fetch_with_retries(run, command, project_path=project_path, extra_env=extra_env, timeout=timeout, max_attempts=3 - prior_attempts, output_path=staging_path)
            attempts += prior_attempts
            if isinstance(result, BaseException) or int(result.get("returncode") or 0) != 0 or int(result.get("http_status") or 200) >= 400:
                manifest["failures"].append(acquisition_failure(item, decision, reason=failure_reason(result), attempts=attempts, retry_after=retry_after_seconds(result)))
                continue
            invalid_reason = _validate_fetch_output(staging_path, fulltext_dir)
            if invalid_reason:
                manifest["failures"].append(acquisition_failure(item, decision, reason=invalid_reason, attempts=attempts))
                continue
            staging_path.replace(output_path)
        finally:
            staging_path.unlink(missing_ok=True)
        enriched[item_index] = _apply_fetched_payload(item, output_path, project_path)
        manifest["success_count"] += 1
        manifest["outputs"].append(
            {
                "candidate_id": decision["candidate_id"],
                "work_id": decision["work_id"],
                "path": enriched[item_index]["paper_fetch_markdown_path"],
                "sha256": enriched[item_index]["paper_fetch_output_sha256"],
                "attempts": attempts,
            }
        )
    return enriched


def _execute_fetch_decisions(
    project_path: Path,
    items: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    policy: dict[str, Any],
    *,
    command: list[str] | None,
    runner: Runner | None,
    timeout: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    project_path = project_path.resolve()
    references_dir = project_path / "references"
    fulltext_dir = references_dir / "fulltext"
    fulltext_dir.mkdir(parents=True, exist_ok=True)
    targets = [(index, decision) for index, decision in enumerate(decisions) if decision.get("fetch")]
    if runner is not None and command is None:
        base_command, extra_env, runtime_source = ["paper-fetch"], {}, "injected"
    else:
        base_command, extra_env, runtime_source = resolve_paper_fetch_command(command)
    manifest: dict[str, Any] = {
        "schema_version": "dpl.paper_fetch_manifest.v2",
        "status": "skipped",
        "runtime_source": runtime_source,
        "runtime_version": PAPER_FETCH_VERSION,
        "runtime_upstream_commit": UPSTREAM_COMMIT,
        "started_at": utc_now(),
        "query_file": "references/paper_fetch_queries.txt",
        "output_dir": "references/fulltext",
        "attempted_count": len(targets),
        "success_count": 0,
        "batch_mode": False,
        "failures": [],
        "outputs": [],
        "policy_hash": policy.get("policy_hash"),
    }
    if not targets:
        manifest["finished_at"] = utc_now()
        _write_json(references_dir / "paper_fetch_manifest.json", manifest)
        return items, manifest
    if not base_command:
        manifest["status"] = "unavailable"
        manifest["failures"] = [acquisition_failure(items[index], decision, reason="provider_unavailable", attempts=0) for index, decision in targets]
        manifest["finished_at"] = utc_now()
        _write_json(references_dir / "paper_fetch_manifest.json", manifest)
        return items, manifest
    run = runner or _default_runner
    query_file = references_dir / "paper_fetch_queries.txt"
    atomic_write_bytes(query_file, ("\n".join(public_locator(decision["query"]) for _, decision in targets) + "\n").encode("utf-8"))

    def execute(owned: list[tuple[int, dict[str, Any]]], guarded_run: Runner) -> list[dict[str, Any]]:
        return _execute_claimed_fetches(project_path, items, owned, policy, base_command=base_command, extra_env=extra_env, run=guarded_run, timeout=timeout, manifest=manifest)

    enriched = coordinate_fulltext_fetch(
        project_path, items, targets,
        runtime={"source": runtime_source, "command": base_command, "version": PAPER_FETCH_VERSION, "upstream_commit": UPSTREAM_COMMIT},
        timeout=timeout, manifest=manifest, run=run, execute=execute,
    )
    manifest["finished_at"] = utc_now()
    _write_json(references_dir / "paper_fetch_manifest.json", manifest)
    return enriched, manifest


def _execute_claimed_fetches(
    project_path: Path, items: list[dict[str, Any]], targets: list[tuple[int, dict[str, Any]]], policy: dict[str, Any], *,
    base_command: list[str], extra_env: dict[str, str], run: Runner, timeout: int, manifest: dict[str, Any],
) -> list[dict[str, Any]]:
    if len(targets) >= 3:
        enriched = _execute_batch_fetch(
            project_path,
            items,
            targets,
            base_command=base_command,
            extra_env=extra_env,
            run=run,
            timeout=timeout,
            concurrency=int(policy.get("batch_concurrency") or 1),
            manifest=manifest,
        )
        failures = list(manifest["failures"])
        for failure in failures:
            wait = float(failure.get("retry_after_seconds") or 0)
            if failure.get("reason") not in RETRYABLE or wait >= timeout:
                continue
            retry_targets = [(index, decision) for index, decision in targets if decision["work_id"] == failure["work_id"]]
            if not retry_targets:
                continue
            manifest["failures"].remove(failure)
            if wait:
                time.sleep(wait)
            enriched = _execute_sequential_fetch(
                project_path, enriched, retry_targets, base_command=base_command, extra_env=extra_env,
                run=run, timeout=max(1, int(timeout - wait)), manifest=manifest, prior_attempts=1,
            )
    else:
        enriched = _execute_sequential_fetch(
            project_path,
            items,
            targets,
            base_command=base_command,
            extra_env=extra_env,
            run=run,
            timeout=timeout,
            manifest=manifest,
        )
    return enriched


def enrich_with_paper_fetch(
    project: str | Path,
    items: list[dict[str, Any]],
    *,
    min_per_context: int = MIN_CONTEXT_ITEMS,
    command: list[str] | None = None,
    runner: Runner | None = None,
    timeout: int = 90,
    fetch_policy_mode: str | None = None,
    identity_resolver: IdentityResolver | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Resolve shortlist identities, fetch evidence on demand, and return active candidates.

    Projects without a query contract retain the pre-v0.40 adapter behavior so
    direct callers and legacy projects remain compatible until their next
    managed literature search writes the new contract.
    """
    project_path = Path(project)
    references_dir = project_path / "references"
    contract_path = references_dir / "query_contract.json"
    if not contract_path.is_file():
        return _legacy_enrich_with_paper_fetch(
            project,
            items,
            min_per_context=min_per_context,
            command=command,
            runner=runner,
            timeout=timeout,
        )
    contract = _load_json_object(contract_path)
    policy = load_literature_fetch_policy(project_path, mode=fetch_policy_mode)
    scope_observations: list[dict[str, Any]] = []
    shortlist, prefetch_rejected = apply_relevance_gate(items, contract, scope_observations=scope_observations)
    prefetch_report = _write_prefetch_outputs(references_dir, shortlist, prefetch_rejected, contract, scope_observations)
    scope_summary = {key: prefetch_report[key] for key in ("research_scope_screening",) if key in prefetch_report}
    if policy.get("mode") == "off":
        manifest = {
            "schema_version": "dpl.paper_fetch_manifest.v2",
            "status": "disabled",
            "runtime_source": "disabled_by_policy",
            "runtime_version": PAPER_FETCH_VERSION,
            "runtime_upstream_commit": UPSTREAM_COMMIT,
            "attempted_count": 0,
            "success_count": 0,
            "outputs": [],
            "failures": [],
            "policy_hash": policy.get("policy_hash"),
            "prefetch_report": "references/prefetch_relevance_report.json",
            **scope_summary,
        }
        _write_json(references_dir / "paper_fetch_manifest.json", manifest)
        return shortlist, manifest

    allow_network = policy.get("mode") not in {"local_only", "off"} and os.getenv(
        "DRAFTPAPER_DISABLE_IDENTITY_NETWORK", ""
    ).strip().casefold() not in {"1", "true", "yes"}
    resolved, identity_summary = resolve_literature_identities(
        project_path,
        shortlist,
        query_contract=contract,
        fetch_policy=policy,
        resolver=identity_resolver,
        allow_network=allow_network,
    )
    resolved, cached_fetches = _reuse_cached_fetches(project_path, resolved)
    decisions, decision_packet_hash = _build_fetch_decisions(resolved, policy)
    for item, decision in zip(resolved, decisions, strict=True):
        item["fulltext_fetch_decision"] = decision
    _write_json(
        references_dir / "fulltext_fetch_decisions.json",
        {
            "schema_version": "dpl.fulltext_fetch_decision.v1",
            "policy_hash": policy.get("policy_hash"),
            "candidate_set_hash": prefetch_report.get("candidate_set_hash"),
            "decision_packet_hash": decision_packet_hash,
            "decision_count": len(decisions),
            "fetch_count": sum(bool(item.get("fetch")) for item in decisions),
            "decisions": decisions,
        },
    )
    fetched, manifest = _execute_fetch_decisions(
        project_path,
        resolved,
        decisions,
        policy,
        command=command,
        runner=runner,
        timeout=timeout,
    )
    for item, decision in zip(fetched, decisions, strict=True):
        if decision.get("fetch"):
            item["paper_fetch_execution_status"] = (
                "completed" if item.get("paper_fetch_output_sha256") else str(manifest.get("status") or "failed")
            )
    active, quarantine, postfetch_report = assess_postfetch_candidates(
        project_path,
        fetched,
        contract,
        prefetch_rejected=prefetch_rejected,
        # A scoped observation does not own payloads reused from the previous library.
        reused_paths=(str(row["path"]) for row in cached_fetches) if contract.get("research_queries") else (),
    )
    rejected_work_ids = {
        str(item.get("resolved_work_id") or item.get("work_id") or canonical_work_id(item))
        for item in quarantine if str(item.get("postfetch_state") or "").startswith("rejected_")
        # A query-purpose failure is about this observation, not the
        # canonical work already checked under another query.
        if not item.get("research_scope_assessment") or item.get("postfetch_state") == "rejected_identity_mismatch"
    }
    rejected_work_ids.difference_update(str(item.get("resolved_work_id") or canonical_work_id(item)) for item in active)
    rejected_work_ids.discard("")
    for request in manifest.get("requests") or []:
        reference = request.get("result_ref") or {}
        if request.get("work_id") in rejected_work_ids and reference.get("receipt_sha256"):
            if withdraw_material_result(project_path, request_id=request["request_id"], receipt_sha256=reference["receipt_sha256"]):
                request.update(status="awaiting_user", phase="finished")
    manifest.update(
        {
            "prefetch_report": "references/prefetch_relevance_report.json",
            **scope_summary,
            "identity_summary": "references/paper_identity_resolution_summary.json",
            "identity_status_counts": identity_summary.get("status_counts") or {},
            "identity_candidate_set_hash": identity_summary.get("candidate_set_hash"),
            "query_contract_hash": identity_summary.get("query_contract_hash"),
            "decision_packet_hash": decision_packet_hash,
            "postfetch_report": "references/postfetch_relevance_report.json",
            "postfetch_assessment_hash": postfetch_report.get("assessment_hash"),
            "active_count": len(active),
            "quarantine_count": len(quarantine),
            "quarantined_work_ids": sorted(rejected_work_ids),
            "quarantine_artifacts": postfetch_report.get("quarantine_artifacts") or [],
            "cache_hit_count": len(cached_fetches) + int(manifest.get("cache_hit_count") or 0),
            "cached_outputs": [*cached_fetches, *(manifest.get("cached_outputs") or [])],
            "outputs": [*cached_fetches, *(manifest.get("outputs") or [])],
        }
    )
    if cached_fetches and not manifest.get("attempted_count") and manifest.get("status") in {"skipped", "completed", "completed_from_cache"}:
        manifest["status"] = "completed_from_cache"
    _write_json(references_dir / "paper_fetch_manifest.json", manifest)
    return active, manifest
