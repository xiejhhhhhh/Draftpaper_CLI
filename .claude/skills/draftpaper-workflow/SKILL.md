---
name: draftpaper-workflow
version: 0.43.2
description: Use when Claude Code, Codex, or another supported coding agent operates Draftpaper-loop projects through the authoritative CLI workflow and evidence gates.
---

# Draftpaper-loop Workflow

Use `draftpaper_cli` as authority. Never infer stage order or hand-edit workflow state. Do not directly edit project.json. Do not directly edit stage_manifest files, passports, evidence snapshots, or append-only ledgers.

## Control Loop

Before project changes:

```powershell
python -m draftpaper_cli.cli session-preflight --project <project>
python -m draftpaper_cli.cli status --project <project>
python -m draftpaper_cli.cli verify-next-action --project <project>
```

After preconditions pass, accept runtime updates explicitly with
`session-preflight --accept-runtime-update`; mismatches stop workflow.
Status omits bodies; audit explicitly before release.
On `rollback_incomplete`, preserve unattributed files; inspect receipts with `doctor`.
Never blindly restore/rerun.

## Environment

Before publication, run `doctor --target publication --json`. Windows:
`tools/bootstrap_windows_environment.ps1 -Mode Check` checks Visual C++ x64,
Git, and MiKTeX. Verify remediation in temporary outputs:

```powershell
python -m draftpaper_cli verify-environment --target publication --compile-latex --output <output>
```

Checks include pypdf, XeLaTeX/pdfLaTeX, BibTeX, `kpsewhich`, citations and
non-empty PDF. Never test on real papers. MinerU, GPU,
Node.js, Java and discipline packages are optional. Use
`requirements/runtime-constraints.txt` with the selected extra. `minimal` and
`plotting` support Python 3.10-3.12; other extras need 3.11-3.12. `research`
adds fulltext; `agent` adds MCP. Browser assets are opt-in. Doctor does not
expose optional-provider secrets.

## Evidence and Literature

Fixtures/mocks/plan-only plugins test contracts, not scientific results.
Record method inputs, outputs, hashes, scope. Validate
`MetricEvidence`, `CountEvidence`, active `RunEvidenceBundle`, and
`FigureCodeTrace v2`; compare identity before values because models, cohorts,
splits, or denominators may differ.

Use the default `search-literature` plan: Core derives separate primary-evidence and
method-background queries from the current idea and matching blueprint. If `literature_plan` has gaps, first
resolve them from existing project context and use a validated query plan if needed.
Ask only about the unresolved scope; never retry with an unscoped query.
Plan readiness is not evidence readiness. If `research_scope_screening` reports no
primary pass, inspect the per-query missing anchors and task/material reasons first.
Report method-only matches separately; do not drop a required scientific condition.

`search-literature` discovers candidates through symmetric discipline/topic gates;
vendored paper-fetch resolves DOI/title/author/year and fetches evidence only on demand.
Re-score fetched content; mismatched, off-topic, ambiguous, review-required and orphan
records never enter active snapshots, citation pools, summaries or Agent context.
GitHub/Zenodo leads remain metadata-only until guarded archive approval;
never execute third-party code during enrichment.

Agent decides accept/exclude/defer with reasons via `prepare-literature-admission`; humans correct. Reuse current decisions; Agent fills gaps.
Link both indexes: `references/review/index.html` (absolute path, verified PDFs, exclusions).
`rebuild-literature-index --reading-plan qa/reading_plan.json --record-reading-plan` saves scope. Check `review_publication.reading`.
Learn reads Core. `register-zotero-attachment`/`register-local-attachment` map exact PDFs; local requires reviewed SHA256; no scans.
Use `prepare-literature-analysis`/`apply-literature-analysis --binding-hash <reviewed-hash>`. `purpose: display_translation`: bind source-field hashes; preserve originals, expire stale translations. No model/API or science confirmation. `--attachment-read-budget`: default64MiB/max1GiB; no parsing.
Shared `required_parse_capabilities` verifies text/tables/formulas (8MiB/file), not branding; select that connection capability. Request missing structures from Core.
Preview held requests with `recover-literature-request`; apply its reviewed hash (unknown outcomes require `--acknowledge-duplicate-risk`), then rerun the original command with current permissions.
`request-literature-fulltext` requires network consent; review before `apply-literature-sync`.
Gate-rejected candidates need a reason and explicit override before activation.
Run `activate-literature-corpus` with that packet hash and decision manifest,
then `review-literature-coverage`. Teaching uses only the explicitly confirmed
corpus, never an inferred active directory. Show its hash-bound
`literature_confirmation_packet`, then run
`confirm-literature-corpus --packet-hash <hash>` only after human review. Its
receipt binds the canonical registry, active snapshot, and usage plan; input
changes require a fresh packet before Learn publishes literature cards.

