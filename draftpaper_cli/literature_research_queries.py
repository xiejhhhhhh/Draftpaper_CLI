"""Explicit research query groups and source-bounded discovery evidence."""

from __future__ import annotations

import json
import re
import unicodedata
from collections import deque
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .literature_language import discipline_hypotheses, distinctive_terms, language_codes, topic_anchor_terms
from .literature_identity import ARXIV_DOI_PREFIX, IDENTIFIER_FIELDS, canonical_work_id, normalize_openalex_work_id

PRIMARY = "primary_evidence"
METHOD = "method_background"
METHOD_CITATION_ROLES = ("method_or_tool_background", "processing_method_support")
METHOD_CITATION_SECTIONS = ("introduction", "methods", "discussion")
MAX_RESEARCH_QUERIES = 12
MAX_PLAN_BYTES = 64 * 1024
_NON_PAPER_TYPES = {"component", "dataset", "peer-review", "supplementary-material", "paratext"}
_TASK_STOP_WORDS = frozenset(
    "and or not the for by of in on at to over into an as its this than across vs via between".split()
)
_PRIMARY_TITLE_CONTEXT_TERMS = frozenset({
    "field", "site", "season", "seasonal", "trial", "study", "effect", "effects", "severity", "outcome",
    "田间", "田间试验", "田间条件", "样地", "季节", "生长季", "试验", "研究", "效应", "严重度", "结果",
})
SCOPE_RESULT_FIELDS = (
    "candidate_state", "gate_state", "citation_eligibility", "research_scope_assessment",
    "research_query_ids", "identity_resolution_status", "identity_resolution_receipt", "resolved_work_id",
    "postfetch_state", "postfetch_relevance", "postfetch_identity_validation",
)
_RESOLVED_IDENTITY = ("resolved_exact", "resolved_probable")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
_REQUIRED_QUERY_KEYS = {"query_id", "group", "purpose", "query", "anchors"}
_OPTIONAL_QUERY_KEYS = {"discovery_anchor_groups", "evidence_anchor_groups"}
_ABSTRACT_UNITS = re.compile(r"[。！？；;\r\n]+|(?<=[.!?])\s+")
_METHOD_CONTRIBUTION = re.compile(
    r"(?:^|, *)we (?:propose|introduce|develop|derive|implement|design) (?!(?:to|that)\b)\S"
    r"|(?:^|, *)(?:本文|本研究|我们)(?:提出|开发|构建|设计|推导|实现)(?:了)?(?:一种|一套|一个|一项)"
)
_TASK_CONTEXT_PREFIX = re.compile(
    r"^(?:(?:background|introduction|objectives?)\s*:|previously\b|(?:in |based on )?(?:previous|prior|earlier|existing) (?:studies|research|work|literature)\b"
    r"|背景\s*:|既有研究|以往研究|先前研究|已有研究)"
)
_TASK_CONTEXT_SUFFIX = re.compile(
    r"\b(?:rather than|instead of|without|but|however|whether)\b|而非|而不是|然而|是否"
)
_CJK_STUDY_ACTIONS = r"使用|采用|应用|采集|记录|测量|比较|评估|分析|观察|监测|分类|识别|检测|绘制|估计|审计|预测|验证"
_TASK_NEGATED = re.compile(
    r"\b(?:not|never|no)\b|(?:未|没有|不)(?:用于|包括|进行|" + _CJK_STUDY_ACTIONS + r")"
)
_TASK_PROSPECTIVE = re.compile(
    r"\b(?:may|might|will|would|planned|plan to|intend to|future work|could be used)\b|计划|拟采用|拟使用|有望|未来"
)
_TASK_SECTION = re.compile(r"^(?:methods?|materials and methods|results|方法|材料与方法|结果)\s*:\s*")
_OWN_TASK = re.compile(
    r"(?:^|[,():] *|\b(?:here|in this study) )(?:(?:we|this (?:study|analysis|experiment|survey)) (?:have |has )?"
    r"(?P<action>used?|uses|apply|appl(?:ied|ies)|collect(?:ed|s)?|record(?:ed|s)?|measur(?:e|ed|es)|"
    r"acquir(?:ed|es)|analy[sz](?:ed|es)|compar(?:ed|es)|evaluat(?:ed|es)|assess(?:ed|es)?|"
    r"test(?:ed|s)?|show(?:ed|s)|demonstrat(?:ed|es)|report(?:s|ed)? (?:on )?the (?:use|application) of|"
    r"map(?:ped|s)?|monitor(?:ed|s)?|classif(?:y|ied|ies)|detect(?:ed|s)?|predict(?:ed|s)?|"
    r"forecast(?:ed|s)?|estimat(?:e|ed|es)|benchmark(?:ed|s)?|audit(?:ed|s)?)\s+"
    r"|(?:本文|本研究|我们)(?P<action_zh>" + _CJK_STUDY_ACTIONS + r")(?:了)?)"
)
_TASK_PASSIVE = re.compile(
    r"\b(?:was|were) (?:used|applied|collected|recorded|measured|acquired|analy[sz]ed|"
    r"mapped|monitored|classified|detected|predicted|forecasted|estimated|assessed|benchmarked|audited)\b"
)
_TASK_PAST_CONTEXT = re.compile(
    r"\b(?:in|during) (?:an? |the |our )?(?:previous|prior|earlier) (?:stud(?:y|ies)|work|research)\b"
    r"|\b(?:by|from) (?:previous|prior|earlier) (?:studies|work|research)\b|(?:既有|先前|以往)(?:研究|工作)中"
)
_VALIDATION_METHOD = re.compile(r"\b(?:cross validation|blocked validation|validation strateg(?:y|ies))\b")
_VALIDATION_ACTIVITY = re.compile(
    r"^(?:(?:the|this) (?:review|paper|study)|we) (?:show(?:s|ed)?|compar(?:e|es|ed)|evaluat(?:e|es|ed)|review(?:s|ed)?)\b"
)


