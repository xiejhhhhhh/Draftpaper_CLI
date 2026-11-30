"""Stable, privacy-safe acquisition failures and manual handoff records."""

from __future__ import annotations

import re
import subprocess
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Any, Mapping
from urllib.parse import quote, urlsplit, urlunsplit


FAILURE_ACTIONS = {
    "auth_required": "Configure the provider's authorized CLI/API credentials; browser login is separate.",
    "auth_failed": "Correct the provider's CLI/API credentials before retrying.",
    "access_restricted": "Obtain a permitted author/open copy or use your authorized access manually; do not bypass restrictions.",
    "not_found": "Check the title and DOI, then register a permitted local copy if available.",
    "no_open_fulltext": "Keep the metadata/abstract and supply a permitted local full text if needed.",
    "rate_limited": "Resume only after Retry-After; already completed works need not be fetched again.",
    "timeout": "Resume this failed work with a bounded timeout.",
    "network_error": "Check connectivity and resume only this failed work.",
    "provider_unavailable": "Use an existing supported provider or supply a permitted local copy.",
    "invalid_content": "Supply a valid article document; a verification page is not full text.",
    "identity_conflict": "Review the document identity before binding or reading it.",
    "parse_failed": "Keep the source document and retry an authorized supported parser.",
    "low_quality": "Review the extraction quality before using its text as evidence.",
    "body_access_restricted": "Review current source permissions and rebind permitted evidence before reading or fetching its body.",
    "stale_input": "Review the changed work identity or document intent and prepare a new request.",
    "ambiguous_staged_material": "Review the multiple staged receipts for this request; preserve historical files and supply the intended permitted material through Core rather than automatically refetching.",
    "unsafe_staged_material": "Repair the unsafe staged-material locator through Core before reuse; do not follow it or automatically refetch.",
}
RETRYABLE = {"rate_limited", "timeout", "network_error"}


class _ArticleMarkup(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.document = False
        self.challenge = False

    def handle_decl(self, decl: str) -> None:
        if decl.casefold().split()[:2] == ["doctype", "html"]:
            self.document = True

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"html", "head", "body"}:
            self.document = True
        for name, value in attrs:
            if name in {"id", "class"} and set((value or "").casefold().split()) & {
                "cf-challenge", "challenge-form", "cf-turnstile", "g-recaptcha", "h-captcha",
            }:
                self.challenge = True


def article_text_failure(text: str) -> str | None:
    """Reject document/challenge wrappers, not normal article HTML tables."""
    if not text.strip():
        return "no_open_fulltext"
    # A paper about web technologies can legitimately include HTML examples.
    prose = re.sub(r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*(?:\n|$)", "", text)
    markup = _ArticleMarkup()
    markup.feed(prose)
    markup.close()
    return "invalid_content" if markup.document or markup.challenge else None


def public_locator(value: Any) -> str:
    """Drop URL credentials, queries and fragments from public diagnostics."""
    text = str(value or "").strip()
    if not text.lower().startswith(("http://", "https://")):
        return text
    try:
        parts = urlsplit(text)
        return urlunsplit((parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path, "", ""))
    except ValueError:
        return ""


def failure_reason(result: Mapping[str, Any] | BaseException) -> str:
    if isinstance(result, BaseException):
        if isinstance(result, (TimeoutError, subprocess.TimeoutExpired)):
            return "timeout"
        if isinstance(result, (ConnectionError, OSError)):
            return "network_error"
        text = str(result).casefold()
        code = str(getattr(result, "code", "")).casefold()
        status = getattr(result, "status_code", None)
    else:
        code = str(result.get("reason") or result.get("code") or "").casefold()
        status = result.get("http_status") or result.get("status_code")
        text = str(result.get("error") or result.get("stderr") or "").casefold()
    if code in FAILURE_ACTIONS:
        return code
    if str(status) in {"401", "403", "404", "410", "429"}:
        return {"401": "auth_required", "403": "access_restricted", "404": "not_found", "410": "provider_unavailable", "429": "rate_limited"}[str(status)]
    for pattern, reason in (
        (r"\b401\b|not.configured|missing.*(?:api.key|token)|authentication required", "auth_required"),
        (r"invalid.*(?:credential|api.key|token)|authentication failed", "auth_failed"),
        (r"\b403\b|no_access|access.denied|paywall|forbidden", "access_restricted"),
        (r"\b429\b|rate.limit", "rate_limited"),
        (r"\b410\b|not_supported|retired|gone", "provider_unavailable"),
        (r"\b404\b|no_result|not.found", "not_found"),
        (r"timed.out|timeout", "timeout"),
        (r"connection|network|dns|temporary.*failure", "network_error"),
    ):
        if re.search(pattern, code + " " + text):
            return reason
    return "provider_unavailable"


def retry_after_seconds(result: Mapping[str, Any] | BaseException) -> float:
    if isinstance(result, BaseException):
        value = getattr(result, "retry_after_seconds", 0)
    else:
        headers = result.get("headers") or {}
        value = result.get("retry_after_seconds")
        if value is None and isinstance(headers, Mapping):
            value = next((entry for key, entry in headers.items() if str(key).casefold() == "retry-after"), 0)
    try:
        return max(0.0, float(value or 0))
    except (TypeError, ValueError):
        try:
            target = parsedate_to_datetime(str(value))
            return max(0.0, (target - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return 0.0


def acquisition_failure(
    item: Mapping[str, Any], decision: Mapping[str, Any], *, reason: str, attempts: int, retry_after: float = 0,
) -> dict[str, Any]:
    doi = str(item.get("doi") or "").strip()
    landing = "https://doi.org/" + quote(doi, safe="/():") if re.fullmatch(r"10\.\d{4,9}/[^\s?#]+", doi, re.IGNORECASE) else public_locator(item.get("url"))
    aliases = item.get("identity_aliases") or item.get("aliases") or []
    return {
        "work_id": str(decision.get("work_id") or item.get("work_id") or ""),
        "query": public_locator(decision.get("query")),
        "reason": reason,
        "attempts": attempts,
        "retry_after_seconds": retry_after,
        "handoff": {
            "work_id": str(decision.get("work_id") or item.get("work_id") or ""),
            "title": str(item.get("title") or ""),
            "doi": doi,
            "aliases": aliases if isinstance(aliases, list) else [str(aliases)],
            "needed": "permitted article full text",
            "landing_url": landing,
            "save_to": "references/pdfs/",
            "next_action": FAILURE_ACTIONS[reason] + " Register the local attachment through Core's existing source import/sync and parse workflow; do not edit HTML or mark it confirmed.",
        },
    }