## Human Review

New checkpoints write readable Chinese and English decision pages,
`stage_audit.json`, `stage_summary.json`, an artifact manifest, and a
confirmation request. Technical audit HTML is created only by
`render-checkpoint-audit` in `.draftpaper/render_cache/audit/`; it is temporary
and never an immutable package artifact. Do not create a project-external
readability sidecar.

Research-plan review uses an immutable `HumanReviewPacket`: read with
`show-human-review-packet`, validate with `validate-research-plan-review`,
compare with `compare-research-plan-decision`, and explain reopens with
`explain-research-plan-reconfirmation`. Equivalent reviews reuse the packet;
changes to question, data role, method, cohort, split, metric, claim boundary,
or figure semantics need a new decision.

For a checkpoint, show the readable decision page first, then its semantic
delta, deliverables, exclusions, unresolved issues, and confirmation meaning.
Use `inspect-review-evidence --ref <reference>` only for selected evidence.
`show-checkpoint-summary`, `render-checkpoint-audit`,
`validate-checkpoint-readability`, and `shadow-checkpoint-v6` are read-only.

`checkpoint` constructs the packet; `resume` consumes a valid receipt. Agent
approval requires active hash-bound delegation and records `agent_approved`,
never `user_confirmed`. C0 may be system-acknowledged; C1 revalidates policy
and scope; C2 needs scientific-freeze permission and an independent reviewer.
C3 scientific routes, claims, plugin promotion, licenses, author identity,
final manuscript, and release remain human-only. For C3 delivery, query
`pending-checkpoint-notification` with the request and stable consumer ID; show
the returned page, then acknowledge only after display. Acknowledgement records
delivery only (`decision_status=pending`), never scientific approval; an
already-delivered notice must not be repeated.

Before C3, use `prepare-core-evidence-batch` and resolve readiness blockers.
For a legacy checkpoint without batch scope, inspect
`shadow-core-evidence-batch-migration` before any resume, confirmation, or Agent
review. If it reports `associate_complete_legacy_request`, register the full
authoritative scope with `prepare-core-evidence-batch`; this may seal the
unchanged request association without rewriting the checkpoint event. Reuse
only a complete, unchanged package/candidate; pending still needs author
confirmation, and only a valid `approve/user_confirmed` receipt may resume that
same checkpoint. Never reuse rejected, refinement, Agent, or system decisions.
If scope or identity is incomplete/mismatched, reconcile fully and prepare a
new batch; retain the old packet as audit-only.

## Stage Order

CLI-owned sequence: `create-project`, `search-literature`,
`resolve-journal-template`, `generate-plan`, `collect-method-plan`,
`verify-methods`, `assess-result-validity`, `inventory-results`,
`write-results`, `write-introduction`, `write-methods`, `write-discussion`,
`assemble-latex`, and `quality-check`. When references change, regenerate the
affected plan and writing. When results change, reopen core evidence and
regenerate Results and downstream sections; audit drift for full stale scope.

## Evidence and Revision

Use `prepare-evidence-rebind`/`apply-evidence-rebind` for legacy outputs;
`author_edit` previews stay unreconciled until reconciliation. A semantic
revision can be applied only after a C3 user-confirmation page displays the
same frozen candidate SHA-256 and produces a candidate-bound receipt. Final
promotion requires the exact candidate hash, parent baseline ID, and immutable
user receipt ID; never hand-write a receipt or reuse one from an older
candidate.