def _valid_group_indices(value: Any, group_count: int, *, minimum: int) -> bool:
    return (isinstance(value, list) and minimum <= len(value) <= group_count
            and all(type(index) is int and 1 <= index <= group_count for index in value)
            and len(set(value)) == len(value))


def _evidence_group_indices(row: Mapping[str, Any], group_count: int) -> list[int]:
    if "evidence_anchor_groups" not in row:
        return []
    indices = row["evidence_anchor_groups"]
    if row["purpose"] != PRIMARY or not _valid_group_indices(indices, group_count, minimum=1):
        raise ValueError("Evidence anchor groups must be distinct groups in anchors, numbered from 1, for primary_evidence only")
    return indices


def load_research_queries(root: Path, relative: str) -> list[dict[str, Any]]:
    supplied = Path(relative)
    path = root / supplied
    if (supplied.is_absolute() or supplied.drive or ".." in supplied.parts
            or not path.resolve().is_relative_to(root.resolve())
            or any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root))
            or not path.is_file()):
        raise ValueError("Research query plan must be an existing project-relative JSON file")
    with path.open("rb") as handle:
        raw = handle.read(MAX_PLAN_BYTES + 1)
    if len(raw) > MAX_PLAN_BYTES:
        raise ValueError("Research query plan exceeds 64 KiB")
    payload = json.loads(raw.decode("utf-8-sig"))
    queries = payload.get("queries") if isinstance(payload, dict) and set(payload) == {"queries"} else None
    return validate_research_queries(queries)


def validate_research_queries(queries: Any) -> list[dict[str, Any]]:
    """Apply the same scope contract to declared files and derived plans."""
    if not isinstance(queries, list) or not 1 <= len(queries) <= MAX_RESEARCH_QUERIES:
        raise ValueError("Research query plan must specify 1 to 12 queries")
    ids: set[str] = set()
    terms: set[str] = set()
    groups: dict[str, str] = {}
    for row in queries:
        if not isinstance(row, dict) or set(row) - _OPTIONAL_QUERY_KEYS != _REQUIRED_QUERY_KEYS:
            raise ValueError("Each research query requires query_id, group, purpose, query and anchors")
        query_id, group, purpose, query, anchors = (row[key] for key in ("query_id", "group", "purpose", "query", "anchors"))
        if not all(isinstance(value, str) and _ID.fullmatch(value) for value in (query_id, group)) or query_id in ids:
            raise ValueError("Research query IDs must be unique and group identifiers must be simple")
        if purpose not in (PRIMARY, METHOD) or groups.get(group, purpose) != purpose:
            raise ValueError("A research query group must consistently use primary_evidence or method_background")
        if (not isinstance(query, str) or not 1 <= len(query.strip()) <= 220 or query.strip() != query
                or any(ord(char) < 32 for char in query) or query.casefold() in terms):
            raise ValueError("Research queries must be distinct nonempty single lines of at most 220 characters")
        if not isinstance(anchors, list) or not 2 <= len(anchors) <= 6:
            raise ValueError("Research queries need 2 to 6 independent anchor groups")
        aliases: set[str] = set()
        for alternatives in anchors:
            if not isinstance(alternatives, list) or not 1 <= len(alternatives) <= 8:
                raise ValueError("Each anchor group needs 1 to 8 equivalent terms")
            for term in alternatives:
                if (not isinstance(term, str) or not 2 <= len(term) <= 100 or term.strip() != term
                        or any(ord(char) < 32 for char in term) or not distinctive_terms(term)
                        or term.casefold() in aliases):
                    raise ValueError("Use distinct specific terms in research anchor groups")
                aliases.add(term.casefold())
        if "discovery_anchor_groups" in row:
            if not _valid_group_indices(row["discovery_anchor_groups"], len(anchors), minimum=2):
                raise ValueError("Discovery anchor groups must reference at least two distinct groups in anchors, numbered from 1")
        _evidence_group_indices(row, len(anchors))
        ids.add(query_id)
        terms.add(query.casefold())
        groups[group] = purpose
    return queries


