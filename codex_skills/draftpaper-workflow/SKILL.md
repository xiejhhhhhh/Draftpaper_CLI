---
name: draftpaper-workflow
version: 0.43.2
description: Use when Claude Code, Codex, or another supported coding agent operates Draftpaper-loop projects through the authoritative CLI workflow and evidence gates.
---

# Draftpaper-loop Workflow

Use `draftpaper_cli` as authority. Do not directly edit project.json. Do not directly edit stage_manifest files, passports, snapshots, or ledgers.

## Control Loop

Before project changes:

```powershell
python -m draftpaper_cli.cli session-preflight --project <project>
python -m draftpaper_cli.cli status --project <project>
python -m draftpaper_cli.cli verify-next-action --project <project>
```

Stop on runtime mismatches; accept authorized updates with
`session-preflight --accept-runtime-update`.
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

Verify pypdf, XeLaTeX/pdfLaTeX, BibTeX, kpsewhich, citations and PDF output without real papers.
Use `requirements/runtime-constraints.txt`: minimal/plotting support Python 3.10-3.12;
other extras need 3.11-3.12. Research adds fulltext; agent adds MCP. MinerU, GPU,
Node.js, Java, discipline packages and browser assets are optional.

## Evidence and Literature

Fixtures/mocks/plan-only plugins test contracts, not scientific results.
Record method inputs, outputs, hashes, scope. Validate
`MetricEvidence`, `CountEvidence`, active `RunEvidenceBundle`, and
`FigureCodeTrace v2`; compare identity before values because models, cohorts,
splits, or denominators may differ.

Default `search-literature` separates primary evidence and method background
using the idea and matching blueprint. Resolve `literature_plan` gaps from context;
ask only about unresolved scope, never search unscoped. For zero primary passes,
inspect `research_scope_screening` and per-query reasons. Report methods separately;
never drop a scientific requirement.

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

Checkpoints write bilingual decision pages, `stage_audit.json`, `stage_summary.json`,
artifact manifest and confirmation request. `render-checkpoint-audit` alone writes
temporary technical HTML in `.draftpaper/render_cache/audit/`, outside the immutable package.
Do not create a project-external readability sidecar.

Research-plan review uses an immutable `HumanReviewPacket`: read with
`show-human-review-packet`, validate with `validate-research-plan-review`,
compare with `compare-research-plan-decision`, and explain reopens with
`explain-research-plan-reconfirmation`. Equivalent reviews reuse the packet;
changes to question, data role, method, cohort, split, metric, claim boundary,
or figure semantics need a new decision.

Show the decision page first, then changes, deliverables, exclusions, unresolved
issues, and confirmation meaning. Inspect only selected evidence with
`inspect-review-evidence --ref <reference>`.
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

Resolve blockers from `prepare-core-evidence-batch` before C3. For unscoped legacy
checkpoints, run `shadow-core-evidence-batch-migration` before resume or review.
Only `associate_complete_legacy_request` allows registering the authoritative
scope against an unchanged candidate/package. Pending still needs the author;
only a valid `approve/user_confirmed` receipt may resume that checkpoint.
Otherwise reconcile and prepare a new batch; keep the old packet as audit-only.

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
