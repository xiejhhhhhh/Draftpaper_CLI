"""Coalesce acquisition intent; publish immutable material, not scientific approval."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from itertools import islice
from pathlib import Path
from typing import Any, Callable

from .literature_acquisition import acquisition_failure, article_text_failure
from .literature_identity import IDENTIFIER_FIELDS, _clean_identifier, _clean_identity_text, canonical_work_id
from .literature_material_requests import (
    claim_material_request,
    finish_material_request,
    interrupt_material_request,
    material_request_guard,
    set_material_request_phase,
)
from .literature_read_policy import body_read_restrictions
from .literature_transactions import literature_read_lock
from .state_kernel import atomic_write_bytes

RECEIPT_SCHEMA = "dpl.literature_acquisition_receipt.v1"
MAX_MATERIAL_BYTES = 32_000_000
Runner = Callable[..., dict[str, Any]]


def material_merge_context(root: Path) -> tuple[dict[str, Any], dict[str, Any], dict[str, str]]:
    """Read current policy inputs without creating or changing a search contract."""
    from .literature_fetch_policy import load_literature_fetch_policy
    from .literature_query_contract import QUERY_CONTRACT_SCHEMA, build_query_contract

    paths = {
        "query": root / "references/query_contract.json",
        "policy": root / "references/literature_fetch_policy.json",
    }
    loaded = {}
    for name, path in paths.items():
        if not path.exists():
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("Unsafe material request policy path")
        with path.open("rb") as stream:
            raw = stream.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise ValueError("Material request policy exceeds read budget")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("Invalid material request policy contract")
        loaded[name] = value
    contract = loaded["query"] if "query" in loaded else build_query_contract(root)
    if contract.get("schema_version") != QUERY_CONTRACT_SCHEMA:
        raise ValueError("Unsupported material request query contract")
    if "policy" in loaded and loaded["policy"].get("schema_version") != "dpl.literature_fetch_policy.v1":
        raise ValueError("Unsupported material request fetch policy")
    policy = load_literature_fetch_policy(root, write_default=False)
    hashes = {
        "query_contract_sha256": "sha256:" + _hash(json.dumps(contract, sort_keys=True, ensure_ascii=False).encode("utf-8")),
        "fetch_policy_sha256": str(policy["policy_hash"]),
    }
    return contract, policy, hashes


def pending_material_candidate(root: Path, work_id: str, contract: dict[str, Any]) -> tuple[dict[str, Any], str] | None:
    """Select one committed, exact public DOI held only for missing material."""
    from .literature_identity import identity_aliases
    from .literature_repository import project_registry_items
    from .literature_transactions import verify_literature_commit
    from .paper_identity_resolution import IDENTITY_SCHEMA, _canonical_hash, _identity_input
    from .postfetch_relevance import QUARANTINED_CANDIDATES, READABLE_MATERIAL_MISSING

    doi = work_id.removeprefix("doi:")
    if (work_id == doi or len(doi) > 240 or not re.fullmatch(r"10\.[0-9]{4,9}/[a-z0-9._();+/:\-]+", doi)
            or "://" in doi):
        return None
    commit = verify_literature_commit(root)
    if commit.get("status") != "complete":
        return None
    artifacts = {entry["path"]: entry["sha256"] for entry in commit["artifacts"]}
    manifest_path = "references/paper_fetch_manifest.json"
    if any(name not in artifacts for name in (QUARANTINED_CANDIDATES, manifest_path)):
        return None

    def read_committed(name: str) -> dict[str, Any]:
        with (root / name).open("rb") as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
        if len(raw) > 8 * 1024 * 1024 or "sha256:" + _hash(raw) != artifacts[name]:
            raise ValueError("Pending material metadata exceeds its budget or changed after commit")
        value = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(value, dict):
            raise ValueError("Invalid pending material metadata")
        return value

    quarantined, manifest = read_committed(QUARANTINED_CANDIDATES), read_committed(manifest_path)
    rows = quarantined.get("items")
    query_hash = _canonical_hash(contract)
    if (quarantined.get("schema_version") != "dpl.literature_quarantine_record.v1" or not isinstance(rows, list)
            or manifest.get("schema_version") != "dpl.paper_fetch_manifest.v2"
            or not quarantined.get("assessment_hash")
            or manifest.get("postfetch_assessment_hash") != quarantined["assessment_hash"]
            or manifest.get("query_contract_hash") != query_hash):
        return None
    matches = [row for row in rows if isinstance(row, dict)
               and work_id in (canonical_work_id(row), row.get("resolved_work_id"))]
    if not matches or any(work_id in identity_aliases(row) for row in project_registry_items(root)):
        return None
    first = matches[0]
    identity_input = _identity_input(first)
    input_hash = _canonical_hash(identity_input)
    policy_fields = ("current_project_use", "retention_policy", "access_policy", "evidence_access", "status", "document_version")
    for row in matches:
        proof, assessment = row.get("identity_resolution_receipt"), row.get("postfetch_relevance")
        if not isinstance(proof, dict) or not isinstance(assessment, dict):
            return None
        resolved = proof.get("resolved")
        if (row.get("source_type") != "online_search" or row.get("doi") != doi
                or row.get("postfetch_state") != "review_required" or row.get("gate_state") != "accepted"
                or row.get("identity_resolution_status") != "resolved_exact"
                or assessment.get("work_id") != work_id or assessment.get("reason_codes") != [READABLE_MATERIAL_MISSING]
                or proof.get("schema_version") != IDENTITY_SCHEMA or proof.get("status") != "resolved_exact"
                or proof.get("candidate_id") != work_id or proof.get("query_contract_hash") != query_hash
                or proof.get("candidate_set_hash") != manifest.get("identity_candidate_set_hash")
                or proof.get("policy_hash") != manifest.get("policy_hash")
                or proof.get("input") != identity_input or proof.get("input_hash") != input_hash
                or _identity_input(row) != identity_input
                or any(row.get(field) != first.get(field) for field in policy_fields)
                or not isinstance(resolved, dict) or resolved.get("doi") != doi or resolved.get("work_id") != work_id):
            return None
    candidate = {**first, "work_id": work_id}
    for field, scalar in (
        ("source_records", None), ("query_provenance", None),
        ("search_queries", "search_query"), ("search_contexts", "search_context"),
    ):
        values: dict[str, Any] = {}
        for row in matches:
            entries = row.get(field)
            entries = entries if isinstance(entries, list) else []
            if scalar and row.get(scalar):
                entries = [*entries, row[scalar]]
            values.update((_canonical_hash(entry), entry) for entry in entries)
        if values:
            candidate[field] = list(values.values())
    return candidate, _canonical_hash(matches)


def material_proposal(
    root: Path, item: dict[str, Any], receipt: dict[str, Any], payload: dict[str, Any], contract: dict[str, Any],
    *, pending: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Derive the allowed material delta from actual bytes and original identity."""
    from .document_identity import resolve_work_identity
    from .paper_fetch_adapter import _extract_markdown, _extract_metadata
    from .postfetch_relevance import assess_postfetch_candidate

    fetched = _apply(item, receipt, payload, cached=True)
    # Provider-enriched identifiers cannot be their own independent evidence.
    for field in (*IDENTIFIER_FIELDS, "title", "authors", "year"):
        if field in item:
            fetched[field] = item[field]
        else:
            fetched.pop(field, None)
    fetched["identity_resolution_status"] = "unresolved"
    fetched.pop("postfetch_identity_validation", None)
    fetched["fulltext_fetch_decision"] = {"fetch": True}
    assessed = assess_postfetch_candidate(fetched, contract)
    text = re.sub(r"(?m)^#{1,6}[ \t]+", "", _extract_markdown(payload))
    body_identity = resolve_work_identity(
        root, text, input_document_id=receipt["sha256"], explicit_work_id=item["work_id"],
        pending_work=item if pending else None,
    )
    report = {**assessed["postfetch_relevance"], "document_identity": body_identity}
    if str(assessed["postfetch_state"]).startswith("rejected_") or assessed.get("identity_resolution_status") not in {"resolved_exact", "resolved_probable"} or body_identity["status"] != "bound":
        return None, report
    if pending and assessed["postfetch_state"] not in {"accepted_active", "accepted_context_only"}:
        return None, report
    fields = ("paper_fetch_resolved_metadata", "paper_fetch_markdown_path", "paper_fetch_output_sha256", "pdf_text_excerpt", "postfetch_identity_validation", "postfetch_relevance", "postfetch_state")
    patch = {name: assessed[name] for name in fields if name in assessed}
    if pending:
        patch.update(candidate_state=assessed["candidate_state"], citation_eligibility=assessed["citation_eligibility"])
    patch["paper_fetch_status"] = "enriched"
    patch["postfetch_identity_validation"] = {**patch["postfetch_identity_validation"], "document_identity": body_identity}
    for name in ("postfetch_identity_validation", "postfetch_relevance"):
        patch[name] = {key: value for key, value in patch[name].items() if key != "generated_at"}
    abstract = _extract_metadata(payload).get("abstract")
    if not item.get("abstract") and isinstance(abstract, str) and abstract.strip():
        patch["abstract"] = abstract.strip()
    return {**item, **patch}, report