def _literal_phrase(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


def _scope_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.sub(r"[-\u2010-\u2013]", " ", text).split())


def _anchor_hits(groups: list[list[str]], *fields: str) -> int:
    from .literature_relevance import _contains

    return sum(any(_contains(field, phrase) for term in group if (phrase := _scope_text(term))
                   for field in fields) for group in groups)


def _is_current_statement(statement: str) -> bool:
    return bool(statement and not (_TASK_CONTEXT_PREFIX.match(statement) or _TASK_PAST_CONTEXT.search(statement)
                                   or _TASK_PROSPECTIVE.search(statement) or _TASK_NEGATED.search(statement)))


def _anchored_method_contribution(units: list[str], groups: list[list[str]]) -> bool:
    for sentence in units:
        contribution = _METHOD_CONTRIBUTION.search(sentence) or (
            _VALIDATION_METHOD.search(sentence) and _VALIDATION_ACTIVITY.match(sentence)
        )
        if contribution and _anchor_hits(groups, sentence) == len(groups):
            return True
    return False


def _primary_task_units(abstract: Any) -> list[str]:
    units = []
    for raw in _ABSTRACT_UNITS.split(str(abstract or "")):
        unit = _scope_text(raw)
        if not unit or _TASK_CONTEXT_PREFIX.match(unit):
            continue
        section = _TASK_SECTION.match(unit)
        content = unit[section.end():] if section else unit
        # Strip contrasting outcomes, but do not turn a negated method into an affirmative fragment.
        statement = _TASK_CONTEXT_SUFFIX.split(content, maxsplit=1)[0]
        if not _is_current_statement(statement):
            continue
        if section:
            units.append(statement)
        elif anchor := _OWN_TASK.search(statement):
            # The completed action itself can be the required task anchor.
            units.append(statement[anchor.start("action_zh" if anchor.group("action_zh") else "action"):])
        elif _TASK_PASSIVE.search(statement):
            units.append(statement)
    return units


def research_task_terms(query: Mapping[str, Any]) -> list[str]:
    """Get bounded discovery preferences, distinct from the required subject anchors."""
    anchor_phrases = [_literal_phrase(term) for group in query["anchors"] for term in group]
    anchor_words = set(" ".join(anchor_phrases).split())
    return [
        token for token in topic_anchor_terms(_literal_phrase(query["query"]))
        if token not in _TASK_STOP_WORDS and token not in anchor_words
        and not (language_codes(token) == ["zh-CN"] and any(token in phrase for phrase in anchor_phrases))
    ][:8]


def _specific_primary_terms(terms: list[str]) -> list[str]:
    return [term for term in terms if term not in _PRIMARY_TITLE_CONTEXT_TERMS]


def _concept_expression(anchors: list[list[str]], languages: list[str], *, prefix: str = "") -> str:
    clauses = []
    for group in anchors:
        aliases = [term for term in group if set(language_codes(term)) & set(languages)] or group
        phrases = list(dict.fromkeys(phrase for term in aliases if (phrase := _literal_phrase(term))))
        if not phrases:
            return ""
        alternatives = " OR ".join(f'{prefix}"{phrase}"' for phrase in phrases)
        clauses.append(f"({alternatives})" if len(phrases) > 1 else alternatives)
    expression = " AND ".join(clauses)
    # Leave space for URL-encoded UTF-8 and the provider's other parameters.
    return expression if len(quote(expression, safe="")) <= 6500 else ""


def _datacite_expression(anchors: list[list[str]]) -> str:
    clauses = []
    for group in anchors:
        phrases = list(dict.fromkeys(
            phrase for term in group if language_codes(term) == ["en"] and (phrase := _literal_phrase(term))
        ))
        if not phrases:
            return ""
        alternatives = " OR ".join(f'"{phrase}"' for phrase in phrases)
        clauses.append(f"(titles.title:({alternatives}) OR descriptions.description:({alternatives}))")
    expression = " AND ".join(clauses)
    return expression if len(quote(expression, safe="")) <= 6500 else ""


