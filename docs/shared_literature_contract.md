# Core / Learn Shared Literature Integration

Status: local candidate contract, 2026-10-18; not a release or completed Learn-integration claim. [中文](shared_literature_contract.zh-CN.md)

## Independent CLI and Optional Consumer

Draftpaper-loop (Core) installs, runs and releases as an independent CLI. It does not depend on private Draftpaper_learn packages, services, licenses or directories. Without Learn, Core's own acquisition, import, parsing, scoring, basic analysis, independent review pages and scientific evidence workflow must remain available, subject to their existing dependencies, permissions and evidence gates.

The optional Learn adapter consumes Core's public contracts; Core must not import or call Learn. Sharing does not require installing Learn or completing its migration or teaching acceptance before starting Core. Core releases require acceptance of public functionality and contracts. Real Learn integration is a separate acceptance track: unfinished integration must not be advertised as ready, but does not by itself block an otherwise qualified independent Core release. The complete cross-product plan still requires its original integration DoD; an independent release does not complete that plan.

Local candidate acceptance covers two separate environments: Core has no Learn package, and the private consumer has no Core package, invoking only the explicitly selected Core Python CLI. On 2026-10-18, all 1,780 packaged files in Core candidate `3F4369FD…` matched source before and after standalone acceptance, including declared-dependency installation, 13 schemas, 295 commands and three-discipline offline flows. Earlier fixed private-wheel checks separately passed registration, one parse, replay and the reading handoff while preserving originals and Core metadata; material readiness does not promote historical interpretations or scientific confirmation. Each result proves its tested source snapshot and version pair, not the entire private runtime, all platforms or the complete DoD. Private acceptance is not a prerequisite for installing Core.

Candidate `3F4369FD…` includes command-local ownership, revocable observation scopes and reserved namespace handling. Earlier `BD83C26E…` results remain historical evidence only. Current local installation evidence does not replace full-suite, cross-platform, visual or optional joint acceptance.

## Ownership and Versions

### Command-local Ownership and Failed Recovery

Core's managed atomic writes and locked JSONL appends record preimages and successful output states; sharing never permits whole-project rollback. Changed preconditions block overwrite. Following a rejected write boundary, only still-matching owned outputs may be restored. Author edits, deletions and unrecorded subprocess outputs are preserved in place and listed as `preserved_unattributed`; the transaction remains uncommitted with a nonzero exit status.

Normal subprocess results keep their existing validation and evidence-registration flow. Missing ownership prevents unsafe recovery, not ordinary valid execution. On `rollback_incomplete`, preserve materials, inspect the CLI receipt and `doctor`, and review each path before further action. Never blindly restore, rerun or accept a new evidence baseline.

Content backups have a default aggregate 64 MiB budget and an 8 MiB per-file limit, separate from PDF attachment-read budgets. Missing budget, unknown ownership or mismatched current state cannot be reported as complete recovery. This is command-local observation, not an OS sandbox, atomic cross-process CAS or durable crash recovery; domain transactions and scientific evidence gates still apply.

The backup limit is not a valid-output size limit. Known managed replacements are verified in bounded chunks against their actual supplied length, so subsequent writes compare verified content rather than mistake a large owned file for an external edit. Baseline scans and backup budgets do not expand. Missing preimage backups still prevent complete recovery, and unverified appends never gain replacement authority.

The corpus-level packet reuses valid AI admission decisions and asks humans only to correct disagreements and review the overall collection. Missing judgments return to the Agent, not repeated per-paper screening. Non-DOI works join the verified bibliography contract and Core registry through unique citation keys without renaming either identity or bypassing receipt, identity or role checks. Standalone bibliography writers also publish complete literature commits.

Backups are captured on managed write intent, not by copying every small project file at command start. The observer's lease expires when its scope exits, including contexts copied earlier. Repeated appends beyond bounded content verification may retain append-only continuity, but never gain replacement or rollback authority. Core observes reserved `guidance/` and `guidance_reviews/` changes through metadata only, reports them separately and does not claim them as its products or overwrite them through managed writes. Historical extension-output globs are not Core write authority; unrelated out-of-scope changes still fail the write boundary.

Core owns literature identity, sources, scientific scores and provenance, accepted basic analysis, attachments, parses and scientific receipts. It independently generates the complete `references/review/index.html` and detailed index without Learn. Learn consumes those facts and stores teaching explanations, notes and progress in its own `guidance/**` and `guidance_reviews/**`, not another writable literature library.

The independent view uses a compact seven-column table with stable paper IDs and default-closed reading/evidence sections. There is no separate admission column: explicit exclusions and reasons appear below the table. Deferred or unassessed works are not exclusions, and presence in the main table is not formal admission. Explicit migration of the former eight-column table preserves Chinese screening as `legacy_review_notes`: historical, review-pending notes subject to body-access and integrity checks, not current analysis, admission, confirmation or teaching verification. JCR/IF observations, metric year/source and framework journal scores remain separate. Historical wheel snapshots do not establish acceptance of the new view.