def verify_material_merge_binding(root: Path, packet: dict[str, Any]) -> dict[str, Any]:
    """Revalidate material dependencies at the authoritative merge boundary."""
    from importlib.resources import files
    from jsonschema import Draft202012Validator
    from .literature_material_requests import _load, _path
    from .literature_repository import project_registry_items

    schema = json.loads(files("draftpaper_cli").joinpath("resources/schemas/literature_merge_packet_v2.json").read_text(encoding="utf-8"))
    if list(Draft202012Validator(schema).iter_errors(packet)):
        raise ValueError("Invalid material request binding")
    binding = packet["source_report"]["material_request_binding"]
    incoming = packet["incoming"]
    request_id, work_id = binding["request_id"], binding["work_id"]
    request = _load(_path(root, request_id), request_id)
    if not request or request["status"] != "available" or request["result_ref"] != binding["result_ref"]:
        raise ValueError("Material request binding changed or is unavailable")
    contract, _, hashes = material_merge_context(root)
    if any(binding[key] != value for key, value in hashes.items()):
        raise ValueError("Material request policy changed; review a new binding")
    rows = [row for row in project_registry_items(root) if canonical_work_id(row) == work_id]
    pending_hash = binding.get("pending_candidate_sha256")
    if pending_hash:
        selected = pending_material_candidate(root, work_id, contract) if not rows else None
        if selected is None or selected[1] != pending_hash:
            raise ValueError("Pending discovery candidate changed; select the current work again")
        rows = [selected[0]]
    if len(rows) != 1 or _identity(rows[0]) != binding["input_identity"] or rows[0].get("document_version") != binding["document_version"]:
        raise ValueError("Material request identity or version changed")
    if _binding_issue(root, rows[0], work_id):
        raise ValueError("Material request body permission changed")
    receipt, _, payload = _cached(root, binding["result_ref"], work_id, request_id)
    proposals = [row for row in incoming if canonical_work_id(row) == work_id]
    if len(proposals) != 1 or proposals[0].get("paper_fetch_markdown_path") != receipt["path"] or proposals[0].get("paper_fetch_output_sha256") != receipt["sha256"]:
        raise ValueError("Material request binding does not match the proposed record")
    expected, _ = material_proposal(root, rows[0], receipt, payload, contract, pending=bool(pending_hash))
    if expected is None:
        raise ValueError("Material fetched identity or postfetch evidence requires review")
    if proposals[0] != expected:
        raise ValueError("Material proposal exceeds the permitted field delta")
    return expected