def provider_contract_for_query(contract: dict[str, Any], row: Mapping[str, Any]) -> dict[str, Any]:
    query = row["query"]
    languages = language_codes(query)
    method = row["purpose"] == METHOD
    required = row["anchors"]
    indices = row.get("discovery_anchor_groups")
    discovery = required if indices is None else [required[index - 1] for index in indices]
    task = _specific_primary_terms(research_task_terms(row)) if indices is None and not method else []
    preferred = [*discovery, task] if task else discovery
    expression = _concept_expression(preferred, languages)
    arxiv_expression = _concept_expression(preferred, languages, prefix="all:") if "en" in languages else ""
    if task:
        expression = expression or _concept_expression(discovery, languages)
        if "en" in languages:
            arxiv_expression = arxiv_expression or _concept_expression(discovery, languages, prefix="all:")
    datacite = _datacite_expression(discovery) if method and "en" in languages else ""
    return {
        **contract, "languages": languages,
        **({"discipline_hypotheses": discipline_hypotheses(query), "roles": ["method", "evaluation_standard", "baseline"]} if method else {}),
        "research_provider_query": {
            "expression": expression,
            "arxiv_expression": arxiv_expression,
            "method": method,
            **({"datacite_expression": datacite} if datacite else {}),
        },
    }


def _task_match(item: Mapping[str, Any], terms: list[str]) -> tuple[int, int]:
    from .literature_relevance import _contains

    if not terms:
        return 0, 0
    title = _scope_text(item.get("title"))
    abstract = _scope_text(item.get("abstract"))
    in_title = {term for term in terms if _contains(title, term)}
    combined = in_title | {term for term in terms if _contains(abstract, term)}
    return len(combined), len(in_title)


def _title_matches_declared_task(title: str, query: Mapping[str, Any]) -> bool:
    from .literature_relevance import _contains

    return any(_contains(title, term) for term in _specific_primary_terms(research_task_terms(query)))


def _primary_title_probe(item: Mapping[str, Any], query: Mapping[str, Any], task_terms: list[str]) -> bool:
    scope = item.get("research_scope_assessment")
    if not (
        item.get("gate_state") == "review_required"
        and item.get("review_codes") == ["research_scope_material_needed"]
        and isinstance(scope, Mapping)
        and bool(item.get("authors"))
        and any(item.get(field) for field in IDENTIFIER_FIELDS)
    ):
        return False
    if query["query_id"] in (scope.get("primary_title_task_query_ids") or []):
        return True
    anchors = query["anchors"]
    # Exact declared scope with no optional task words can still justify a metadata probe.
    return not task_terms and _anchor_hits(anchors, _scope_text(item.get("title"))) == len(anchors)


def needs_primary_task_material(item: Mapping[str, Any]) -> bool:
    scope = item.get("research_scope_assessment")
    return (isinstance(scope, Mapping) and scope.get("status") == "pending_material"
            and bool(scope.get("primary_material_pending_query_ids")) and not scope.get("primary_title_task_query_ids"))


def _observed_identity_source(item: Mapping[str, Any], query_id: str) -> str:
    provider = item.get("source_provider") or item.get("source")
    if (not isinstance(provider, str) or not provider or item.get("source_type") != "online_search"
            or item.get("gate_state") != "accepted" or not item.get("abstract")
            or not item.get("authors") or not item.get("year")
            or not any(item.get(field) for field in IDENTIFIER_FIELDS)):
        return ""
    return provider if any(
        isinstance(record, Mapping) and record.get("provider") == provider and record.get("query_id") == query_id
        for record in item.get("source_records") or []
    ) else ""


def _prefer_distinct_identity_sources(items: list[dict[str, Any]], query_id: str) -> list[dict[str, Any]]:
    if not items or not (first_provider := _observed_identity_source(items[0], query_id)):
        return items
    # One ready work per observed source first; retain the prior order within each source.
    first, rest = [items[0]], []
    providers = {first_provider}
    for item in items[1:]:
        provider = _observed_identity_source(item, query_id)
        if provider and provider not in providers:
            providers.add(provider)
            first.append(item)
        else:
            rest.append(item)
    return first + rest


