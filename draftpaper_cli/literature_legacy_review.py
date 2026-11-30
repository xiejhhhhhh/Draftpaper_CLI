"""Explicit, bounded import of the former compact literature review table.

These author annotations are historical notes, never admission decisions or
current scientific analysis. No links or external resources are followed.
"""

from __future__ import annotations

import hashlib
import re
from copy import deepcopy
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote
from xml.etree.ElementTree import Element, SubElement

from .literature_review_model import CONTENT_FIELDS, _localized


_HEADERS = ("优先级", "论文与初筛内容", "限定引用角色", "阅读证据状态", "建议准入", "引用权重", "相关性", "期刊名称与权威性")
_FIELDS = {"问题": "research_question", "数据": "data_used", "方法": "methods", "结果与任务边界": "scientific_results", "限制与待核查": "limitations"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}


class _ReviewTree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("root")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = SubElement(self.stack[-1], tag, {key: value or "" for key, value in attrs})
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data: str) -> None:
        parent = self.stack[-1]
        if len(parent):
            parent[-1].tail = (parent[-1].tail or "") + data
        else:
            parent.text = (parent.text or "") + data


def _text(node: Element) -> str:
    return " ".join("".join(node.itertext()).split())


def _title(cell: Element) -> str:
    parts = [cell.text or ""]
    for child in cell:
        if child.tag in {"a", "details"}:
            break
        if child.tag not in {"b", "strong"}:
            parts.append("".join(child.itertext()))
        parts.append(child.tail or "")
    return " ".join(" ".join(parts).split())


def _notes(cell: Element) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for details in cell.findall(".//details"):
        name = None
        for child in details:
            if child.tag in {"h3", "h4"}:
                name = _FIELDS.get(_text(child))
            elif name and child.tag in {"p", "ul", "ol"}:
                text = _text(child)
                previous = fields.get(name)
                if previous:
                    text = previous + "\n" + text
                fields[name] = text
    return {name: _localized(value) for name, value in fields.items()}


def read_structured_screening_markdown(content: bytes) -> list[dict[str, Any]]:
    """Read explicit legacy screening fields, not arbitrary Markdown prose."""
    cards: list[dict[str, Any]] = []
    current = None
    fence = ""
    for number, line in enumerate(content.decode("utf-8-sig").splitlines(), 1):
        delimiter = re.fullmatch(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if delimiter:
            marker, suffix = delimiter.groups()
            if not fence:
                fence = marker
            elif marker.startswith(fence) and not suffix.strip():
                fence = ""
            continue
        if fence:
            continue
        heading = re.fullmatch(r"##\s+([^\s|]+)\s*\|\s*(\S.*)", line)
        if heading:
            current = {"key": heading[1], "title": heading[2], "summary": {}, "source_line": number}
            cards.append(current)
            continue
        if line.startswith("#"):
            current = None
        if current is None:
            continue
        field = re.fullmatch(r"-\s+([a-zA-Z_]+)\s*[:：]\s*(\S.*)", line)
        if not field:
            continue
        name, value = field[1].casefold(), field[2]
        if name in {*CONTENT_FIELDS, "read_status"}:
            target = current["summary"]
        elif name in {"doi", "year", "version", "admission_reason"}:
            target = current
        else:
            continue
        if name in target:
            raise ValueError(f"Duplicate structured screening field on line {number}")
        target[name] = value
    if not cards:
        raise ValueError("No structured Markdown screening records found; supply explicit field records instead")
    return cards


def import_compact_review(index: Path, existing: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
    """Return preserved canonical records, or None for a different table format."""
    with index.open("rb") as handle:
        content = handle.read(8 * 1024 * 1024 + 1)
    return import_compact_review_bytes(content, existing)


def import_compact_review_bytes(content: bytes, existing: list[dict[str, Any]], *, matched_only: bool = False) -> list[dict[str, Any]] | None:
    if len(content) > 8 * 1024 * 1024:
        raise ValueError("Legacy review exceeds the 8 MiB import budget")
    parser = _ReviewTree()
    parser.feed(content.decode("utf-8-sig"))
    table = next((table for table in parser.root.iter("table") if tuple(_text(node) for node in table.iter("th")) == _HEADERS), None)
    if table is None:
        return None
    records = deepcopy(existing)
    by_key: dict[str, list[dict[str, Any]]] = {}
    for item in records:
        by_key.setdefault(str(item.get("bibtex_key") or "").casefold(), []).append(item)
    seen = set()
    matched = []
    source_hash = "sha256:" + hashlib.sha256(content).hexdigest()
    for row in table.iter("tr"):
        cells = row.findall("td")
        if not cells:
            continue
        if len(cells) != len(_HEADERS):
            raise ValueError("Legacy review row has an incompatible column contract")
        paper = cells[1]
        key_node = paper.find("b")
        if key_node is None:
            key_node = paper.find("strong")
        key = _text(key_node).casefold() if key_node is not None else ""
        matches = by_key.get(key, [])
        if not key or len(matches) != 1 or key in seen:
            raise ValueError("Legacy review identity must match exactly one existing citation key")
        item = matches[0]
        if _title(paper).casefold() != " ".join(str(item.get("title") or "").split()).casefold():
            raise ValueError("Legacy review title does not match the existing identity")
        for link in paper.iter("a"):
            href = link.get("href", "")
            if href.startswith("https://doi.org/"):
                doi = unquote(href.removeprefix("https://doi.org/")).casefold()
                if doi != str(item.get("doi") or "").casefold().removeprefix("https://doi.org/"):
                    raise ValueError("Legacy review DOI conflicts with the existing identity")
        seen.add(key)
        matched.append(item)
        priority = _text(cells[0])
        if priority.isdigit() and "screening_reading_order" not in item:
            item["screening_reading_order"] = int(priority)
        item.setdefault("screening_citation_role", _text(cells[2]))
        item.setdefault("screening_admission_suggestion", _text(cells[4]))
        item["legacy_review_notes"] = {
            "status": "pending_dependency_review", "source_sha256": source_hash,
            "fields": _notes(paper), "reading_statement": _text(cells[3]),
            "observed_scores": {"citation_weight": _text(cells[5]), "relevance": _text(cells[6])},
        }
        metric_text = _text(cells[7])
        quartile = re.search(r"\bJCR\s+(Q[1-4])\b", metric_text, re.I)
        factor = re.search(r"\bIF\s+([0-9]+(?:\.[0-9]+)?)\b", metric_text)
        year = re.search(r"(?:指标年份|metric year)\s*[:：]?\s*(\d{4})", metric_text, re.I)
        provider = (cells[7][-1].tail or "") if len(cells[7]) else ""
        item.setdefault("journal_metrics", {
            "jcr_quartile": quartile[1].upper() if quartile else None,
            "impact_factor": float(factor[1]) if factor else None,
            "year": int(year[1]) if year else None,
            "provider": provider.split("·")[0].strip(), "source_sha256": source_hash,
            "status": "legacy_observation_unverified",
            "applicability": "not_applicable" if "不适用" in metric_text else "not_established",
        })
    return matched if matched_only else records