class _BindingUnavailable(ValueError):
    """Current access cannot be checked by reading the material itself."""


def _identity(item: dict[str, Any]) -> dict[str, str]:
    work_id = canonical_work_id(item)
    for field in IDENTIFIER_FIELDS:
        value = _clean_identifier(item.get(field))
        if value:
            return {"work_id": work_id, "document_identity": f"{field}:{value}"}
    return {
        "work_id": work_id,
        "document_identity": work_id if not work_id.startswith("title:") else _clean_identity_text(item.get("title")),
    }


def _request_key(item: dict[str, Any], decision: dict[str, Any], runtime: dict[str, Any]) -> dict[str, Any]:
    query = str(decision.get("query") or "").strip()
    if re.match(r"^(?:https?://(?:dx\.)?doi\.org/)?10\.\d{4,9}/", query, re.I):
        query = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", query, flags=re.I).casefold()
    return {
        "kind": "fetch-fulltext",
        "work_id": str(decision.get("work_id") or canonical_work_id(item)),
        "identity": _identity(item),
        "query": query,
        "document_version": decision.get("document_version") or item.get("document_version"),
        "runtime": runtime,
    }


def _hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _material_path(root: Path, relative: Any) -> Path:
    detail = Path(str(relative or ""))
    path = root / detail
    boundary = root / "references/fulltext"
    if (
        detail.is_absolute()
        or ".." in detail.parts
        or not path.resolve().is_relative_to(boundary.resolve())
        or not boundary.resolve().is_relative_to(root)
    ):
        raise ValueError("Unsafe acquisition material path")
    if any(parent.is_symlink() for parent in (path, *path.parents) if parent.is_relative_to(root)):
        raise ValueError("Symlinked acquisition material path")
    return path