AI performs per-paper screening, states reasons and limits the intended use; humans only correct disagreements rather than repeat the decisions. Missing assessments, missing reasons or changed inputs return to the Agent, not per-paper human approval. Historical free-text opinions are preserved without claiming AI authorship or fresh verification. Formal admission and confirmation states remain in collapsed details; the exclusion section distinguishes recorded decisions from screening suggestions, with current verified decisions taking precedence. The Agent uses the existing hash-bound decision manifest; identity, permission, quarantine and scientific-confirmation gates remain unchanged. Offline page rebuilds do not call a model or turn high scores into admission. When body access is unavailable, free-text rationale that may quote source material is hidden; existing short `accept`, `exclude` and `defer` codes remain metadata only, never formal admission.

### Recover Historical Reading

Put the old screening source in the target project's own directory and explicitly list its project-relative path. Recovery accepts a JSON array of screening cards (`key`, `title`, optional `doi`/`work_id`, `summary`, optional `admission_reason`), an old compact review table, or structured Markdown with `## key | title` and `- methods: ...` style fields. It does not infer conclusions from free-form prose, read referenced attachments, or follow links. A batch is limited to eight files and 8 MiB of total source bytes.

```json
{"purpose":"legacy_review_recovery","sources":["references/review_sources/screening_cards_all.json"]}
```

```powershell
draftpaper prepare-literature-analysis --project <project> --request-file <recovery-request.json>
draftpaper apply-literature-analysis --project <project> --proposal-file <returned-path> --binding-hash <reviewed-hash>
```

Review `preview` and `unresolved` before applying. Add `--work-id` to restrict recovery to one work; ordinary analysis and translation still require a work ID. Do not list competing versions for the same work in one proposal. The preview binds the exact source bytes, row or Markdown line, work, material version and prior analysis; changed inputs or newer accepted notes require a fresh preview. The original reading statement and reason are preserved without importing raw PDF excerpts, scores or decisions.

Accepted notes are local reading content, not another scientific library. Both Core views can lead with a recovered note when there is no analysis or when the previous wording matches the automated extractor. Existing author/bound analysis is preserved; changed author analysis takes precedence after a rebuild. Permission withdrawal, identity conflicts and known material failures still withhold affected text. Applying again does not create duplicates. Recovery neither generates an evidence binding nor admits, confirms, translates or assigns a new score to a paper.

### Research Query Groups

Without an explicit query or plan, `search-literature` derives grouped queries from the current idea and matching research blueprint. In a cold start, a specific subject and research task can be enough. A clear primary scope can run even if the method remains unspecified; an unclear primary scope stops default online discovery, without blocking explicit imports. The CLI's `literature_plan` identifies the source, what is missing, and the relevant question. Runs that write references also save the plan to `references/query_contract.json`. Planning is local and does not turn on discovery when `--no-online` is set.

Named method groups can use their own validation design or applied domain rather than reuse the primary task word. Primary scope still requires all declared concepts and any designated completed-work evidence. Method scope also requires the concepts and use evidence in the abstract or the available method text; a title or a future-use statement alone is not enough.

`literature_plan.status=ready` means the queries were defined, not that the run yielded evidence. `research_scope_screening` shows separate prefetch counts for primary evidence and method background, including `no_scoped_observations` and `primary_not_screened_in`. The corresponding `references/prefetch_relevance_report.json` records per-query reason counts and missing anchor group indices (one-based). This counts query observations, not unique works, identity validations, or accepted citations. Inspect the failed step before refining the scope; do not turn a background match into primary evidence.

To refine or override the derived scope, use `search-literature --include-online --research-query-plan <project-relative.json>`. Do not combine it with `--query`. Use public search terms only; the file itself is not uploaded. Auto-generated and explicit grouped queries share the same scope and evidence checks.

```json
{
  "queries": [
    {"query_id":"target","group":"empirical","purpose":"primary_evidence","query":"urban heat canopy field temperature","anchors":[["urban","city"],["heat","temperature"],["canopy","tree cover"]],"discovery_anchor_groups":[1,2]},
    {"query_id":"calibration","group":"methods","purpose":"method_background","query":"measurement uncertainty sensor calibration","anchors":[["measurement uncertainty","measurement error"],["calibration","sensor calibration"]]}
  ]
}
```

The file is limited to 64 KiB and 1–12 distinct queries. Each query has 2–6 concept groups: alternatives within one group are synonyms, and every group must match for scope eligibility. The primary track still requires discipline and identity checks; the method track needs real methods/evaluation text and remains context-only after identity verification. A method-background match is optional citation context, not evidence for the study's data, results, or scientific claims. A search match is not a scientific decision.

If provider metadata may omit a concept, optional `discovery_anchor_groups` selects at least two distinct, 1-based group positions from `anchors` for the structured OpenAlex and English arXiv queries. In the example, those providers look for urban heat; Core still requires a canopy concept for the declared use. Ranking, scope checks and identity checks keep the full plan. The provider report records the selected positions and actual expressions; this option neither adds requests nor changes other providers' declared query text. Omitting it preserves existing query behavior.

```powershell
draftpaper search-literature --project <project> --include-online --research-query-plan qa/research_queries.json --fetch-policy resolve_only --no-code-source-enrichment
```

`resolve_only` verifies identity without eager full-text acquisition. Inspect `references/literature_provider_report.json` for ordered pre-gate work IDs, per-provider results and partial failures. Seeds from import are separate; a provider hit does not prove identity, admissibility or reading completeness. Without a query plan, the default discovery workflow does not use this grouped ranking.

