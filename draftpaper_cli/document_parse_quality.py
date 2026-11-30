"""Deterministic PDF extraction quality checks used by the parser router."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, BinaryIO


EXTRACTION_QUALITY_POLICY = "dpl.extraction_quality.standard_sections.v2"
PARSE_CAPABILITIES = frozenset({"text", "tables", "formulas"})


def parse_capability_requirements(values: Iterable[str]) -> frozenset[str]:
    if not isinstance(values, (list, tuple, set, frozenset)) or any(
        not isinstance(value, str) or value not in PARSE_CAPABILITIES for value in values
    ):
        raise ValueError("Parse capabilities must be explicit text, tables or formulas names")
    return frozenset(values)


class _TableContentParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.table = self.row = self.cell = 0
        self.has_content = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self.table += 1
        elif self.table and tag == "tr":
            self.row += 1
        elif self.table and self.row and tag in {"td", "th"}:
            self.cell += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "table":
            self.table = max(0, self.table - 1)
            if not self.table:
                self.row = self.cell = 0
        elif tag == "tr":
            self.row = max(0, self.row - 1)
            self.cell = 0
        elif tag in {"td", "th"}:
            self.cell = max(0, self.cell - 1)

    def handle_data(self, data: str) -> None:
        if self.table and self.row and self.cell and data.strip():
            self.has_content = True


def _has_table_markup(text: str) -> bool:
    lines = text.splitlines()
    for index in range(1, len(lines) - 1):
        header, separator, row = lines[index - 1:index + 2]
        cells = [cell.strip() for cell in separator.strip().strip("|").split("|")]
        if all("|" in line for line in (header, separator, row)) and len(cells) >= 2 and all(
            re.fullmatch(r":?-{3,}:?", cell) for cell in cells
        ) and any(cell.strip() for cell in row.strip().strip("|").split("|")):
            return True
    if "<table" in text.lower():
        parser = _TableContentParser()
        parser.feed(text)
        return parser.has_content
    return False


def normalized_parse_capabilities(document: Mapping[str, Any]) -> set[str]:
    """Report present structures, not completeness or scientific correctness."""
    quality = document.get("quality")
    if not isinstance(quality, Mapping) or quality.get("status") not in (
        "passed", "remote_markdown", "remote_structured",
    ):
        return set()
    pages = document.get("pages")
    if not isinstance(pages, list):
        return set()
    capabilities = set()
    for page in pages:
        blocks = page.get("blocks") if isinstance(page, Mapping) else None
        if not isinstance(blocks, list):
            continue
        texts = []
        for block in blocks:
            text = block.get("text") if isinstance(block, Mapping) else None
            if not isinstance(text, str) or not text.strip():
                continue
            texts.append(text)
            capabilities.add("text")
            if block.get("type") in ("table", "table_body"):
                capabilities.add("tables")
            if block.get("type") in ("formula", "equation", "interline_equation"):
                capabilities.add("formulas")
        text = "\n".join(texts)
        if _has_table_markup(text):
            capabilities.add("tables")
        if re.search(r"\$\$\s*\S[\s\S]*?\$\$|\\\[\s*\S[\s\S]*?\\\]", text):
            capabilities.add("formulas")
    return capabilities


def extract_pypdf_pages(path: str | Path | BinaryIO, *, max_pages: int | None = None) -> list[dict[str, Any]]:
    try:
        from pypdf import PdfReader
    except Exception:
        return []
    try:
        reader = PdfReader(str(path) if isinstance(path, (str, Path)) else path)
    except Exception:
        return []
    pages: list[dict[str, Any]] = []
    for index, page in enumerate(reader.pages[:max_pages] if max_pages else reader.pages, start=1):
        try:
            text = page.extract_text(extraction_mode="layout") or ""
        except (TypeError, AttributeError, Exception):
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
        pages.append({"page": index, "text": str(text), "char_count": len(str(text))})
    return pages


def assess_extraction_quality(pages: list[dict[str, Any]], *, purpose: str = "evidence") -> dict[str, Any]:
    page_count = len(pages)
    counts = [int(page.get("char_count") or len(str(page.get("text") or ""))) for page in pages]
    total_chars = sum(counts)
    empty_pages = sum(1 for count in counts if count < 20)
    text = "\n".join(str(page.get("text") or "") for page in pages)
    replacement_count = text.count("\ufffd")
    nonempty_lines = [line.strip() for line in text.splitlines() if line.strip()]
    short_line_ratio = sum(1 for line in nonempty_lines if len(line) <= 4) / max(1, len(nonempty_lines))
    repeated_lines = {line for line in nonempty_lines if nonempty_lines.count(line) >= max(3, page_count)}
    reasons: list[str] = []
    if page_count == 0:
        reasons.append("no_pages_extracted")
    if page_count and empty_pages / page_count >= 0.35:
        reasons.append("empty_text_ratio_high")
    if total_chars == 0:
        reasons.append("scan_likelihood_high")
    if total_chars and replacement_count / total_chars >= 0.01:
        reasons.append("garbled_text_high")
    if short_line_ratio >= 0.45:
        reasons.append("fragmented_text")
    if repeated_lines and len(repeated_lines) >= 2:
        reasons.append("repeated_header_footer_suspected")
    if purpose in {"tables", "formulas", "evidence", "full"} and not re.search(r"\b(methods?|results?|discussion|table|figure|方法|结果|讨论|表|图)\b", text, flags=re.I):
        reasons.append("requested_section_or_block_missing")
    return {
        "schema_version": "dpl.extraction_quality.v1",
        "policy_id": EXTRACTION_QUALITY_POLICY,
        "status": "passed" if not reasons else "upgrade_recommended",
        "purpose": purpose,
        "page_count": page_count,
        "total_chars": total_chars,
        "chars_per_page": counts,
        "empty_page_ratio": round(empty_pages / max(1, page_count), 4),
        "replacement_char_ratio": round(replacement_count / max(1, total_chars), 6),
        "short_line_ratio": round(short_line_ratio, 4),
        "repeated_line_count": len(repeated_lines),
        "reason_codes": reasons,
    }