def _material(root: Path, relative: str) -> tuple[bytes, dict[str, Any]]:
    from .paper_fetch_adapter import _extract_markdown

    path = _material_path(root, relative)
    with path.open("rb") as handle:
        content = handle.read(MAX_MATERIAL_BYTES + 1)
    if len(content) > MAX_MATERIAL_BYTES:
        raise ValueError("Acquisition material exceeds read budget")
    payload = json.loads(content.decode("utf-8-sig"))
    if not isinstance(payload, dict):
        raise ValueError("Invalid acquisition material")
    text = _extract_markdown(payload).strip()
    if article_text_failure(text):
        raise ValueError("Acquisition material is not article text")
    return content, payload


def _restricted(root: Path, item: dict[str, Any], work_id: str) -> bool:
    from .literature_sources import _read_registry
    from .references import _load_existing_literature_items

    sources = {source["source_id"]: source for source in _read_registry(root)["sources"]}
    if body_read_restrictions(item, sources):
        return True
    for current in _load_existing_literature_items(root / "references"):
        if work_id in {current.get("work_id"), current.get("canonical_work_id"), canonical_work_id(current)} and body_read_restrictions(
            current, sources
        ):
            return True
    return False


def _current_identity(root: Path, work_id: str) -> dict[str, str] | None:
    from .references import _load_existing_literature_items

    for item in _load_existing_literature_items(root / "references"):
        if work_id in {item.get("work_id"), item.get("canonical_work_id"), canonical_work_id(item)}:
            return _identity(item)
    return None


def _conflicting_identity(left: dict[str, str], right: dict[str, str] | None) -> bool:
    if right is None:
        return False
    a, b = left["document_identity"], right["document_identity"]
    return a.split(":", 1)[0] == b.split(":", 1)[0] and a != b


def _binding_issue(root: Path, item: dict[str, Any], work_id: str) -> str | None:
    if _restricted(root, item, work_id):
        return "body_access_restricted"
    if _conflicting_identity(_identity(item), _current_identity(root, work_id)):
        return "identity_conflict"
    return None


def _cached(root: Path, reference: dict[str, Any], work_id: str, request_id: str) -> tuple[dict[str, Any], bytes, dict[str, Any]]:
    path = _material_path(root, reference.get("receipt_path"))
    with path.open("rb") as handle:
        raw = handle.read(16385)
    if len(raw) > 16384 or _hash(raw) != reference.get("receipt_sha256"):
        raise ValueError("Invalid acquisition receipt integrity")
    receipt = json.loads(raw.decode("utf-8"))
    if (
        not isinstance(receipt, dict)
        or set(receipt) != {"schema_version", "request_id", "work_id", "status", "identity_status", "path", "sha256"}
        or receipt.get("schema_version") != RECEIPT_SCHEMA
        or receipt.get("work_id") != work_id
        or receipt.get("request_id") != request_id
        or receipt.get("status") != "material_available"
        or receipt.get("identity_status") != "requires_postfetch_assessment"
    ):
        raise ValueError("Invalid acquisition receipt binding")
    content, payload = _material(root, receipt["path"])
    if receipt.get("sha256") != "sha256:" + _hash(content):
        raise ValueError("Invalid acquisition content integrity")
    if receipt["path"] != f"references/fulltext/objects/{request_id[:8]}-{_hash(content)[:16]}.json":
        raise ValueError("Invalid acquisition object identity")
    return receipt, content, payload