Bibliography writes and page rebuilds do not retrieve a PDF from `pdf_url` or extract text from a bare `pdf_path`. Existing attachment checks may still verify registered files and their permissions. A matching ungrouped candidate with checked identity but no readable material is recorded as `review_required` with `readable_material_missing`, not counted as active. The detailed index shows its title and a safe DOI, without using it as reading evidence or citation authority. Review the work and supply authorized material using the explicit registration, parsing or acquisition workflow. Existing readable rows are not removed by this pending state alone.

Ordinary generated queries omit the scaffold journal name and avoid resending the same query. Chinese topics retain their text and supplied technical terms instead of adding generic English data or method placeholders. The fallback keeps the topic rather than searching from the discipline alone. Explicit grouped provider queries and their original ranking reports are unaffected.

For a recognizable Chinese purpose title, the default plan adds at most three compact queries while keeping the full title. It records the subject, task and known method terms under `default_topic_focus` and identifies these requests in the provider report. An English query requires an explicit English alias in parentheses immediately after the subject, for example `面向滑坡（landslide）提前预警的时序遥感观测`; no service translates the subject. The article's title or abstract must contain the subject or its declared alias. A subject-only match stays pending unless the task or a named method is also present. Project notes do not establish those matches. Unrecognized titles, explicit `--query` and declared query plans are not expanded this way.

Grouped search retains distinct provider-ranked work IDs under `queries[].providers[].ranked_work_ids` and original rank/work-ID pairs (including repeats) under `ranked_observations`. The combined pre-screen order considers required concepts, task words already present in the query, and provider ranks. If the study requires a particular type of measurement, declare its alternatives as an independent group under `anchors`; mentioning the same subject or setting is not enough to satisfy that group. A term used only in `query` is a preference, not an additional admission rule or an evidence score. The ranking and scope checks accept equivalent compound spellings, such as `thermal imaging` and `thermal-imaging`, but do not build a phrase across the title and abstract boundary. The bounded title-only identity turn also works when all required concepts are explicit and there are no extra task words. Compatible observations can fill missing metadata or extend an exact abstract prefix, but a dataset or supplement cannot supply the abstract of an article. Incompatible titles, authors, years or explicit arXiv versions require review. A versioned arXiv receipt cannot verify another version; the arXiv feed's related publisher DOI does not replace its identifier.

