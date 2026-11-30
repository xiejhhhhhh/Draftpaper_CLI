"""Author-controlled manuscript metadata, stable source maps, revisions, and rollback."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import yaml

from .bibliography import build_reference_registry
from .change_impact import affected_stages_for_class, change_class_spec, normalize_change_class
from .completion_change_classifier import CompletionClassification, classify_completion_change
from .evidence_snapshot import EvidenceSnapshotMismatch, validate_promoted_snapshot_for_writing
from .literature_identity import canonical_work_id, identity_aliases
from .literature_transactions import literature_write, register_literature_outputs, verify_literature_commit
from .passport import utc_now
from .project_state import load_project, mark_stages_stale, update_stage_status
from .section_contracts import validate_section_writing
from .state_kernel import append_jsonl_locked, atomic_write_json, atomic_write_text
from .write_set_guard import BoundaryViolation, resolve_confined_path


SOURCE_MAP = "latex/manuscript_source_map.json"
METADATA_PATH = "writing/manuscript_metadata.yaml"
REVISION_ROOT = "writing/revisions"
REVISION_LEDGER = "writing/revision_ledger.jsonl"
LOCKS_PATH = "writing/user_locks.json"
WORKSPACE_PATH = "writing/revision_workspace.json"
REVIEW_QUEUE = "writing/review_revision_queue.json"

SECTION_SOURCES = {
    "introduction": "introduction/introduction.tex",
    "data": "data/data.tex",
    "methods": "methods/methods.tex",
    "results": "results/results.tex",
    "discussion": "discussion/discussion.tex",
}
SECTION_STAGES = {
    "introduction": "introduction",
    "data": "data_writing",
    "methods": "methods_writing",
    "results": "results",
    "discussion": "discussion",
}


class ManuscriptRevisionError(RuntimeError):
    """Raised when a revision cannot be located, previewed, or applied safely."""


def _validated_evidence_snapshot_id(project_path: Path) -> str:
    try:
        snapshot = validate_promoted_snapshot_for_writing(project_path)
    except EvidenceSnapshotMismatch as exc:
        raise ManuscriptRevisionError(str(exc)) from exc
    return str(snapshot.get("snapshot_id") or "")


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalized_context(text: str) -> str:
    text = re.sub(r"%.*", "", text)
    text = re.sub(r"\\(?:cite\w*|ref|label)\{[^}]*\}", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _paragraphs(text: str) -> list[dict[str, Any]]:
    lines = text.splitlines(keepends=True)
    blocks = []
    start = None
    for index, line in enumerate(lines, start=1):
        if line.strip() and start is None:
            start = index
        if start is not None and (not line.strip() or index == len(lines)):
            end = index - 1 if not line.strip() else index
            block = "".join(lines[start - 1:end])
            if _normalized_context(block):
                blocks.append({"line_start": start, "line_end": end, "text": block})
            start = None
    return blocks


def _anchors(text: str) -> dict[str, list[str]]:
    return {
        "figures": re.findall(r"\\(?:ref|autoref)\{([^}]*(?:fig|figure)[^}]*)\}", text, flags=re.I),
        "tables": re.findall(r"\\(?:ref|autoref)\{([^}]*(?:tab|table)[^}]*)\}", text, flags=re.I),
        "equations": re.findall(r"\\(?:ref|eqref)\{([^}]*(?:eq|equation)[^}]*)\}", text, flags=re.I),
        "citations": sorted({key.strip() for group in re.findall(r"\\cite\w*\{([^}]+)\}", text) for key in group.split(",") if key.strip()}),
    }


def _environment(text: str) -> str:
    values = re.findall(r"\\begin\{([^}]+)\}", text)
    return values[0] if values else "paragraph"


def build_manuscript_source_map(project: str | Path) -> dict[str, Any]:
    state = load_project(project)
    old = _read_json(state.path / SOURCE_MAP)
    context_index = _read_json(state.path / "writing" / "section_context_index.json")
    old_by_hash = {str(item.get("before_hash")): item for item in old.get("paragraphs") or [] if isinstance(item, dict) and item.get("before_hash")}
    locks = _read_json(state.path / LOCKS_PATH)
    locked_ids = {str(item.get("paragraph_id")) for item in locks.get("locks") or [] if isinstance(item, dict) and item.get("active", True)}
    paragraphs = []
    for section, canonical in SECTION_SOURCES.items():
        source = state.path / canonical
        projection = state.path / "latex" / "sections" / f"{section}.tex"
        path = source if source.is_file() else projection
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8-sig")
        context_slices = list((((context_index.get("sections") or {}).get(section) or {}).get("slices") or []))
        for index, block in enumerate(_paragraphs(text), start=1):
            before_hash = _sha_text(block["text"])
            previous = old_by_hash.get(before_hash)
            paragraph_id = str(previous.get("paragraph_id")) if previous else f"{section}:p{index:03d}:{hashlib.sha256(_normalized_context(block['text']).encode()).hexdigest()[:10]}"
            paragraphs.append({
                "file": f"latex/sections/{section}.tex",
                "canonical_file": canonical,
                "section": section,
                "paragraph_id": paragraph_id,
                "line_start": block["line_start"],
                "line_end": block["line_end"],
                "latex_environment": _environment(block["text"]),
                "anchors": _anchors(block["text"]),
                "before_hash": before_hash,
                "context_hash": _sha_text(_normalized_context(block["text"])),
                "context_excerpt": _normalized_context(block["text"])[:240],
                "evidence_ids": list(previous.get("evidence_ids") or []) if previous else list((context_slices[index - 1].get("evidence_ids") or []) if index <= len(context_slices) and isinstance(context_slices[index - 1], dict) else []),
                "origin": "user" if paragraph_id in locked_ids else str(previous.get("origin") or "generated") if previous else "generated",
                "locked_by_user": paragraph_id in locked_ids,
            })
    payload = {
        "schema_version": "dpl.manuscript_source_map.v1",
        "generated_at": utc_now(),
        "project_id": state.metadata.get("project_id"),
        "paragraph_count": len(paragraphs),
        "paragraphs": paragraphs,
    }
    _write_json(state.path / SOURCE_MAP, payload)
    _import_review_findings(state.path, paragraphs)
    _synchronize_revision_workspace(state.path)
    return {"status": "written", "paragraph_count": len(paragraphs), "source_map": SOURCE_MAP}


def _import_review_findings(root: Path, paragraphs: list[dict[str, Any]]) -> None:
    aggregate = _read_json(root / "quality_checks" / "blind_reviews" / "aggregate.json")
    tasks = []
    for item in aggregate.get("revision_queue") or []:
        if not isinstance(item, dict):
            continue
        locator = str(item.get("locator") or "")
        section = next((name for name in SECTION_SOURCES if name in locator.lower()), None)
        candidates = [row for row in paragraphs if row.get("section") == section] if section else []
        tasks.append({
            "task_id": f"review:{item.get('reviewer')}:{item.get('finding_id')}",
            "source_finding_id": item.get("finding_id"),
            "reviewer": item.get("reviewer"),
            "severity": item.get("severity"),
            "locator": locator,
            "detail": item.get("detail"),
            "required_action": item.get("required_action"),
            "candidate_paragraph_ids": [row.get("paragraph_id") for row in candidates],
            "status": "candidate_task",
            "automatic_apply": False,
        })
    _write_json(root / REVIEW_QUEUE, {"schema_version": "dpl.review_revision_queue.v1", "tasks": tasks})


def import_review_findings(project: str | Path, review: str | Path | None = None) -> dict[str, Any]:
    state = load_project(project)
    if review:
        source = Path(review).expanduser().resolve()
        if source.suffix.lower() in {".md", ".markdown"}:
            json_peer = source.with_suffix(".json")
            if not json_peer.is_file():
                raise ManuscriptRevisionError("Markdown review import requires the structured sibling report.json.")
            source = json_peer
        if source.suffix.lower() != ".json":
            raise ManuscriptRevisionError("Structured review JSON is required for revision task import.")
        payload = _read_json(source)
        target = state.path / "quality_checks" / "blind_reviews" / "imported_review.json"
        _write_json(target, payload)
    build_manuscript_source_map(state.path)
    queue = _read_json(state.path / REVIEW_QUEUE)
    return {"status": "imported", "task_count": len(queue.get("tasks") or []), "queue": REVIEW_QUEUE}


def list_revision_tasks(project: str | Path) -> dict[str, Any]:
    state = load_project(project)
    queue = _read_json(state.path / REVIEW_QUEUE)
    return {"status": "listed", "task_count": len(queue.get("tasks") or []), "tasks": queue.get("tasks") or []}


def inspect_revision_preview(project: str | Path, revision_id: str) -> dict[str, Any]:
    state = load_project(project)
    request_path, request = _request(state.path, revision_id)
    diff_path = state.path / str(request.get("diff_path") or "")
    return {
        "status": "ready" if request.get("preview_status") == "ready" else str(request.get("preview_status") or "unknown"),
        "revision_id": revision_id,
        "request": str(request_path.relative_to(state.path)).replace("\\", "/"),
        "diff": diff_path.read_text(encoding="utf-8-sig") if diff_path.is_file() else "",
        "change_class": request.get("change_class"),
        "stale_scope": request.get("required_gates") or [],
        "user_acceptance": bool(request.get("user_acceptance")),
    }


def active_user_locks(project: str | Path, section: str | None = None) -> list[dict[str, Any]]:
    state = load_project(project)
    locks = _read_json(state.path / LOCKS_PATH)
    return [
        item for item in locks.get("locks") or []
        if isinstance(item, dict)
        and item.get("active", True)
        and (section is None or item.get("section") == section)
    ]


def assert_writer_may_replace_section(project: str | Path, section: str) -> None:
    locks = active_user_locks(project, section)
    if locks:
        ids = ", ".join(str(item.get("revision_id")) for item in locks)
        raise ManuscriptRevisionError(
            f"Section {section} contains accepted exact user text ({ids}); the writer may not silently replace it. "
            "Rollback the revision or create a new project version before regenerating this section."
        )


def _source_map_rows(root: Path, *, refresh: bool) -> list[dict[str, Any]]:
    if refresh or not (root / SOURCE_MAP).is_file():
        build_manuscript_source_map(root)
    source_map = _read_json(root / SOURCE_MAP)
    return [dict(item) for item in source_map.get("paragraphs") or [] if isinstance(item, dict)]


def _source_row_text(root: Path, row: dict[str, Any]) -> str:
    source = root / str(row.get("canonical_file") or row.get("file") or "")
    if not source.is_file():
        return ""
    text = source.read_text(encoding="utf-8-sig")
    for block in _paragraphs(text):
        if int(block["line_start"]) == int(row.get("line_start") or 0) and int(block["line_end"]) == int(row.get("line_end") or 0):
            return str(block["text"])
    return ""


def resolve_manuscript_revision_target(
    project: str | Path,
    locator: dict[str, Any],
    *,
    refresh_source_map: bool = True,
) -> dict[str, Any]:
    """Resolve stable paragraph anchors while treating line numbers as hints only."""
    state = load_project(project)
    if not isinstance(locator, dict):
        raise ManuscriptRevisionError("Revision locator must be a mapping.")
    rows = _source_map_rows(state.path, refresh=refresh_source_map)
    section = str(locator.get("section") or "").strip().lower()
    requested_file = str(locator.get("file") or "").replace("\\", "/").strip()
    if section:
        rows = [row for row in rows if str(row.get("section") or "") == section]
    if requested_file:
        rows = [
            row
            for row in rows
            if requested_file in {str(row.get("file") or ""), str(row.get("canonical_file") or "")}
        ]
    paragraph_id = str(locator.get("paragraph_id") or "").strip()
    expected_sha256 = str(locator.get("expected_sha256") or locator.get("expected_hash") or "").strip().lower()
    expected_text = str(locator.get("expected_text") or "")
    if not any((paragraph_id, expected_sha256, expected_text.strip())):
        raise ManuscriptRevisionError(
            "Provide a stable locator: paragraph_id, expected_sha256, or expected_text; line hints alone are not writable anchors."
        )

    candidates = rows
    matched_by: list[str] = []
    if paragraph_id:
        candidates = [row for row in candidates if str(row.get("paragraph_id") or "") == paragraph_id]
        matched_by.append("paragraph_id")
        if not candidates:
            raise ManuscriptRevisionError("stale_target: paragraph_id is absent from the current source map.")
    if expected_sha256:
        candidates = [row for row in candidates if str(row.get("before_hash") or "").lower() == expected_sha256]
        matched_by.append("expected_sha256")
        if not candidates:
            raise ManuscriptRevisionError("stale_target: expected_sha256 does not match the selected paragraph.")
    if expected_text.strip():
        normalized = _normalized_context(expected_text)
        candidates = [row for row in candidates if _normalized_context(_source_row_text(state.path, row)) == normalized]
        matched_by.append("expected_text")
        if not candidates:
            raise ManuscriptRevisionError("stale_target: expected_text does not match the selected paragraph.")

    candidates.sort(key=lambda row: (str(row.get("file") or ""), int(row.get("line_start") or 0)))
    start_hint = int(locator.get("line_start_hint") or 0)
    end_hint = int(locator.get("line_end_hint") or start_hint or 0)
    if len(candidates) > 1 and start_hint:
        narrowed = [
            row
            for row in candidates
            if int(row.get("line_start") or 0) <= end_hint and int(row.get("line_end") or 0) >= start_hint
        ]
        if narrowed:
            candidates = narrowed
            matched_by.append("line_hint")
    occurrence = locator.get("occurrence")
    if occurrence is not None:
        try:
            occurrence_index = int(occurrence)
        except (TypeError, ValueError) as exc:
            raise ManuscriptRevisionError("occurrence must be a positive integer.") from exc
        if occurrence_index < 1 or occurrence_index > len(candidates):
            raise ManuscriptRevisionError("stale_target: occurrence is outside the current candidate set.")
        candidates = [candidates[occurrence_index - 1]]
        matched_by.append("occurrence")
    if len(candidates) != 1:
        raise ManuscriptRevisionError(
            "ambiguous_target: stable locator resolves to multiple paragraphs; add paragraph_id, expected_sha256, or occurrence."
        )
    target = dict(candidates[0])
    target.update(
        {
            "status": "resolved",
            "matched_by": matched_by,
            "line_drift": bool(
                start_hint
                and (
                    int(target.get("line_start") or 0) != start_hint
                    or int(target.get("line_end") or 0) != end_hint
                )
            ),
            "text": _source_row_text(state.path, target),
        }
    )
    return target


def _target_from_locator(
    root: Path,
    at: str | None,
    paragraph: str | None,
    *,
    expected_text: str | None = None,
    expected_sha256: str | None = None,
    occurrence: int | None = None,
) -> dict[str, Any]:
    locator: dict[str, Any] = {
        "paragraph_id": paragraph,
        "expected_text": expected_text,
        "expected_sha256": expected_sha256,
        "occurrence": occurrence,
    }
    if at:
        match = re.fullmatch(r"(.+):(\d+)(?:-(\d+))?", at.strip())
        if not match:
            raise ManuscriptRevisionError("Line target must use file:start-end.")
        locator.update(
            {
                "file": match.group(1).replace("\\", "/"),
                "line_start_hint": int(match.group(2)),
                "line_end_hint": int(match.group(3) or match.group(2)),
            }
        )
    return resolve_manuscript_revision_target(root, locator, refresh_source_map=False)


def _classify_detailed(
    section: str,
    instruction: str,
    content: str,
    explicit: str | None = None,
) -> CompletionClassification:
    return classify_completion_change(
        project_path=None,
        section=section,
        instruction=instruction,
        content=content,
        explicit=explicit,
        enforcement_mode="strict",
    )


def _classify(section: str, instruction: str, content: str, explicit: str | None = None) -> tuple[str, list[str], bool]:
    classification = _classify_detailed(section, instruction, content, explicit)
    change_class = classification.effective_change_class
    if classification.decision in {"classification_refinement_required", "classification_mismatch"}:
        explicit_change_class = str(explicit or "").strip().lower()
        if explicit_change_class == "scientific_evidence_change":
            change_class = normalize_change_class(explicit_change_class)
        else:
            change_class = classification.inferred_change_class
    stale = affected_stages_for_class(change_class, source_stage=SECTION_STAGES.get(section, section))
    citation_bearing = change_class in {
        "citation_change",
        "claim_boundary_change",
        "result_interpretation_change",
        "figure_change",
        "metrics_change",
        "run_change",
        "method_change",
        "data_change",
        "cohort_change",
        "research_plan_change",
    } or bool(re.search(r"\\cite\w*\{", content))
    return change_class, stale, citation_bearing


def _apply_operation(text: str, block: dict[str, Any], operation: str, content: str) -> str:
    lines = text.splitlines(keepends=True)
    start, end = int(block["line_start"]) - 1, int(block["line_end"])
    value = content
    if value and not value.endswith("\n"):
        value += "\n"
    if operation == "replace":
        return "".join(lines[:start]) + value + "".join(lines[end:])
    if operation == "delete":
        return "".join(lines[:start]) + "".join(lines[end:])
    if operation == "insert_before":
        return "".join(lines[:start]) + value + "".join(lines[start:])
    if operation == "insert_after":
        return "".join(lines[:end]) + value + "".join(lines[end:])
    raise ManuscriptRevisionError(f"Unsupported revision operation: {operation}")


def _build_revision_preview_pdf(root: Path, request: dict[str, Any], proposed: str, revision_dir: Path) -> dict[str, Any]:
    main_tex = root / "latex" / "main.tex"
    library = root / "latex" / "library.bib"
    if not main_tex.is_file() or not library.is_file():
        return {"status": "not_available", "reason": "Assemble LaTeX before requesting a PDF revision preview.", "pdf": None}
    from .latex_assembly import _find_latex_executable

    engine = _find_latex_executable(["xelatex", "xelatex.exe", "pdflatex", "pdflatex.exe"])
    if not engine:
        return {"status": "skipped", "reason": "No local LaTeX engine is available.", "pdf": None}
    preview_dir = revision_dir / "preview_build"
    sections_dir = preview_dir / "sections"
    sections_dir.mkdir(parents=True, exist_ok=True)
    for section in SECTION_SOURCES:
        source = root / "latex" / "sections" / f"{section}.tex"
        if source.is_file():
            shutil.copyfile(source, sections_dir / source.name)
    target_section = str(request.get("section") or "")
    if target_section:
        (sections_dir / f"{target_section}.tex").write_text(proposed, encoding="utf-8")
    preview_main = main_tex.read_text(encoding="utf-8-sig")
    preview_main = preview_main.replace(
        "\\begin{document}",
        "\\graphicspath{{../../../../}{../../../../results/figures/}{../../../../results/}}\n\\begin{document}",
        1,
    )
    (preview_dir / "main.tex").write_text(preview_main, encoding="utf-8")
    shutil.copyfile(library, preview_dir / "library.bib")
    for bst in (root / "latex").glob("*.bst"):
        shutil.copyfile(bst, preview_dir / bst.name)
    commands: list[dict[str, Any]] = []

    def run(command: list[str]) -> int:
        completed = subprocess.run(
            command,
            cwd=preview_dir,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=120,
            check=False,
        )
        commands.append({"command": command, "returncode": completed.returncode, "stdout": completed.stdout[-4000:], "stderr": completed.stderr[-4000:]})
        return completed.returncode

    try:
        code = run([engine, "-interaction=nonstopmode", "-halt-on-error", "main.tex"])
        aux = preview_dir / "main.aux"
        if code == 0 and aux.is_file() and "\\bibdata" in aux.read_text(encoding="utf-8", errors="ignore"):
            bibtex = _find_latex_executable(["bibtex", "bibtex.exe"])
            if bibtex:
                code = run([bibtex, "main"])
        if code == 0:
            code = run([engine, "-interaction=nonstopmode", "-halt-on-error", "main.tex"])
        if code == 0:
            code = run([engine, "-interaction=nonstopmode", "-halt-on-error", "main.tex"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        commands.append({"error": str(exc)})
        code = 1
    log = revision_dir / "revision_preview.compile.json"
    _write_json(log, {"status": "passed" if code == 0 else "failed", "engine": engine, "commands": commands})
    built = preview_dir / "main.pdf"
    target = revision_dir / "revision_preview.pdf"
    if code == 0 and built.is_file():
        shutil.copyfile(built, target)
        return {"status": "passed", "pdf": str(target.relative_to(root)).replace("\\", "/"), "compile_log": str(log.relative_to(root)).replace("\\", "/")}
    return {"status": "failed", "reason": "LaTeX preview compilation failed; inspect the compile log.", "pdf": None, "compile_log": str(log.relative_to(root)).replace("\\", "/")}


def preview_manuscript_revision(
    project: str | Path,
    instruction: str,
    *,
    at: str | None = None,
    paragraph: str | None = None,
    content_file: str | Path | None = None,
    operation: str = "replace",
    mode: str = "instruction_to_codex",
    change_class: str | None = None,
    expected_text: str | None = None,
    expected_text_file: str | Path | None = None,
    expected_sha256: str | None = None,
    occurrence: int | None = None,
) -> dict[str, Any]:
    state = load_project(project)
    evidence_snapshot_id = _validated_evidence_snapshot_id(state.path)
    if expected_text and expected_text_file:
        raise ManuscriptRevisionError("Use either expected_text or expected_text_file, not both.")
    if expected_text_file:
        try:
            expected_path = resolve_confined_path(state.path, expected_text_file, must_exist=True)
        except BoundaryViolation as exc:
            raise ManuscriptRevisionError("Expected-text file must stay inside the project directory.") from exc
        expected_text = expected_path.read_text(encoding="utf-8-sig")
    target = _target_from_locator(
        state.path,
        at,
        paragraph,
        expected_text=expected_text,
        expected_sha256=expected_sha256,
        occurrence=occurrence,
    )
    canonical = state.path / str(target["canonical_file"])
    current = canonical.read_text(encoding="utf-8-sig")
    block = next((item for item in _paragraphs(current) if item["line_start"] == target["line_start"] and item["line_end"] == target["line_end"]), None)
    if not block or _sha_text(block["text"]) != target.get("before_hash"):
        raise ManuscriptRevisionError("Target paragraph changed after source-map generation; rebuild and preview again.")
    content = ""
    if content_file:
        try:
            content_path = resolve_confined_path(state.path, content_file, must_exist=True)
        except BoundaryViolation as exc:
            raise ManuscriptRevisionError("Revision content file must stay inside the project directory.") from exc
        content = content_path.read_text(encoding="utf-8-sig")
    if mode == "exact_text" and not content_file:
        raise ManuscriptRevisionError("exact_text mode requires --content-file.")
    classification = _classify_detailed(str(target["section"]), instruction, content, change_class)
    effective_change_class = classification.effective_change_class
    computed_stale_scope = list(classification.stale_scope)
    if classification.decision == "classification_mismatch":
        computed_stale_scope = affected_stages_for_class(
            classification.inferred_change_class,
            source_stage=SECTION_STAGES.get(str(target["section"]), str(target["section"])),
        )
    citation_bearing = effective_change_class in {
        "citation_change",
        "claim_boundary_change",
        "result_interpretation_change",
        "figure_change",
        "metrics_change",
        "run_change",
        "method_change",
        "data_change",
        "cohort_change",
        "research_plan_change",
    } or bool(re.search(r"\\cite\w*\{", content))
    seed = f"{target['paragraph_id']}|{target['before_hash']}|{instruction}|{operation}|{len(_read_json(state.path / WORKSPACE_PATH).get('requests') or [])}"
    request_id = "revision:" + hashlib.sha256(seed.encode()).hexdigest()[:16]
    revision_dir = state.path / REVISION_ROOT / request_id.replace(":", "_")
    revision_dir.mkdir(parents=True, exist_ok=True)
    proposed = _apply_operation(current, block, operation, content) if content_file else current
    diff = "".join(difflib.unified_diff(current.splitlines(keepends=True), proposed.splitlines(keepends=True), fromfile=str(target["canonical_file"]), tofile=str(target["canonical_file"])))
    (revision_dir / "before.tex").write_text(current, encoding="utf-8")
    (revision_dir / "proposed.tex").write_text(proposed, encoding="utf-8")
    (revision_dir / "preview.diff").write_text(diff, encoding="utf-8")
    request = {
        "schema_version": "dpl.revision_request.v1",
        "revision_id": request_id,
        "target_file": target["file"],
        "canonical_file": target["canonical_file"],
        "target_line_start": target["line_start"],
        "target_line_end": target["line_end"],
        "paragraph_id": target["paragraph_id"],
        "section": target["section"],
        "operation": operation,
        "mode": mode,
        "user_instruction": instruction,
        "exact_user_text": content if mode == "exact_text" else None,
        "replacement_content": content if content_file else None,
        "affected_claims": list(target.get("evidence_ids") or []),
        "added_references": sorted(set(_anchors(content).get("citations") or []) - set(target.get("anchors", {}).get("citations") or [])),
        "expected_before_hash": target["before_hash"],
        "expected_file_hash": _sha_text(current),
        "change_class": effective_change_class,
        "legacy_change_class": change_class,
        "canonical_change_class": classification.canonical_change_class,
        "effective_change_class": effective_change_class,
        "inferred_change_class": classification.inferred_change_class,
        "classification_decision": classification.decision,
        "classification_source": classification.classification_source,
        "enforcement_mode": classification.enforcement_mode,
        "would_block_in_strict": classification.would_block_in_strict,
        "scientific_semantics_changed": classification.scientific_semantics_changed,
        "evidence_validation": classification.evidence_validation,
        "rejection_codes": classification.rejection_codes,
        "evidence_snapshot_id": evidence_snapshot_id,
        "required_gates": computed_stale_scope,
        "computed_stale_scope": computed_stale_scope,
        "citation_bearing": citation_bearing,
        "preview_status": (
            classification.decision
            if classification.decision in {"classification_mismatch", "classification_refinement_required"}
            else ("ready" if content_file else "codex_patch_required")
        ),
        "user_acceptance": False,
        "diff_path": f"{REVISION_ROOT}/{revision_dir.name}/preview.diff",
        "before_path": f"{REVISION_ROOT}/{revision_dir.name}/before.tex",
        "proposed_path": f"{REVISION_ROOT}/{revision_dir.name}/proposed.tex",
        "rollback_point": target["before_hash"],
    }
    request["pdf_preview"] = _build_revision_preview_pdf(state.path, request, proposed, revision_dir) if content_file else {"status": "pending_codex_patch", "pdf": None}
    _write_json(revision_dir / "revision_request.json", request)
    workspace = _read_json(state.path / WORKSPACE_PATH)
    requests = [item for item in workspace.get("requests") or [] if isinstance(item, dict) and item.get("revision_id") != request_id]
    requests.append({"revision_id": request_id, "request_path": f"{REVISION_ROOT}/{revision_dir.name}/revision_request.json", "status": request["preview_status"]})
    _write_json(state.path / WORKSPACE_PATH, {"schema_version": "dpl.revision_workspace.v1", "requests": requests, "pending_requests": [item for item in requests if item.get("status") != "applied"]})
    return {"status": request["preview_status"], "revision_id": request_id, "request": f"{REVISION_ROOT}/{revision_dir.name}/revision_request.json", "diff": request["diff_path"], "pdf_preview": request["pdf_preview"], "change_class": effective_change_class, "stale_scope": computed_stale_scope, "classification_decision": classification.decision}


def _request(root: Path, request_id: str) -> tuple[Path, dict[str, Any]]:
    path = root / REVISION_ROOT / request_id.replace(":", "_") / "revision_request.json"
    payload = _read_json(path)
    if not payload:
        raise ManuscriptRevisionError(f"Revision request does not exist: {request_id}")
    return path, payload


def _update_revision_workspace_status(root: Path, revision_id: str, status: str) -> None:
    workspace = _read_json(root / WORKSPACE_PATH)
    requests = []
    for item in workspace.get("requests") or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        if row.get("revision_id") == revision_id:
            row["status"] = status
        requests.append(row)
    _write_json(
        root / WORKSPACE_PATH,
        {
            "schema_version": "dpl.revision_workspace.v1",
            "requests": requests,
            "pending_requests": [item for item in requests if item.get("status") not in {"applied", "rolled_back", "discarded"}],
        },
    )


def _synchronize_revision_workspace(root: Path) -> None:
    workspace_path = root / WORKSPACE_PATH
    workspace = _read_json(workspace_path)
    if not workspace and not (root / REVISION_ROOT).exists():
        return
    requests = []
    for item in workspace.get("requests") or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        request_path = root / str(row.get("request_path") or "")
        request = _read_json(request_path)
        if request.get("preview_status"):
            row["status"] = str(request["preview_status"])
        requests.append(row)
    _write_json(
        workspace_path,
        {
            "schema_version": "dpl.revision_workspace.v1",
            "requests": requests,
            "pending_requests": [item for item in requests if item.get("status") not in {"applied", "rolled_back", "discarded"}],
        },
    )


def apply_manuscript_revision(project: str | Path, request_id: str) -> dict[str, Any]:
    state = load_project(project)
    request_path, request = _request(state.path, request_id)
    classification_decision = str(request.get("classification_decision") or "")
    if classification_decision in {"classification_mismatch", "classification_refinement_required"}:
        if str(request.get("legacy_change_class") or "").strip().lower() == "scientific_evidence_change" or str(request.get("effective_change_class") or "") in {
            "data_change",
            "method_change",
            "run_change",
            "figure_change",
            "metrics_change",
            "cohort_change",
            "research_plan_change",
        }:
            raise ManuscriptRevisionError("A prose patch cannot apply a data/method/run/core-figure change. Reopen evidence or create a clean project version.")
        raise ManuscriptRevisionError("Revision classification requires refinement before acceptance.")
    if request.get("preview_status") != "ready" or request.get("replacement_content") is None:
        raise ManuscriptRevisionError("Revision requires a complete preview before acceptance.")
    current_snapshot_id = _validated_evidence_snapshot_id(state.path)
    expected_snapshot_id = str(request.get("evidence_snapshot_id") or "")
    if current_snapshot_id != expected_snapshot_id:
        raise ManuscriptRevisionError(
            "The promoted evidence snapshot changed after revision preview; rebuild the source map and preview against the current evidence version."
        )
    change_spec = change_class_spec(str(request.get("change_class") or "prose_only"))
    if change_spec.reopen_evidence or change_spec.rerun_science:
        raise ManuscriptRevisionError("A prose patch cannot apply a data/method/run/core-figure change. Reopen evidence or create a clean project version.")
    build_manuscript_source_map(state.path)
    target = _target_from_locator(state.path, None, str(request["paragraph_id"]))
    canonical = state.path / str(request["canonical_file"])
    current = canonical.read_text(encoding="utf-8-sig")
    blocks = _paragraphs(current)
    block = next((item for item in blocks if _sha_text(item["text"]) == request.get("expected_before_hash")), None)
    if block is None:
        raise ManuscriptRevisionError("Paragraph hash changed or moved ambiguously after preview; no edit was applied.")
    after = _apply_operation(current, block, str(request["operation"]), str(request.get("replacement_content") or ""))
    before_hash, after_hash = _sha_text(current), _sha_text(after)
    backup = request_path.parent / "before_applied.tex"
    backup.write_text(current, encoding="utf-8")
    canonical.write_text(after, encoding="utf-8")
    projection = state.path / str(request["target_file"])
    projection.parent.mkdir(parents=True, exist_ok=True)
    projection.write_text(after, encoding="utf-8")
    stage = SECTION_STAGES[str(target["section"])]
    update_stage_status(state.path, stage, "draft")
    stale = mark_stages_stale(state.path, [item for item in request.get("required_gates") or [] if item in load_project(state.path).metadata.get("stages", {}) and item != stage])
    if request.get("citation_bearing"):
        _write_json(state.path / "citation_audit" / "stale_marker.json", {"revision_id": request_id, "after_hash": after_hash, "reason": "citation-bearing manuscript revision must be audited after acceptance"})
    if change_spec.rerun_review:
        _write_json(state.path / "quality_checks" / "blind_reviews" / "stale_marker.json", {"revision_id": request_id, "after_hash": after_hash, "reason": "scientific interpretation changed"})
    if request.get("mode") == "exact_text":
        locks = _read_json(state.path / LOCKS_PATH)
        rows = [item for item in locks.get("locks") or [] if isinstance(item, dict) and item.get("revision_id") != request_id]
        applied_text = str(request.get("exact_user_text") or "")
        if applied_text and not applied_text.endswith("\n"):
            applied_text += "\n"
        rows.append({"revision_id": request_id, "paragraph_id": request["paragraph_id"], "section": target["section"], "exact_text_sha256": _sha_text(applied_text), "active": True})
        _write_json(state.path / LOCKS_PATH, {"schema_version": "dpl.user_locks.v1", "locks": rows})
    request.update({"preview_status": "applied", "user_acceptance": True, "applied_at": utc_now(), "before_file_hash": before_hash, "after_file_hash": after_hash, "stale_scope_applied": stale, "rollback_file": str(backup.relative_to(state.path)).replace("\\", "/")})
    _write_json(request_path, request)
    _update_revision_workspace_status(state.path, request_id, "applied")
    append_jsonl_locked(state.path / REVISION_LEDGER, {"schema_version": "dpl.revision_ledger.v1", "revision_id": request_id, "recorded_at": utc_now(), "target": request["canonical_file"], "before_hash": before_hash, "after_hash": after_hash, "change_class": request["change_class"], "stale_scope": stale, "rollback_file": request["rollback_file"]})
    build_manuscript_source_map(state.path)
    return {"status": "applied", "revision_id": request_id, "before_hash": before_hash, "after_hash": after_hash, "stale_scope": stale, "next_commands": _next_revision_commands(state.path, request)}


def _next_revision_commands(root: Path, request: dict[str, Any]) -> list[str]:
    commands = [f'python -m draftpaper_cli.cli assemble-latex --project "{root}" --compile-pdf']
    if request.get("citation_bearing"):
        commands.append(f'python -m draftpaper_cli.cli audit-citations --project "{root}" --final')
    commands.extend([f'python -m draftpaper_cli.cli validate-bibliography --project "{root}"', f'python -m draftpaper_cli.cli quality-check --project "{root}"'])
    return commands


def rollback_manuscript_revision(project: str | Path, revision_id: str) -> dict[str, Any]:
    state = load_project(project)
    request_path, request = _request(state.path, revision_id)
    if request.get("preview_status") != "applied":
        raise ManuscriptRevisionError("Only an applied revision can be rolled back.")
    canonical = state.path / str(request["canonical_file"])
    current = canonical.read_text(encoding="utf-8-sig")
    if _sha_text(current) != request.get("after_file_hash"):
        raise ManuscriptRevisionError("Current section differs from the accepted revision; refusing destructive rollback.")
    backup = state.path / str(request["rollback_file"])
    before = backup.read_text(encoding="utf-8-sig")
    canonical.write_text(before, encoding="utf-8")
    (state.path / str(request["target_file"])).write_text(before, encoding="utf-8")
    request.update({"preview_status": "rolled_back", "rolled_back_at": utc_now(), "rollback_after_hash": _sha_text(before)})
    _write_json(request_path, request)
    _update_revision_workspace_status(state.path, revision_id, "rolled_back")
    locks = _read_json(state.path / LOCKS_PATH)
    for item in locks.get("locks") or []:
        if isinstance(item, dict) and item.get("revision_id") == revision_id:
            item["active"] = False
    _write_json(state.path / LOCKS_PATH, locks or {"schema_version": "dpl.user_locks.v1", "locks": []})
    append_jsonl_locked(state.path / REVISION_LEDGER, {"schema_version": "dpl.revision_ledger.v1", "revision_id": revision_id, "recorded_at": utc_now(), "event": "rollback", "after_hash": _sha_text(before)})
    build_manuscript_source_map(state.path)
    return {"status": "rolled_back", "revision_id": revision_id, "restored_hash": _sha_text(before)}


def set_manuscript_metadata(project: str | Path, input_path: str | Path) -> dict[str, Any]:
    state = load_project(project)
    source = Path(input_path).expanduser().resolve()
    text = source.read_text(encoding="utf-8-sig")
    payload = json.loads(text) if source.suffix.lower() == ".json" else yaml.safe_load(text)
    if not isinstance(payload, dict):
        raise ManuscriptRevisionError("Manuscript metadata input must be a JSON/YAML object.")
    allowed = {
        "title", "short_title", "abstract", "keywords", "authors", "affiliations", "corresponding_author", "email", "orcid",
        "credit_contributions", "acknowledgments", "funding", "data_availability",
        "code_availability", "competing_interests", "ethics_consent", "supplementary_material",
        "repository_links", "doi_links", "figure_captions",
    }
    unknown = sorted(set(payload) - allowed)
    if unknown:
        raise ManuscriptRevisionError("Unknown manuscript metadata fields: " + ", ".join(unknown))
    if payload.get("authors") and not isinstance(payload["authors"], list):
        raise ManuscriptRevisionError("authors must be a list of structured author objects.")
    if payload.get("figure_captions") is not None:
        captions = payload["figure_captions"]
        if not isinstance(captions, dict) or not all(
            str(key).strip() and isinstance(value, str) and value.strip()
            for key, value in captions.items()
        ):
            raise ManuscriptRevisionError("figure_captions must map stable figure IDs or paths to non-empty caption strings.")
    if payload.get("abstract"):
        registry = _read_json(state.path / "writing" / "scientific_evidence_registry.json")
        report = validate_section_writing("abstract", str(payload["abstract"]), registry)
        if report.get("decision") != "pass":
            details = "; ".join(str(item.get("detail") or item.get("kind")) for item in report.get("issues") or [])
            raise ManuscriptRevisionError("Abstract evidence contract failed: " + details)
    target = state.path / METADATA_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    existing = yaml.safe_load(target.read_text(encoding="utf-8-sig")) if target.is_file() else {}
    if not isinstance(existing, dict):
        existing = {}
    merged = {**existing, **payload}
    target.write_text(yaml.safe_dump(merged, allow_unicode=True, sort_keys=False), encoding="utf-8")
    stale = mark_stages_stale(state.path, [stage for stage in ("latex", "quality_checks") if stage in state.metadata.get("stages", {})])
    return {
        "status": "written",
        "metadata": METADATA_PATH,
        "fields": sorted(payload),
        "preserved_fields": sorted(set(existing) - set(payload)),
        "stale_scope": stale,
    }


def _custom_reference_record(payload: dict[str, Any]) -> dict[str, Any]:
    from .references import extract_year

    required = ("citation_key", "title", "authors", "year", "evidence_notes")
    missing = [field for field in required if payload.get(field) in (None, "", [])]
    if missing:
        raise ManuscriptRevisionError("Custom reference is missing: " + ", ".join(missing))
    key = payload["citation_key"]
    if not isinstance(key, str) or not re.fullmatch(r"[^\s{}(),\\@%=#\x00-\x1f]+", key):
        raise ManuscriptRevisionError("Invalid custom reference citation key")
    title, authors, note = (payload[key] for key in ("title", "authors", "evidence_notes"))
    year = extract_year(payload["year"])
    if (not isinstance(title, str) or not title.strip() or not isinstance(note, str) or not note.strip()
            or not isinstance(authors, list) or not all(isinstance(author, str) and author.strip() for author in authors)
            or year == "n.d."):
        raise ManuscriptRevisionError("Custom reference requires a title, authors, publication year and evidence notes")
    contexts = payload.get("search_contexts") or payload.get("intended_sections") or ["introduction", "discussion"]
    if not isinstance(contexts, list) or not all(isinstance(value, str) and value.strip() for value in contexts):
        raise ManuscriptRevisionError("Custom reference sections must be a list of nonempty names")
    doi = str(payload.get("doi") or "").strip()
    entry_type = str(payload.get("entry_type") or ("article" if payload.get("journal") else "misc")).strip().lower()
    if not re.fullmatch(r"[a-z]+", entry_type):
        raise ManuscriptRevisionError("Invalid custom reference BibTeX entry type")
    if type(payload.get("evidence_only", False)) is not bool:
        raise ManuscriptRevisionError("evidence_only must be a boolean")
    return {
        "bibtex_key": key, "title": title.strip(), "authors": [author.strip() for author in authors], "year": year,
        "publication": str(payload.get("journal") or "").strip(), "doi": doi,
        "url": str(payload.get("url") or (f"https://doi.org/{doi}" if doi else "")).strip(),
        "abstract": str(payload.get("abstract") or "").strip(), "evidence_notes": note.strip(),
        "bibtex_entry_type": entry_type, "search_contexts": list(dict.fromkeys(value.strip().lower() for value in contexts)),
        "source": "user_curated", "source_type": "manual", "reference_origin": "manual", "retained": True,
        "selection_policy": "user_curated_preserve", "volume": payload.get("volume"),
        "issue": payload.get("issue"), "pages_or_article_number": payload.get("pages_or_article_number") or payload.get("pages"),
        "publisher": payload.get("publisher"), "booktitle": payload.get("booktitle"),
        "eprint": payload.get("eprint"), "archive_prefix": payload.get("archive_prefix"),
        "primary_class": payload.get("primary_class"),
        **({"arxiv_id": str(payload["eprint"]).strip()} if payload.get("eprint")
           and str(payload.get("archive_prefix") or "").casefold() == "arxiv" else {}),
    }


def _same_custom_reference(current: dict[str, Any], supplied: dict[str, Any]) -> bool:
    left = dict(alias.split(":", 1) for alias in identity_aliases(current))
    right = dict(alias.split(":", 1) for alias in identity_aliases(supplied))
    overlap = left.keys() & right.keys()
    if any(left[key] != right[key] for key in overlap):
        return False
    if overlap:
        return True
    fields = ("title", "authors", "year")
    return canonical_work_id({key: current.get(key) for key in fields}) == canonical_work_id(
        {key: supplied.get(key) for key in fields}
    )


def _legacy_bib_record(entry: dict[str, Any]) -> dict[str, Any]:
    from .bibliography import _plain_title
    from .references import extract_year

    return {
        "bibtex_key": str(entry["ID"]), "title": _plain_title(entry.get("title")),
        "authors": re.split(r"\s+and\s+", str(entry.get("author") or ""), flags=re.I),
        "year": extract_year(entry.get("year")), "publication": str(entry.get("journal") or ""),
        "doi": str(entry.get("doi") or ""), "url": str(entry.get("url") or ""),
        "bibtex_entry_type": str(entry.get("ENTRYTYPE") or "misc"), "source": "user_curated",
        "source_type": "manual", "reference_origin": "manual", "retained": True,
    }


@literature_write
def add_custom_reference(project: str | Path, input_path: str | Path) -> dict[str, Any]:
    from .bibliography import _bib_entries
    from .literature_repository import replace_literature_records
    from .references import (
        _load_existing_literature_items,
        _write_citation_evidence,
        citation_evidence_rows,
        generate_bibtex,
        normalize_reference_items,
        write_literature_html_summaries,
    )

    state = load_project(project)
    verify_literature_commit(state.path)
    source = Path(input_path).expanduser().resolve()
    limit = 1024 * 1024
    with source.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ManuscriptRevisionError("Custom reference input exceeds 1 MiB")
    raw_payload = json.loads(raw.decode("utf-8-sig"))
    payloads = raw_payload if isinstance(raw_payload, list) else [raw_payload]
    if not payloads or not all(isinstance(payload, dict) for payload in payloads):
        raise ManuscriptRevisionError("Custom reference input must be a JSON object or a non-empty list of objects.")
    references = state.path / "references"
    bib_path = references / "library.bib"
    bib = bib_path.read_text(encoding="utf-8-sig") if bib_path.is_file() else ""
    items = _load_existing_literature_items(references)
    entries = _bib_entries(bib_path)
    bib_rows = {str(entry.get("ID") or "").casefold(): entry for entry in entries}
    if "" in bib_rows or len(bib_rows) != len(entries):
        raise ManuscriptRevisionError("The existing bibliography contains ambiguous citation keys; repair it first")
    item_index: dict[str, dict[str, Any]] = {}
    for item in items:
        key = str(item.get("bibtex_key") or item.get("citation_key") or "").casefold()
        if key:
            if key in item_index:
                raise ManuscriptRevisionError("The existing literature records contain ambiguous citation keys")
            item_index[key] = item
    legacy_bib = bool(bib.strip()) and not any((references / name).exists() or (references / name).is_symlink() for name in (
        "literature_work_registry.json", "literature_snapshot.json", "review/model.json", "review/reading_batch.json",
    ))
    if not legacy_bib and bib_rows.keys() != item_index.keys():
        raise ManuscriptRevisionError("The bibliography and Core records differ; reconcile them before adding a reference")
    citation_keys: list[str] = []
    evidence_only_keys: list[str] = []
    new_records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for payload in payloads:
        supplied = _custom_reference_record(payload)
        key = supplied["bibtex_key"]
        lookup = key.casefold()
        if lookup in seen:
            raise ManuscriptRevisionError(f"Custom reference input repeats citation key: {key}")
        seen.add(lookup)
        citation_keys.append(key)
        current = item_index.get(lookup)
        legacy_entry = bib_rows.get(lookup)
        if payload.get("evidence_only"):
            if current is None and legacy_entry is not None:
                current = _legacy_bib_record(legacy_entry)
                items.append(current)
                item_index[lookup] = current
            if current is None:
                raise ManuscriptRevisionError(f"evidence_only requires an existing citation key: {key}")
            if current.get("bibtex_key", current.get("citation_key")) != key or not _same_custom_reference(current, supplied):
                raise ManuscriptRevisionError(f"Custom reference identity conflicts with the existing citation key: {key}")
            note = supplied["evidence_notes"]
            previous = current.get("evidence_notes") or ""
            if not isinstance(previous, str):
                raise ManuscriptRevisionError(f"Existing evidence notes for {key} are not text; repair them before appending")
            if f"\n\n{note}\n\n" not in f"\n\n{previous.strip()}\n\n":
                current["evidence_notes"] = "\n\n".join(filter(None, (previous, note)))
            current["search_contexts"] = list(dict.fromkeys([
                *(current.get("search_contexts") or [current.get("search_context") or "idea"]),
                *supplied["search_contexts"],
            ]))
            evidence_only_keys.append(key)
            continue
        if current is not None or legacy_entry is not None:
            raise ManuscriptRevisionError(f"Citation key already exists: {key}")
        if any(_same_custom_reference(item, supplied) for item in items) or any(
            _same_custom_reference(_legacy_bib_record(entry), supplied)
            for entry_key, entry in bib_rows.items() if entry_key not in item_index
        ):
            raise ManuscriptRevisionError(f"This work already has a citation key; cannot add another: {key}")
        item_index[lookup] = supplied
        items.append(supplied)
        new_records.append(supplied)
    marker = "citation_audit/stale_marker.json"
    register_literature_outputs(state.path, (marker,))
    if legacy_bib:
        # Preserve an as-yet-unmigrated author's BibTeX, including declarations and unprojected entries.
        if new_records:
            atomic_write_text(bib_path, bib.rstrip() + "\n\n" + generate_bibtex(new_records))
        atomic_write_json(references / "literature_items.json", items)
        _write_citation_evidence(references / "citation_evidence.csv", citation_evidence_rows(normalize_reference_items(items)))
        write_literature_html_summaries(references, items)
        build_reference_registry(state.path)
        projection = {}
    else:
        projection = replace_literature_records(state.path, items)
    if new_records:
        update_stage_status(state.path, "references", "draft")
    stale = mark_stages_stale(
        state.path,
        [stage for stage in ("citation_audit", "latex", "quality_checks") if stage in state.metadata.get("stages", {})],
    )
    atomic_write_json(state.path / marker, {
        "reason": "custom reference evidence added",
        "citation_keys": citation_keys,
        "evidence_only_keys": evidence_only_keys,
    })
    return {
        "status": "added" if new_records else "evidence_registered",
        "citation_key": citation_keys[0] if len(citation_keys) == 1 else None,
        "citation_keys": citation_keys,
        "reference_registry": "references/reference_registry.json",
        "library_update": "legacy_bibtex" if legacy_bib else "canonical",
        **{key: projection[key] for key in ("review_publication", "review_index", "detail_index") if key in projection},
        "stale_scope": stale,
        "next_command": "preview-manuscript-revision",
    }


def prepare_revision_from_task(project: str | Path, task: str) -> dict[str, Any]:
    state = load_project(project)
    queue = _read_json(state.path / REVIEW_QUEUE)
    item = next((row for row in queue.get("tasks") or [] if isinstance(row, dict) and row.get("task_id") == task), None)
    if item is None:
        raise ManuscriptRevisionError(f"Unknown review task: {task}")
    candidates = list(item.get("candidate_paragraph_ids") or [])
    if len(candidates) != 1:
        return {"status": "target_selection_required", "task": item}
    return preview_manuscript_revision(state.path, str(item.get("required_action") or item.get("detail") or "Address reviewer finding."), paragraph=candidates[0])