def _staged_result_reference(root: Path, request_id: str) -> dict[str, Any] | None:
    """Locate only this reviewed retry's complete receipt, never scan the library."""
    directory = _material_path(root, "references/fulltext/acquisition_receipts/probe.json").parent
    candidates = list(islice(directory.glob(f"{request_id[:16]}-*.json"), 2))
    if len(candidates) > 1:
        raise _BindingUnavailable("ambiguous_staged_material")
    if not candidates:
        return None
    path = _material_path(root, candidates[0].relative_to(root).as_posix())
    try:
        with path.open("rb") as handle:
            raw = handle.read(16385)
        if len(raw) > 16384:
            return None
        receipt = json.loads(raw.decode("utf-8"))
        digest = receipt.get("sha256") if isinstance(receipt, dict) else None
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
            return None
        if path.name != f"{request_id[:16]}-{digest[7:23]}.json":
            return None
        return {"receipt_path": path.relative_to(root).as_posix(), "receipt_sha256": _hash(raw)}
    except (OSError, ValueError, UnicodeError):
        return None


def _apply(item: dict[str, Any], receipt: dict[str, Any], payload: dict[str, Any], *, cached: bool) -> dict[str, Any]:
    from .paper_fetch_adapter import _apply_payload_value

    result = _apply_payload_value(item, payload)
    result.update(paper_fetch_markdown_path=receipt["path"], paper_fetch_output_sha256=receipt["sha256"])
    if cached:
        result.update(paper_fetch_cache_hit=True, paper_fetch_status="cached")
    return result