def schedule_identity_candidates(items: list[dict[str, Any]], contract: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Share a bounded identity budget, favoring currently usable material within each facet."""
    plan = contract.get("research_queries")
    if not isinstance(plan, list) or not plan:
        return items
    groups: dict[str, dict[str, deque[dict[str, Any]]]] = {}
    facets: dict[str, Mapping[str, Any]] = {}
    for row in plan:
        if isinstance(row, Mapping) and isinstance(row.get("group"), str) and isinstance(row.get("query_id"), str):
            groups.setdefault(row["group"], {}).setdefault(row["query_id"], deque())
            if row.get("anchors") and row.get("query"):
                facets[row["query_id"]] = row
    buckets = [(query, queue) for queries in groups.values() for query, queue in queries.items()]
    unscoped: deque[dict[str, Any]] = deque()
    for item in items:
        query_ids = item.get("research_query_ids") or []
        queue = next((queue for query, queue in buckets if query in query_ids), unscoped)
        queue.append(item)
    title_probes: set[int] = set()
    for queries in groups.values():
        for query, queue in queries.items():
            facet = facets.get(query, {})
            terms = research_task_terms(facet) if facet else []
            prioritized = sorted(
                queue,
                key=lambda item: (
                    item.get("gate_state") == "accepted", bool(item.get("abstract")),
                    *_task_match(item, terms),
                    bool(item.get("authors") and item.get("year")),
                ),
                reverse=True,
            )
            if facet:
                prioritized = _prefer_distinct_identity_sources(prioritized, query)
            if (facet.get("purpose") == PRIMARY and prioritized
                    and prioritized[0].get("gate_state") == "accepted" and prioritized[0].get("abstract")):
                # A title probe can spend an identity slot, not gain evidence eligibility.
                for index, item in enumerate(prioritized[1:], 1):
                    if _primary_title_probe(item, facet, terms):
                        prioritized.insert(1, prioritized.pop(index))
                        title_probes.add(id(item))
                        break
            queries[query] = deque(prioritized)
    first_pass, later_pass = deque(), deque()
    query_groups = [(list(queries.values()), True) for queries in groups.values()] + [([unscoped], False)]
    for queues, scoped in query_groups:
        ready, pending = deque(), deque()
        for queue in queues:
            screened, other = deque(), deque()
            for item in queue:
                (screened if item.get("gate_state") == "accepted" or id(item) in title_probes else other).append(item)
            if screened:
                ready.append(screened)
            if other:
                pending.append(other)
        if scoped and not ready:
            # Leave one early turn for a group that has no screening-passed work.
            for queue in pending:
                first_review = next((i for i, item in enumerate(queue) if item.get("gate_state") == "review_required"), None)
                if first_review is not None:
                    ready.append(deque([queue[first_review]]))
                    del queue[first_review]
                    break
        if ready:
            first_pass.append(ready)
        if remaining := deque(queue for queue in pending if queue):
            later_pass.append(remaining)

    ordered = []
    for rounds in (first_pass, later_pass):
        while rounds:
            group = rounds.popleft()
            queue = group.popleft()
            ordered.append(queue.popleft())
            if queue:
                group.append(queue)
            if group:
                rounds.append(group)
    return ordered


def unscoped_candidate(item: dict[str, Any]) -> dict[str, Any]:
    # Search providers and imported seeds do not get to declare a Core verdict.
    return {key: value for key, value in item.items()
            if key not in {"research_query_ids", "research_evidence_scope", "research_scope_assessment",
                           "provider_observation_conflict", "_provider_response_rank"}}


def research_provider_observation(item: dict[str, Any], query_id: str) -> dict[str, Any]:
    """Start at provider metadata; identity, parsed evidence and decisions are Core outputs."""
    metadata = {
        "title", "authors", "year", "publication", "doi", "doi_normalized", "url", "pdf_url", "abstract", "keywords",
        "pmid", "pmcid", "arxiv_id", "bibcode", "dblp_key", "openalex_id", "openalex_location", "isbn", "source", "source_type", "source_provider",
        "citation_count", "citation_count_status", "citation_count_provenance", "citation_count_observations",
        "retrieved_at", "journal_metrics", "arxiv_version", "document_type", "volume", "issue", "pages_or_article_number", "publisher",
    }
    observation = {name: value for name, value in item.items() if name in metadata}
    origins = item.get("field_provenance")
    if isinstance(origins, Mapping) and isinstance(origins.get("citation_count"), Mapping):
        observation["field_provenance"] = {"citation_count": origins["citation_count"]}
    return {**observation, "research_query_ids": [query_id]}


def research_work_ids(items: list[dict[str, Any]]) -> list[str]:
    return list(dict.fromkeys(row["work_id"] for row in ranked_research_observations(items)))


def _response_rank(item: Mapping[str, Any], fallback: int) -> int:
    value = item.get("_provider_response_rank")
    return value if type(value) is int and value > 0 else fallback


def ranked_research_observations(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"rank": _response_rank(row, index), "work_id": key}
        for index, row in enumerate(items, 1)
        if (key := canonical_work_id(research_provider_observation(row, "")))
    ]


def is_non_paper_observation(item: Mapping[str, Any]) -> bool:
    return str(item.get("document_type") or "").strip().casefold() in _NON_PAPER_TYPES


def _openalex_publication_fingerprint(item: Mapping[str, Any], work: str) -> tuple[str, tuple[str, ...], str] | None:
    location = item.get("openalex_location")
    if (not re.fullmatch(r"doi:10\.[0-9]{4,9}/\S+", work) or work.startswith(f"doi:{ARXIV_DOI_PREFIX}")
            or not isinstance(location, Mapping) or location.get("version") != "publishedVersion"
            or location.get("is_published") is False or canonical_work_id({"doi": location.get("doi")}) != work
            or item.get("arxiv_id") or item.get("arxiv_version")
            or item.get("document_type") not in ("article", "journal-article", "conference-paper")):
        return None
    title = _literal_phrase(str(item.get("title") or ""))
    authors = tuple(_literal_phrase(str(name or "")) for name in item.get("authors") or [])
    year = str(item.get("year") or "").strip()
    return (title, authors, year) if title and authors and all(authors) and re.fullmatch(r"[0-9]{4}", year) else None


def fuse_research_observations(items: list[dict[str, Any]], query: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Combine consistent metadata for one work without borrowing a conflicting abstract."""
    from .literature_metrics import citation_count_origin, merge_citation_origins, reference_citation_count
    from .literature_relevance import _normalized
    from .paper_identity_resolution import _author_overlap, _title_similarity, _year_delta

    candidates: dict[str, dict[str, Any]] = {}
    native_observations: dict[tuple[str, str], dict[str, Any]] = {}
    ranks: dict[str, int] = {}
    for raw in items:
        item = research_provider_observation(raw, query["query_id"])
        provider = str(item.get("source_provider") or item.get("source") or "unknown")
        ranks[provider] = ranks.get(provider, 0) + 1
        work = canonical_work_id(item)
        if not work:
            continue
        source = {"source_type": "online_search", "provider": provider, "query_id": query["query_id"],
                  "provider_rank": _response_rank(raw, ranks[provider])}
        native_id = normalize_openalex_work_id(item.get("openalex_id")) if provider == "openalex" else ""
        if native_id:
            source["openalex_id"] = native_id
            native_observations.setdefault((work, native_id), item)
            if isinstance(item.get("openalex_location"), Mapping):
                source["openalex_location"] = dict(item["openalex_location"])
        if item.get("document_type"):
            source["document_type"] = item["document_type"]
        current = candidates.setdefault(work, {**item, "source_records": [], "source_type": "online_search"})
        current["source_records"].append(source)
        if is_non_paper_observation(current) != is_non_paper_observation(item):
            if not is_non_paper_observation(item):
                candidates[work] = {**item, "source_records": current["source_records"], "source_type": "online_search"}
            continue
        left, right = current.get("title"), item.get("title")
        similar = _title_similarity(left, right)
        overlap = _author_overlap(current.get("authors"), item.get("authors"))
        year_delta = _year_delta(current.get("year"), item.get("year"))
        prior_native_id = normalize_openalex_work_id(current.get("openalex_id"))
        inconsistent_native_ids = bool(prior_native_id and native_id and prior_native_id != native_id)
        # A provider work ID does not prove that two landing records are the same document version.
        different_native_locations = (work.startswith("openalex_id:") and current.get("url") and item.get("url")
                                      and current["url"] != item["url"])
        if ((similar is not None and similar < .92) or overlap == 0 or (year_delta is not None and year_delta > 1)
                or different_native_locations
                or (current.get("arxiv_version") or "") != (item.get("arxiv_version") or "")):
            current["provider_observation_conflict"] = True
            continue
        if inconsistent_native_ids:
            prior = native_observations.get((work, prior_native_id), {})
            shape = _openalex_publication_fingerprint(item, work)
            abstracts = {_normalized(row.get("abstract")) for row in (prior, item)} - {""}
            if shape and shape == _openalex_publication_fingerprint(prior, work) and len(abstracts) <= 1:
                # Record bibliographic agreement without borrowing content across index entries.
                source["observation_resolution"] = "same_published_doi"
            else:
                current["provider_observation_conflict"] = True
            continue
        # Only fill missing metadata; document versions and parsed evidence are not transferred here.
        origins = dict(current.get("field_provenance") or {})
        if native_id and not prior_native_id:
            current["openalex_id"] = native_id
            origins["openalex_id"] = provider
        for field in ("title", "abstract", "authors", "year", "publication", "document_type", "volume", "issue", "pages_or_article_number"):
            if not current.get(field) and item.get(field):
                current[field] = item[field]
                origins[field] = provider
        excerpt = _normalized(current.get("abstract"))
        if excerpt and _normalized(item.get("abstract")).startswith(excerpt + " "):
            current["abstract"] = item["abstract"]
            origins["abstract"] = provider
        accept_count = reference_citation_count(current) is None and reference_citation_count(item) is not None
        origins["citation_count"] = merge_citation_origins(citation_count_origin(current), citation_count_origin(item), prefer_second=accept_count)
        if accept_count:
            current["citation_count"] = item["citation_count"]
        current["field_provenance"] = origins

    task_terms = research_task_terms(query)
    anchors = query["anchors"]
    task_evidence = [anchors[index - 1] for index in _evidence_group_indices(query, len(anchors))]
    if query["purpose"] == PRIMARY and not task_evidence and (terms := _specific_primary_terms(task_terms)):
        task_evidence = [terms]

    def rank_key(item: dict[str, Any]) -> tuple[int, int, int, int, int, int, float]:
        title = _scope_text(item.get("title"))
        abstract = _scope_text(item.get("abstract"))
        provider_ranks: dict[str, int] = {}
        for source in item["source_records"]:
            provider_ranks.setdefault(source["provider"], source["provider_rank"])
        evidence_ready = not (item.get("provider_observation_conflict") or is_non_paper_observation(item))
        supported = _anchor_hits(task_evidence, *_primary_task_units(item.get("abstract"))) if task_evidence else 0
        return (int(evidence_ready), _anchor_hits(anchors, title, abstract), supported, *_task_match(item, task_terms), _anchor_hits(anchors, title),
                sum(1 / (20 + value) for value in provider_ranks.values()))

    return sorted(candidates.values(), key=rank_key, reverse=True)


def method_citation_allowed(value: Any) -> bool:
    return (isinstance(value, Mapping) and value.get("citation_role") in METHOD_CITATION_ROLES
            and value.get("target_section") in METHOD_CITATION_SECTIONS
            and not value.get("claim_ids") and not value.get("data_role_ids"))


def has_research_scope(item: Mapping[str, Any]) -> bool:
    return bool(item.get("research_evidence_scope") or item.get("research_query_ids"))


def scoped_identity_verified(item: Mapping[str, Any]) -> bool:
    purpose = item.get("research_evidence_scope")
    if purpose not in (PRIMARY, METHOD):
        return False
    expected = "accepted_context_only" if purpose == METHOD else "accepted_active"
    assessment = item.get("postfetch_relevance")
    identity = item.get("identity_resolution_receipt")
    work = canonical_work_id(dict(item))
    if (not work or item.get("postfetch_state") != expected
            or item.get("identity_resolution_status") not in _RESOLVED_IDENTITY
            or not isinstance(assessment, Mapping) or assessment.get("status") != expected or assessment.get("work_id") != work
            or not isinstance(identity, Mapping) or identity.get("status") not in _RESOLVED_IDENTITY):
        return False
    resolved = identity.get("resolved")
    scope = assessment.get("research_scope")
    bound = identity.get("input")
    ids = bound.get("stable_identifiers") if isinstance(bound, Mapping) else None
    if item.get("arxiv_version"):
        if (not isinstance(ids, Mapping) or ids.get("arxiv_id") != item.get("arxiv_id")
                or ids.get("arxiv_version") != item.get("arxiv_version")):
            return False
    if work.startswith("openalex_id:"):
        native_id = normalize_openalex_work_id(work.removeprefix("openalex_id:"))
        if (not native_id or native_id != normalize_openalex_work_id(item.get("openalex_id"))
                or not isinstance(ids, Mapping) or native_id != normalize_openalex_work_id(ids.get("openalex_id"))):
            return False
    return (isinstance(resolved, Mapping) and resolved.get("work_id") == work
            and isinstance(scope, Mapping) and scope.get("purpose") == purpose and scope.get("status") == "matched")


def completed_scope_fields(target: Mapping[str, Any], incoming: Mapping[str, Any]) -> dict[str, Any]:
    """Resume an unverified observation only for the same work, text and purpose."""
    purpose = target.get("research_evidence_scope")
    if purpose not in (PRIMARY, METHOD) or purpose != incoming.get("research_evidence_scope"):
        return {}
    if (scoped_identity_verified(target) or not scoped_identity_verified(incoming)
            or any(target.get(field) != incoming.get(field) for field in ("title", "abstract", "arxiv_version", "document_version"))):
        return {}
    work = canonical_work_id(dict(target))
    if not work or work != canonical_work_id(dict(incoming)):
        return {}
    return {field: incoming[field] for field in SCOPE_RESULT_FIELDS if field in incoming}


def research_scope_assessment(
    item: Mapping[str, Any], contract: Mapping[str, Any],
    *, query_checks: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    from .literature_relevance import classify_content_roles
    from .literature_pdf_abstract import without_unverified_pdf_abstract

    item = without_unverified_pdf_abstract(dict(item))

    ids = item.get("research_query_ids")
    queries = contract.get("research_queries")
    if not isinstance(ids, list) or not ids or not isinstance(queries, list):
        return None
    scoped = [row for row in queries if isinstance(row, Mapping) and row.get("query_id") in ids]
    if not scoped:
        return {"status": "mismatch", "purpose": "", "matched_query_ids": [], "query_ids": ids}

    title = _scope_text(item.get("title"))
    abstract = _scope_text(item.get("abstract"))
    body_source = item.get("abstract") if abstract else item.get("pdf_text_excerpt")
    body = abstract or _scope_text(body_source)
    method_units = []
    if any(row["purpose"] == METHOD for row in scoped):
        for raw in _ABSTRACT_UNITS.split(str(body_source or "")):
            unit = _TASK_SECTION.sub("", _scope_text(raw))
            statement = _TASK_CONTEXT_SUFFIX.split(unit, maxsplit=1)[0]
            if _is_current_statement(statement):
                method_units.append(statement)
    methods = classify_content_roles({"abstract": " ".join(method_units)})
    has_method = any(methods[role]["supported"] for role in ("method", "evaluation_standard", "baseline"))
    matches = []
    contribution_matches = []
    primary_pending = []
    primary_title_tasks = []
    primary_task_pending = []
    primary_anchor_checks: dict[str, dict[str, list[int]]] = {}
    task_units: list[str] | None = None
    pending = False
    for row in scoped:
        groups = row.get("anchors") or []
        evidence = abstract if row["purpose"] == PRIMARY else body
        missing_groups = [index for index, group in enumerate(groups, 1) if not _anchor_hits([group], title, evidence)]
        covered = len(groups) - len(missing_groups)
        check: dict[str, Any] = {"status": "mismatch", "reason": "scope_anchors_missing", "missing_anchor_groups": missing_groups}
        if query_checks is not None:
            query_checks[row["query_id"]] = check
        evidence_indices = _evidence_group_indices(row, len(groups))
        missing = []
        if evidence_indices:
            if task_units is None:
                task_units = _primary_task_units(item.get("abstract"))
            supported = [index for index in evidence_indices if _anchor_hits([groups[index - 1]], *task_units)]
            missing = [index for index in evidence_indices if index not in supported]
            primary_anchor_checks[row["query_id"]] = {"required": evidence_indices, "supported": supported, "missing": missing}
        if row["purpose"] == PRIMARY and not abstract:
            if covered:
                check.update(status="pending_material", reason="primary_abstract_missing")
                pending = True
                primary_pending.append(row["query_id"])
                if covered == len(groups) and _title_matches_declared_task(title, row):
                    primary_title_tasks.append(row["query_id"])
            continue
        if not groups or covered != len(groups):
            if not body and covered:
                pending = True
                check.update(status="pending_material", reason="method_abstract_missing")
            continue
        if missing:
            check.update(status="pending_material", reason="primary_task_evidence_missing")
            pending = True
            primary_pending.append(row["query_id"])
            primary_task_pending.append(row["query_id"])
            continue
        if row["purpose"] == METHOD:
            if not body:
                pending = True
                check.update(status="pending_material", reason="method_abstract_missing")
                continue
            body_missing = [index for index, group in enumerate(groups, 1) if not _anchor_hits([group], *method_units)]
            if body_missing:
                check.update(reason="method_body_anchors_missing", missing_anchor_groups=body_missing)
                continue
            if not has_method:
                if not _anchored_method_contribution(method_units, groups):
                    check["reason"] = "method_contribution_missing"
                    continue
                contribution_matches.append(row["query_id"])
        check.update(status="matched", reason="scope_matched")
        matches.append(row)
    purpose = PRIMARY if any(row["purpose"] == PRIMARY for row in matches) else METHOD if matches else ""
    return {"status": "matched" if matches else "pending_material" if pending else "mismatch",
            "purpose": purpose, "matched_query_ids": [row["query_id"] for row in matches],
            "query_ids": [row["query_id"] for row in scoped],
            **({"primary_material_pending_query_ids": primary_pending} if primary_pending else {}),
            **({"primary_title_task_query_ids": primary_title_tasks} if primary_title_tasks else {}),
            **({"primary_task_evidence_pending_query_ids": primary_task_pending} if primary_task_pending else {}),
            **({"primary_evidence_anchor_checks": primary_anchor_checks} if primary_anchor_checks else {}),
            **({"anchored_contribution_query_ids": contribution_matches} if contribution_matches else {})}