Grouped OpenAlex uses OR within each concept and AND between concepts in [title and abstract search](https://help.openalex.org/api/searching/#boolean-search). Both lanes also expand declared alternatives in English [arXiv queries](https://info.arxiv.org/help/api/user-manual.html#query_details). Without an explicit discovery selection, both structured primary routes include a bounded alternative clause of specific task words, omitting general setting words. Candidate fusion prioritizes primary task cues supported by the paper's own work; background and plans do not supply that preference. This affects discovery and ordering, not scope admission. No extra requests are sent, and ordinary ungrouped arXiv queries are unchanged. The OpenAlex methods lane can use [citation-ranked retrieval](https://help.openalex.org/api/sorting/); citation rank is not an evidence score. [Europe PMC includes AGRICOLA](https://dev.europepmc.org/RestfulWebService), so its English metadata route is also eligible for agriculture. The receipt reports unavailable sources and partial metadata.

The explicit online `method_background` lane can also use [DataCite public DOI metadata](https://support.datacite.org/docs/rest-api). Every selected discovery concept must have an English alternative. Core uses [title and description fields](https://support.datacite.org/docs/queries), requests one relevance-ranked preprint page of at most ten rows, and retains wire ranks for valid records. Only a typed abstract is used as abstract text. The DOI and source are candidate observations; registration versions, citation counts and full-text links are not adopted. The same scope and identity checks apply. Ordinary searches, primary-evidence queries and offline runs do not use this route.

The [native OpenAlex work ID](https://help.openalex.org/data/#the-openalex-id-scheme) and landing URL are separate fields. Core keeps a valid provider ID even if the result has no DOI; stronger identifiers retain precedence. A new DOI-less provider record can carry its native work key into the bibliography and shared reading projections. For a legacy title-keyed OpenAlex record, exact landing URL, title, full author list and year must match uniquely before Core appends a source record. Core rechecks ownership under the write lock. The legacy key, interpretation, material and decisions are not remapped, and a repeat observation does not trigger a new acquisition or identity check. The provider report lists applied or deferred mappings under `openalex_rediscoveries`. A native ID alone neither establishes a cross-provider version relationship nor validates material or admission.

For grouped discovery, two different OpenAlex work IDs alone need not create a conflict on a non-arXiv DOI. Both records must declare the same DOI for the work and its [primary location](https://help.openalex.org/data/locations/#attributes), declare `publishedVersion` without a contradictory flag, and agree on normalized title, ordered author names and publication year. Conflicting nonempty abstracts are not accepted under this rule. The alternate index record is marked `observation_resolution: same_published_doi` in `source_records`; both native IDs and ranks stay visible. The alternate record contributes provenance only, not text, location access, citation counts or new identity or material receipts. Different DOIs, preprints and missing version evidence are not covered.

An [arXiv-assigned DOI](https://info.arxiv.org/help/doi.html) identifies the work, not a specific saved document version. For a new one-to-one online pair with matching native ID, title, author surnames in order, year, and search scope, Core checks the native representative. In grouped discovery the DOI observation does not take another group or query turn; it is processed after the distinct candidates, under the same total budget. Only an exact representative check lets Core report `arxiv_work_alias_deferred`. Otherwise the DOI still needs its own identity check. An alias receipt is not identity verification and cannot reuse an old full-text cache. Explicit version selections, conflicting or ambiguous matches, and existing verified receipts are not merged. Receipt reuse requires the same candidate key and the same identity input, including a supplied document version.

The `method_background` scope can also recognize an explicit contribution statement when existing role terms do not establish the role. One sentence in the abstract (or the available excerpt if there is no abstract) must state an author contribution and cover every declared concept group. Core does not assemble a statement from the title or across sentences, or treat an intention to investigate as a contribution. The scope assessment lists these query IDs in `anchored_contribution_query_ids`. The same check runs after metadata hydration. It does not change identity, permission, full-text requirements or eligibility for empirical evidence.

In an explicit grouped online search, the arXiv route can retry the same metadata request once after a timeout, with at most two extra requests across the whole run. It uses the existing serial request gate and [arXiv request interval](https://info.arxiv.org/help/api/tou.html#rate-limits). Empty successes, authentication failures, rate limits and other errors do not trigger a retry. Only retried rows include `attempts` under `literature_provider_report.json`, in execution order. The last result determines the provider's status, and successful results retain the ranks from their response. This is not a retry of the other providers or the full-text workflow.

For declared research groups, identity resolution rotates between groups and between queries within each group. The first pass checks screening-passed candidates; a group with no screening-passed work gets at most one early review turn. Remaining candidates rotate afterward if the budget permits. Within a query whose first candidate has passed screening and has an abstract, identifiers, and source provenance, other sources with equally ready candidates each get an early representative before another work from the same source. Within a primary query with a screening-passed abstract-bearing match, one pending candidate with a stable identifier can follow it for identity checking. Its title must cover all required concepts and, when the query has additional terms, contain a task cue rather than only context such as “field” or “season.” If the title exactly matches all declared anchors and there are no additional words, the identity check can still proceed, but that alone does not schedule a full-text fetch. Original ranks and the overall budget stay unchanged. Matching cached receipts do not spend new slots. `paper_identity_resolution_summary.json` reports the budget and cache hits; entries beyond the budget stay unresolved.

For `primary_evidence`, titles with no abstract can identify relevant works but do not pass the role gate. This applies to journals, reports and proceedings alike, and an exact identity does not clear the material requirement. The scope receipt lists `primary_material_pending_query_ids` and, when present, `primary_title_task_query_ids` (title cues only). A topic-only pending candidate does not automatically use on-demand full-text capacity; it can still be selected under the existing explicit evidence requirement, identity, permission and budget rules. When material becomes available, Core rechecks the declared scope. Declare any indispensable measurement, task or population in `anchors` rather than relying on optional query words. This check does not certify full text, analysis or author approval.

For a primary query, `"evidence_anchor_groups": [3]` requires a term from the third `anchors` group in a Methods/Results statement or a recognized description of the study's own work in the abstract. Indices are distinct and 1-based. All declared groups still have to match the scope; every evidence group needs separate support, and no group is inferred from unstructured search text. Background, negation, and hypothetical work alone do not qualify. This is a conservative screening rule: unrecognized wording stays available for review, not automatically excluded. `literature_provider_report.json` keeps the declared indices; `research_scope_assessment.primary_evidence_anchor_checks` reports required, supported and missing groups. When required support is unclear, the candidate cannot become empirical evidence on identity alone and does not use the default on-demand fetch budget without an explicit evidence requirement. The result is rechecked after acquisition. Omitting the field keeps legacy scope rules; the field does not change outgoing queries, provider ranks or author approval.

### Provider Access and Recovery

Use a local secret manager or shell environment to provide the optional `OPENALEX_API_KEY`. Do not put the value in a query plan, project file, command argument, or report. Core sends it as a bearer header to the OpenAlex API, without forwarding it on redirects. Anonymous search remains available subject to the provider's limits. See [OpenAlex authentication and limits](https://help.openalex.org/api/authentication/).

Default, grouped, and supplemental project searches keep per-command backoff by source for the general providers, OpenAlex, and DataCite when used. The report separates actual `rate_limited` responses from unattempted `deferred_rate_limit` queries. Other providers continue. Core does not sleep or resend the failed request: later planned queries for that source run only after a valid `Retry-After` has elapsed. Without a usable delay, the source stays deferred for the rest of that command. `credential_mode` for OpenAlex identifies how the request was configured, not whether the key is valid. `retry_after_seconds` and `next_action` explain recovery without including credentials, response bodies, or error URLs. A successful candidate result with `partial_provider_failure: true` is not a complete search. Use the per-query `references/literature_provider_report.json` and the `doctor` warning before an explicit retry. Relevance and identity gates are unchanged.

The static OpenAlex configuration record sets `live_availability: not_checked`. A valid wait is recorded as `retry_not_before_utc`, not a guarantee of recovery. Only recognized OpenAlex `rate_limit_reason` values are retained from bounded error content; unknown reasons are left unspecified. Deferred rows keep the same observed deadline and reason without sending another request. See [OpenAlex error handling](https://help.openalex.org/api/errors/).

### Cold-Start QA

`tools/verify_fresh_literature_workflow.py` is a repository QA tool, not an installed CLI command or a literature generator. Supply a separate, non-editable Core environment with its local wheel retained and declared dependencies installed. The tool checks wheel/installed bytes, dependency health, a negative Learn installation/importability check, and the new project's empty library. It refuses reused workspaces and previous project IDs, accepting both legacy short IDs and new UUIDs in the exclusion list. It does not edit original research or approve science.

Use a small JSON spec containing exactly `idea`, `field`, `query_plan`, `query_plan_sha256` and `forbidden_project_ids`. The idea and field must be public. The query plan is a bounded relative JSON next to the spec; the SHA-256 pins its bytes. Keep known-paper seeds and evaluation answers outside both inputs.

```powershell
python tools/verify_fresh_literature_workflow.py --core-python <isolated-python> --research-spec <public-spec.json> --workspace <new-qa-directory> --network-mode offline
```

Only explicit `--network-mode online` starts topic discovery. The new directory receives `environment_and_discovery.json` and per-command stdout/stderr, exit status, duration and owned PID. A report can be partial even when every executed command exits zero. Discovery transport remains partial until separately scored; actual parsing, six-field analysis, translations, both reading views, incremental recovery and visual acceptance are not performed or certified by this collector. Unmeasured network requests, tokens and cost remain unknown, not invented zeros.

### Reading Plan and Publication Check

A literature build is a browse preview until a reading plan is recorded. Save an input JSON file outside managed outputs, using a project-relative path (up to 128 KiB), unique Core work IDs and `required_material` set to `abstract` or `fulltext`:

```json
{"works":[{"work_id":"doi:10.1000/example","required_material":"abstract"}]}
```

```powershell
draftpaper rebuild-literature-index --project <project> --reading-plan qa/reading_plan.json --record-reading-plan
draftpaper rebuild-literature-index --project <project>
```

The first command records the scope even if it is not ready. To require a complete check before recording an explicit plan, omit `--record-reading-plan`; a failed check does not replace the successful output. Core keeps the committed history in `references/review/reading_batch.json`. An unchanged selection reuses its version. To add, remove or change the material requirement of a work, submit the new complete list with a top-level `reason`; the report records the parent version and the changes. Do not edit the managed batch directly. An absent or changed committed batch must be recovered before a rebuild can use it.

Ordinary rebuilds recheck the recorded scope against current materials, even without the original input file. Core requires the six interpretation fields (question, data, methods, findings, limitations and project relevance) in both languages, with current field bindings to that work's material. Full-text depth needs a verified parse with locatable passages; an abstract binding, automatic extract, historical note or missing translation cannot satisfy it. Both indexes show the result. Check `review_publication.reading`: `reading_coverage_blocked` permits incremental repair but is not a pass; only `reading_plan_complete` means every selected work passed. This does not run a model, acquire material or confirm the corpus.

Publication also compares the previous managed view with the checked source inputs, by work and field. Review `review_publication.issues` on a nonzero exit. Unexplained omissions leave the prior successful output intact. A successful rebuild retires obsolete detail files only when prior committed bytes and the renderer's format establish ownership; author-owned pages are not treated as generated details. If a source's permission was already withdrawn before a failed update, rollback hides that work's prose from the independent workbench and temporarily pauses generated detailed pages/notes rather than restoring restricted text. The library and unrelated independent reading remain; a successful rebuild restores detailed navigation. This cannot revoke already-exported copies.

If a newer main analysis replaces an earlier summary, Core accepts an earlier field's removal as a dependency change only when the prior displayed text still matches the retained canonical field and that field's own binding is now stale. Being stale in a different summary does not excuse an unexplained omission.

### Bilingual Completion and PDF Links

The current Agent supplies missing Chinese/English interpretations explicitly. No translation API is added, and browser refreshes or language switches never call a model. `references/review/translations.json` stores derived display translations, not a second library or canonical scientific analysis. Each entry binds project, work, slot, language pair and the original UTF-8 text's SHA-256. A changed, hidden or permission-revoked source invalidates only its translation; existing canonical locales, scores and scientific receipts are untouched. Unrelated summaries must not be paired as translations.

Use `prepare_display_translations(model)` from `literature_review_localization` to obtain missing slots. Supply real `text` values, then submit each work's request with `purpose: display_translation` and `entries` containing `work_id`, `slot` (such as `content.methods`), `source_language`, `target_language`, `source_sha256`, `source_text` and `text`. The existing `prepare-literature-analysis --project ... --work-id ... --request-file ...` and `apply-literature-analysis --project ... --proposal-file ... --binding-hash ...` commands revalidate sources and transactionally update translations, the review model/page and output checksums. No Learn installation is required. Original abstracts and historical notes remain clearly labelled source material. Until actual translation is supplied, source prose is readable in either interface under an Original label, not disguised as a translation or replaced by a switch-language placeholder.

Proposals also bind the previous translation target, so an older proposal cannot overwrite a newer correction; identical replay is allowed. The optional cache is hashed and restored by the literature transaction, not required as scientific-stage output or bound to a whole-corpus snapshot. The workbench, detailed pages and output checksums are published together, even without a reading plan. The detail renderer fills a missing locale only for the same work and unchanged displayed source field. Verified teaching content and scientific receipts remain unchanged.

PDF links are separate from paper landing pages. Public online PDF URLs cannot contain credentials or signed query parameters, including encoded keys or SAS signatures. Local links require exact current registered locators, permission and bounded content verification; stale arbitrary `pdf_path` values are never trusted. Missing, changed, unsafe or over-budget files are not linked, and restoring a link does not trigger acquisition or parsing.

An explicit arXiv version requires a matching native identifier and version in the PDF itself, using the first-page [arXiv stamp](https://info.arxiv.org/help/arxiv_identifier.html) or a standalone front-matter identifier. A citation or filename is not proof. An attachment registered to a versioned work is checked even without `--work-id`. Conflicting or unproven versions are not uploaded for parsing and cannot supply current passages, review text or a verified local link. The old PDF and receipts remain available for audit; recheck the correct local PDF through Core. A verified new parse of the same bytes does not require deleting older receipts, and no scientific confirmation is granted.

The read-only `admission_assessment` projection exposes completed decisions: existing packet/receipt, project, work and role checks run first, then receipt/active-content bindings are rechecked before reasons are read from the original accepted, excluded or deferred decision. A current verified decision takes precedence over an older screening opinion; HTML or an imported same-name field is not authority. This is not another library, a canonical write or a new decision. Shared snapshots preserve source rationale; the review model uses the existing locale rules without fabricating translations. Body-derived reasons remain subject to evidence selection, current permission and integrity checks, including on metadata connections. The v1 schemas add an optional field only; older snapshots remain compatible. A final new installed-version combination is separately pending.

Sharing is project-local by default. Matching DOIs, filenames or bytes alone do not establish document version, permission or scientific confirmation. Different selections and teaching rankings are allowed; common works retain the same facts under the same input and policy. Reading, learning and refreshing are not scientific confirmation.

The optional Learn migration has an explicit saved-screening review step after material reconciliation and reading activation. It uses the existing verifier without rewriting proofs or user notes. Selected proof files are limited to 2 MiB each; initial material and proof reads share the chosen budget, followed by a separate bounded proof recheck. This is not a total byte or token budget for Core's own reads. The command's explicitly chosen Core client is retained through metadata and body validation, never replaced by environment defaults or an executable named by project JSON. A bilingual receipt summarizes current, partially reusable and pending assessments. `reviewed` means a report exists, not that every work passed, formal deep reading completed or science was confirmed. Current focused source checks do not replace a new private wheel, the full joint matrix or outstanding visual acceptance.

Use an explicitly selected Core environment. The local candidate still reports `0.43.2`; do not assume the public `v0.43.2` tag contains these new APIs. Check the actual producer fingerprint, contracts and capabilities; do not automatically migrate runtime locks.

| Contract/capability | Identifier |
| --- | --- |
| Shared snapshot | `dpl.shared_literature_snapshot.v1` |
| Explicit connection | `dpl.shared_literature_connection.v1` |
| Default metadata | `literature.metadata.read.v1` |
| Explicit evidence | `literature.evidence.read.v1` |
| Structure demands | `literature.parse_capabilities.read.v1` |

Core supplies public schemas; Learn owns consumer mapping and teaching schemas, not duplicate public definitions. A connection is not an access token. Current content and permission checks still apply; relocation requires explicit reconnection and project-identity verification.

New project IDs are independent of the title, discipline and directory name. Existing stored IDs are preserved. On relocation, compare the expected original project ID and producer fingerprint before reconnecting. Do not infer identity from a matching name, or treat two existing copies with the same stored identity as two independent projects.

For a verified local directory move, call `reconnect_shared_literature_connection(moved_project, previous_connection=saved_connection)` with the descriptor captured at the original directory. The original parent must still be locally observable, the old directory must be absent, and both committed literature identifiers must match. An existing copy, unavailable original location or changed library requires explicit review; do not substitute first-time discovery for this check. The returned descriptor remains read-only and is not a cross-device writer lease.

An explicit `required_capabilities` selection may only narrow the saved selection. The validated local Learn adapter uses this guard when an explicit connect sees a saved descriptor for another location; a refusal does not save a new connection or fall back to first-time discovery. First connections and reads still work without Learn.

## Minimal Read

These are existing Python APIs, not new CLI flags. Substitute an authorized project and run in the selected Core environment. Reading does not fetch, parse or modify materials.

```python
from pathlib import Path
from draftpaper_cli.literature_repository import (
    describe_shared_literature_connection,
    read_shared_literature_snapshot,
)

project = Path("/path/to/authorized/project")
connection = describe_shared_literature_connection(project)
if connection["status"] not in {"compatible", "compatible_with_degradation"}:
    raise RuntimeError(connection["reason"])
snapshot = read_shared_literature_snapshot(
    project, scope="candidates", evidence_work_ids=set(), connection=connection,
)
```

An empty evidence selection requests metadata only, without opening PDFs. Check `snapshot["status"]` as well: corruption, an incomplete commit or incompatibility is not a successful empty library. `candidates`, `active` and `confirmed` remain distinct; formal teaching retains its confirmed-corpus gate.

For evidence, describe a connection explicitly selecting evidence capability, then supply nonempty `evidence_work_ids={work_id}`. Structure demands additionally select parse capability and use `required_parse_capabilities={"text"}`, `{"tables"}` or `{"formulas"}`. Reuse depends on actual structures, quality, content and permissions, not MinerU branding or a success label. Do not default to reading every full text.

## Reuse and Changes

Reuse valid materials and basic fields before doing new work. Missing structure requires a targeted Core parse request, not another download. Missing material or another version uses Core's shared request coordination. Pending and unknown outcomes are not success; use controlled recovery and retry limits rather than automatic duplicate remote work.

Basic-fact corrections use existing Core prepare/apply actions with prior-value and evidence checks. Learn proposes; Core accepts. Do not write the registry directly or replace whole records. Teaching explanations, notes and sorting remain Learn-owned and do not reopen scientific stages. Unsupported actions stay pending rather than using a JSON-writing fallback; there is no new universal automatic-sync API.

Preserve score values, states, policies, provenance and missing-value semantics. Adding a source does not clear scores or human summaries. Only actual dependencies of changed evidence need review; unrelated analyses and notes remain. Revocation cannot be bypassed with a cache or unproven alternative source.

Attachment verification defaults to a total 64 MiB budget, explicitly adjustable up to 1 GiB. Structure verification has a fixed 8 MiB normalized-file limit. Exceeding a limit means unverified, not corrupt, and triggers no automatic fetch or parsing.

Count acquisition, parsing, basic analysis and teaching separately. New teaching objectives may consume tokens; language switches, search, sorting and expansion do not implicitly call models. Static views have their own input versions; refreshing is not real-time synchronization or author confirmation.

## Controlled Acquisition for a Known Work

`request-literature-fulltext --project <project> --work-id <work-id>` does not use the network by default. It reuses valid material or reports permission/processing state. Explicit public-document acquisition requires `--allow-network --document-class published-public`, a permitted project fetch policy and a `--timeout` of 1–600 seconds.

For a Core project without a shared connection binding, `--work-id doi:<doi>` can also target a currently committed online candidate held only for missing readable material. Verify the exact discovery identity before requesting; conflicting identities, other hold reasons, and missing or obsolete discovery evidence leave the work unavailable. Consistent repeated observations retain their source and query provenance without multiplying requests or records. The material must contain the corresponding primary DOI and pass the current relevance gate. The v2 preview binds the pending discovery evidence; applying after that evidence changes is refused. This handoff does not expose pending candidates in shared snapshots, relax acquisition permissions, or establish scientific admission. A locally available paper uses the exact-file registration below instead.

Successful acquisition prepares `references/literature_material_merge_preview.json` (v2), without replacing canonical records. After review, use `apply-literature-sync --project <project> --packet-hash <reviewed-hash>`; Core rechecks actual material, original identity, current permissions, receipt and permitted field changes. Old material files and author content remain. Generic source merges retain a separate v1 preview, preventing older Core from finding the new material proposal through the old path. Failed, review-required or unknown results are not automatically redownloaded; expired undispatched requests require current authorization before reclaim.

The actual private Learn `request_fulltext` bridge has invoked the installed Core CLI in an isolated synthetic project: one controlled provider subprocess execution, followed by two requests reusing the same receipt, without automatic adoption or canonical changes. Five focused checks cover this flow, default network refusal, absent body capability and migration-required dispatch refusal. This does not verify live-provider quality, the complete legacy request-JSON flow, final jointly frozen artifacts or complete joint DoD; it grants no admission, confirmation or release eligibility.

## Failure States and Recovery

| Observation | Consumer behavior |
| --- | --- |
| Front-matter primary DOI conflicts with the work, including an unregistered DOI | Stop binding; neither a similar title nor an explicit work ID overrides the conflict. Preserve original scores and evidence. |
| Equivalent PDF/configuration with different optional work expectations | Share one execution, check each consumer's identity separately, and retain valid cache for the correct consumer. |
| Remote timeout followed by available local pypdf fallback | Retain `remote_operation_status=outcome_unknown`; use `remote_upload=null` when upload cannot be established, not false. Local evidence still requires quality and permission checks. |
| Repeated read of that fallback | Reuse lawful local output without resolving the unknown request or resending. Explicit recovery acknowledges duplicate risk but grants no network permission. |
| Source configuration changes during collection | Reject stale publication and preserve later valid commits; retry the affected collection, not the whole library. |
| A registered local source is already restricted | Re-registering the same source does not change its current permission. Collection and batch parsing skip it before reading its files; their reports use `source_permission_restricted` without a path. A remaining source can support a managed read only with a verified binding. |
| A registered attachment disappears, changes, or exceeds the verification budget | Consume Core's current state. A permitted, verified historical parse is labeled separately from the current attachment; changed or unverified bytes cannot act as current evidence. The tested Learn course preparation records these states in its audit without issuing another acquisition request or changing an unchanged historical evidence packet. |
| Fresh/cached JSON text wraps verification HTML after a preamble | Reject invalid body and offer material handoff; ordinary embedded tables and code examples remain allowed. |

Remote completion, readable local text, identity, quality and scientific confirmation are separate facts. Local fallback cannot certify remote success or release eligibility. Expired workers write only their own staging directories and cannot replace the current owner's publication.

## Joint Acceptance

### Selected Local PDFs

Use `register-local-attachment --project <project> --work-id <work-id> --path <exact.pdf> --expected-content-sha256 <reviewed-sha256>` for an explicitly selected local or legacy PDF. This maps only the selected file, never its siblings. An existing source can be relocated with `--source-id` only if the bytes remain identical. The default hashing budget is 64 MiB, explicitly configurable up to 1 GiB with `--attachment-read-budget`.

To select a different PDF for an existing work, add `--previous-content-sha256 <currently-selected-sha256>`, omit `--source-id`, and pass the new file and its reviewed hash. This is not relocation: Core keeps the old source and parse receipts, and rejects stale or restricted selections. The old parse is not current for the new file. If there is no verified parse for the new bytes, explicitly run `parse-literature-document --project <project> --input <exact.pdf> --work-id <work-id> --parser pypdf --remote-consent deny`. Registration does not copy, parse, admit or confirm the document.

Registration preserves canonical scores, author content and existing source restrictions. It does not copy or parse the PDF, verify its scientific identity, accept a runtime upgrade, or grant admission/confirmation. Missing or changed attachments are rechecked during evidence consumption. A version conflict requires explicit document-version handling, not a forced relocation. Old Learn attachments, parses and notes must remain intact; this Core primitive alone is not a complete reviewed migration.

For an exact, current discovery candidate held only for missing material, registration records `awaiting_document_verification` without adding a bibliographic work or a batch parse input. Then run `parse-literature-document --project <project> --input <exact.pdf> --work-id <work-id> --parser pypdf --remote-consent deny`. Only the reviewed bytes are parsed. Current access and discovery are checked again before binding. The primary DOI must be in the document; an explicit arXiv edition requires its own matching stamp. Low-quality or otherwise unverifiable material stays pending. A successful local binding makes one readable work and retains both discovery and attachment provenance. It does not make the work admitted, analyzed, or confirmed. An unchanged and still permitted document can reuse the Core parse.

### Accepted Basic Analysis

The optional private consumer reads accepted Core basic fields, field states and captured dependencies without generating another summary. Teaching packets label this context as derived analysis, with no primary `text` or `source_ids`; it cannot establish `deep_verified` or scientific confirmation. Stale and unbound legacy values stay in Core but are omitted as current analysis. Selected metadata retains quote locators without granting the entire registry as an Agent source asset.

For explicitly requested fields, `describe_basic_analysis_handoff` reads a current shared snapshot with evidence access. The Learn adapter can expose the same `core_handoff`: accepted fields need no work; missing fields await Core, with existing unverified fields marked for review. A `work_key` identifies the project/work/summary/field slot, not an execution claim or an apply hash. Prepare and apply analyses through the existing dependency-checked Core workflow; no generation is dispatched by this read.

Consumer semantic identity excludes acceptance-history-only replacement hashes, not output hashes or captured input dependencies. Work-bound reuse checks the current Core record and permissions before normalizing a container hash or row address; current source bytes, selected metadata and accepted analysis must still match. Historical proof bytes remain archived. Equivalent reacceptance and unrelated-record updates, forged derived context and additive legacy context were exercised with the real installed Core; the affected mapping/course-reuse combination passed 29 tests. This is not end-to-end joint teaching acceptance or legacy-material migration.

1. Record actual Core/Learn versions, producer fingerprint, project and capabilities, without credentials.
2. Use the real adapter for first/repeated consumption; compare identity, score values and states/provenance, basic fields and evidence locators. Qualified existing material adds zero equivalent fetch, parse or basic-analysis executions; count new teaching separately.
3. Test dual-entry requests, single-work changes, revocation and field conflicts; compare call counts, actual writes and protected notes.
4. Migrate old duplicates in an isolated copy with reviewed application, preserved originals and idempotent replay.
5. Disable Learn and verify both Core pages and basic workflow remain usable. Visual, bilingual, narrow-screen and cross-platform checks are separate gates.

Current controlled real Learn integration verifies metadata, score values and missing-value states/provenance, selected body access, shared parse requests, revocation, changed producers, unrelated updates and unknown-request recovery. Private review found digest replacement on reread and dispatch despite an unavailable commit; failing cases reproduced both before correction. Formal teaching now binds the existing authoritative Core corpus contract and reuses verified passages with exact locators. Two actual course preparations add no fetch or parse execution and correctly remain teaching-unverified. New material requests target Core, not another Learn material store. A separate scoped review exposed abstract access through metadata connections; a failing case reproduced it before separating body-free corpus identity from authorized full-corpus reads. Four focused checks passed. The five-file 127-test result is process evidence, not final merged-source acceptance, because another task is changing the body-screening chain concurrently. These use actual private code and an isolated installed Core, not a fake consumer. End-to-end equivalent basic-analysis reuse, acquisition-provider execution handoff, private legacy migration and merged-source installation acceptance remain pending; this is not complete joint DoD. See the [complete plan and scoped evidence (Chinese)](superpowers/plans/2026-10-10-literature-review-workbench-and-reference-pipeline-optimization.zh-CN.md).

The explicit connection stores project/producer contracts only in Learn-owned `guidance/core_literature_connection.json`. A trusted host selects Core Python; project JSON cannot select an executable. Incompatible Core, changed producers or relocation require reviewed reconnection, not automatic runtime-lock changes. Without an explicit connection, existing verified file contracts remain supported. Connecting or reading never confirms the corpus, and private adapter source is not included in the public wheel.