def coordinate_fulltext_fetch(
    root: Path,
    items: list[dict[str, Any]],
    targets: list[tuple[int, dict[str, Any]]],
    *,
    runtime: dict[str, Any],
    timeout: int,
    manifest: dict[str, Any],
    run: Runner,
    execute: Callable[[list[tuple[int, dict[str, Any]]], Runner], list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    root = root.resolve()
    target_by_index = dict(targets)
    result = list(items)
    owned: list[tuple[int, dict[str, Any]]] = []
    claims: dict[int, dict[str, Any]] = {}
    expected: dict[int, dict[str, Any]] = {}
    library_identities: dict[int, dict[str, str] | None] = {}
    terminal_statuses: dict[int, str] = {}
    aliases: dict[int, int] = {}
    request_indices: dict[str, int] = {}
    manifest.update(attempted_count=0, cache_hit_count=0, pending_count=0, requests=[], cached_outputs=[])
    # Enough time for one bounded batch and its failed-only sequential retries.
    lease = min(86400, max(900, timeout * (len(targets) + 2) + 300))
    for index, decision in targets:
        key = _request_key(items[index], decision, runtime)
        request_id = _hash(json.dumps(key, sort_keys=True, ensure_ascii=False).encode("utf-8"))
        work_id = key["work_id"]
        with literature_read_lock(root):
            issue = _binding_issue(root, items[index], work_id)
            if issue:
                manifest["failures"].append(acquisition_failure(items[index], decision, reason=issue, attempts=0))
                continue
            library_identity = _current_identity(root, work_id)
        if request_id in request_indices:
            aliases[index] = request_indices[request_id]
            continue
        request_indices[request_id] = index

        def reusable(reference: dict[str, Any], *, work_id=work_id, request_id=request_id, index=index) -> bool:
            try:
                with literature_read_lock(root):
                    issue = _binding_issue(root, items[index], work_id)
                    if issue:
                        raise _BindingUnavailable(issue)
                    _cached(root, reference, work_id, request_id)
                return True
            except _BindingUnavailable:
                raise
            except (OSError, ValueError, KeyError, TypeError):
                return False

        def staged_result(*, request_id=request_id, index=index, work_id=work_id):
            with literature_read_lock(root):
                issue = _binding_issue(root, items[index], work_id)
                if issue:
                    raise _BindingUnavailable(issue)
                try:
                    return _staged_result_reference(root, request_id)
                except _BindingUnavailable:
                    raise
                except ValueError as exc:
                    raise _BindingUnavailable("unsafe_staged_material") from exc

        try:
            claim = claim_material_request(root, key=key, lease_seconds=lease, reuse_validator=reusable, recover_result=staged_result)
        except _BindingUnavailable as exc:
            manifest["failures"].append(acquisition_failure(items[index], decision, reason=str(exc), attempts=0))
            request_indices.pop(request_id)
            continue
        public = {name: claim[name] for name in ("request_id", "status", "phase", "attempt") if name in claim}
        public["work_id"] = work_id
        if claim.get("result_ref"):
            public["result_ref"] = claim["result_ref"]
        manifest["requests"].append(public)
        if claim["status"] == "claimed":
            with literature_read_lock(root):
                issue = _binding_issue(root, items[index], work_id)
                if issue:
                    finish_material_request(root, claim, status="awaiting_user")
                    public.update(status="awaiting_user", phase="finished")
                    manifest["failures"].append(acquisition_failure(items[index], decision, reason=issue, attempts=0))
                    continue
            owned.append((index, decision))
            claims[index] = claim
            expected[index] = deepcopy(key)
            library_identities[index] = library_identity
        elif claim["status"] == "available":
            with literature_read_lock(root):
                issue = _binding_issue(root, items[index], work_id)
                if issue:
                    manifest["failures"].append(acquisition_failure(items[index], decision, reason=issue, attempts=0))
                    continue
                receipt, _, payload = _cached(root, claim["result_ref"], work_id, request_id)
                result[index] = _apply(items[index], receipt, payload, cached=True)
            output = {
                "work_id": work_id,
                "candidate_id": decision.get("candidate_id", ""),
                "path": receipt["path"],
                "sha256": receipt["sha256"],
                "attempts": 0,
            }
            manifest["outputs"].append(output)
            manifest["cached_outputs"].append(output)
            manifest["cache_hit_count"] += 1
        elif claim["status"] == "pending":
            manifest["pending_count"] += 1

    def guarded_run(command: list[str], **kwargs: Any) -> dict[str, Any]:
        if "--query-file" in command:
            selected_indices = list(claims)
        else:
            query = command[command.index("--query") + 1]
            selected_indices = [index for index, decision in owned if decision["query"] == query]
        with literature_read_lock(root):
            for index in selected_indices:
                issue = _binding_issue(root, items[index], expected[index]["work_id"])
                if issue:
                    return {"returncode": 1, "reason": issue}
                if _request_key(items[index], target_by_index[index], runtime) != expected[index]:
                    return {"returncode": 1, "reason": "stale_input"}
        selected = [claims[index] for index in selected_indices]
        for claim in selected:
            set_material_request_phase(root, claim, phase="remote_dispatched")
        try:
            response = run(command, **kwargs)
        except Exception:
            for claim in selected:
                set_material_request_phase(root, claim, phase="remote_completed")
            raise
        for claim in selected:
            set_material_request_phase(root, claim, phase="remote_completed")
        return response

    manifest["attempted_count"] = len(owned)
    cached_outputs = list(manifest["outputs"])
    try:
        for claim in claims.values():
            set_material_request_phase(root, claim, phase="executing")
        if owned:
            execute(owned, guarded_run)
        produced = list(manifest["outputs"])[len(cached_outputs) :]
        manifest.update(success_count=0, outputs=cached_outputs)
        for index, decision in owned:
            claim = claims[index]
            output = next((value for value in produced if value["work_id"] == expected[index]["work_id"]), None)
            if output is None:
                failure = next((value for value in manifest["failures"] if value["work_id"] == expected[index]["work_id"]), {})
                status = (
                    "awaiting_user"
                    if failure.get("reason") in {"auth_required", "auth_failed", "access_restricted", "no_open_fulltext", "not_found"}
                    else "failed"
                )
                finish_material_request(root, claim, status=status)
                terminal_statuses[index] = status
                continue
            try:
                content, payload = _material(root, output["path"])
                if output.get("sha256") != "sha256:" + _hash(content):
                    raise ValueError("invalid_content")
                with literature_read_lock(root), material_request_guard(root, claim):
                    if _request_key(items[index], decision, runtime) != expected[index]:
                        raise ValueError("stale_input")
                    current_identity = _current_identity(root, expected[index]["work_id"])
                    previous_identity = library_identities[index]
                    if (
                        previous_identity is not None
                        and current_identity is None
                        or _conflicting_identity(previous_identity or expected[index]["identity"], current_identity)
                    ):
                        raise ValueError("stale_input")
                    if _restricted(root, items[index], expected[index]["work_id"]):
                        raise ValueError("body_access_restricted")
                    digest = _hash(content)
                    # Work-intent scope prevents one quarantine from moving
                    # another work's material when a provider returns identical bytes.
                    relative = f"references/fulltext/objects/{claim['request_id'][:8]}-{digest[:16]}.json"
                    object_path = _material_path(root, relative)
                    if object_path.exists() and object_path.read_bytes() != content:
                        raise ValueError("invalid_content")
                    if not object_path.exists():
                        atomic_write_bytes(object_path, content)
                    receipt = {
                        "schema_version": RECEIPT_SCHEMA,
                        "request_id": claim["request_id"],
                        "work_id": expected[index]["work_id"],
                        "status": "material_available",
                        "identity_status": "requires_postfetch_assessment",
                        "path": relative,
                        "sha256": "sha256:" + digest,
                    }
                    receipt_relative = f"references/fulltext/acquisition_receipts/{claim['request_id'][:16]}-{digest[:16]}.json"
                    receipt_path = _material_path(root, receipt_relative)
                    receipt_bytes = (json.dumps(receipt, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
                    if receipt_path.exists() and receipt_path.read_bytes() != receipt_bytes:
                        raise ValueError("invalid_content")
                    atomic_write_bytes(receipt_path, receipt_bytes)
                    finish_material_request(
                        root,
                        claim,
                        status="available",
                        result_ref={"receipt_path": receipt_relative, "receipt_sha256": _hash(receipt_bytes)},
                    )
                    claim["result_ref"] = {"receipt_path": receipt_relative, "receipt_sha256": _hash(receipt_bytes)}
                    terminal_statuses[index] = "available"
                    result[index] = _apply(items[index], receipt, payload, cached=False)
                    manifest["outputs"].append({**output, "path": relative, "sha256": receipt["sha256"]})
                    manifest["success_count"] += 1
            except (OSError, ValueError, KeyError, TypeError) as exc:
                reason = str(exc) if str(exc) in {"stale_input", "body_access_restricted"} else "invalid_content"
                manifest["failures"].append(
                    acquisition_failure(items[index], decision, reason=reason, attempts=int(output.get("attempts") or 1))
                )
                finish_material_request(root, claim, status="failed")
                terminal_statuses[index] = "failed"
            finally:
                staged = _material_path(root, output["path"])
                if staged.name.startswith(".fetch-result-") or staged.parent.name.startswith(".fetch-batch-"):
                    staged.unlink(missing_ok=True)
                    try:
                        staged.parent.rmdir()
                    except OSError:
                        pass
        for public in manifest["requests"]:
            index = request_indices[public["request_id"]]
            if index in claims:
                public.update(status=terminal_statuses[index], phase="finished")
                if claims[index].get("result_ref"):
                    public["result_ref"] = claims[index]["result_ref"]
        for index, primary in aliases.items():
            if result[primary].get("paper_fetch_output_sha256"):
                with literature_read_lock(root):
                    issue = _binding_issue(root, items[index], canonical_work_id(items[index]))
                    if issue:
                        manifest["failures"].append(acquisition_failure(items[index], target_by_index[index], reason=issue, attempts=0))
                        continue
                    content, payload = _material(root, result[primary]["paper_fetch_markdown_path"])
                    if "sha256:" + _hash(content) != result[primary]["paper_fetch_output_sha256"]:
                        manifest["failures"].append(
                            acquisition_failure(items[index], target_by_index[index], reason="invalid_content", attempts=0)
                        )
                        continue
                    result[index] = _apply(
                        items[index],
                        {"path": result[primary]["paper_fetch_markdown_path"], "sha256": result[primary]["paper_fetch_output_sha256"]},
                        payload,
                        cached=True,
                    )
        manifest["coalesced_count"] = len(aliases)
    except BaseException:
        for claim in claims.values():
            interrupt_material_request(root, claim)
        raise
    states = {request["status"] for request in manifest["requests"]}
    if manifest["failures"]:
        manifest["status"] = "degraded"
    elif states & {"outcome_unknown", "awaiting_user", "failed"}:
        manifest["status"] = next(state for state in ("outcome_unknown", "awaiting_user", "failed") if state in states)
    elif manifest["pending_count"]:
        manifest["status"] = "pending"
    else:
        manifest["status"] = "completed_from_cache" if manifest["cache_hit_count"] and not owned else "completed"
    return result
