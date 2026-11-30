"""Optional bibliometrics, without inventing measurements for missing data."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime, timezone
import re
from typing import Any


def optional_citation_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, str):
        text = value.strip()
        if not text or not text.isascii() or not text.isdecimal():
            return None
        try:
            return int(text)
        except ValueError:
            return None
    return None


def reference_citation_count(item: Mapping[str, Any]) -> int | None:
    for field in ("citation_count", "citationCount"):
        count = optional_citation_count(item.get(field))
        if count is not None:
            return count
    return None


def citation_count_field(item: Mapping[str, Any]) -> str:
    for field in ("citation_count", "citationCount"):
        if optional_citation_count(item.get(field)) is not None:
            return field
    return "citationCount" if "citation_count" not in item and "citationCount" in item else "citation_count"


def utc_retrieval_time() -> str:
    return datetime.now(timezone.utc).isoformat()


def _timestamp(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value[:-1] + "+00:00" if value.endswith("Z") else value)
    except ValueError:
        return None
    return value if parsed.tzinfo is not None else None


def citation_metric_fields(value: Any, provider: str, source_field: str, retrieved_at: str | None = None) -> dict[str, Any]:
    count = optional_citation_count(value)
    provider = provider if re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", provider) else "unknown"
    timestamp = _timestamp(retrieved_at)
    status = "observed" if timestamp else "reported_time_unknown"
    if count is None:
        status = "not_supplied" if value is None or value == "" else "invalid"
    return {"citation_count": count, "field_provenance": {"citation_count": {
        "value": count, "provider": provider, "source_field": source_field,
        "retrieved_at": timestamp, "status": status,
    }}}


def retrieved_citation_fields(value: Any, provider: str, source_field: str) -> dict[str, Any]:
    return citation_metric_fields(value, provider, source_field, utc_retrieval_time())


def citation_count_origin(item: Mapping[str, Any]) -> dict[str, Any]:
    field = citation_count_field(item)
    fallback = citation_metric_fields(item.get(field), str(item.get("source_provider") or item.get("source") or "unknown"),
                                      field, item.get("retrieved_at"))["field_provenance"]["citation_count"]
    provenance = item.get("field_provenance")
    supplied = provenance.get("citation_count") if isinstance(provenance, Mapping) else None
    if supplied is None:
        return fallback
    required = {"value", "provider", "source_field", "retrieved_at", "status"}
    if isinstance(supplied, Mapping) and required <= supplied.keys():
        same_value = type(supplied["value"]) is type(fallback["value"]) and supplied["value"] == fallback["value"]
        timestamp_valid = supplied["retrieved_at"] is None or _timestamp(supplied["retrieved_at"]) is not None
        provider_valid = isinstance(supplied["provider"], str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", supplied["provider"])
        status = supplied["status"]
        status_valid = isinstance(status, str) and status in {"observed", "reported_time_unknown", "not_supplied", "invalid", "unbound_legacy"}
        alternatives = supplied.get("alternative_observations", [])
        alternatives_valid = isinstance(alternatives, list) and all(isinstance(part, Mapping) for part in alternatives)
        if same_value and timestamp_valid and provider_valid and status_valid and alternatives_valid and (status != "observed" or supplied["retrieved_at"]):
            return deepcopy(dict(supplied))
    fallback["retrieved_at"] = None
    fallback["status"] = "unbound_legacy"
    fallback["legacy_origin"] = deepcopy(supplied)
    return fallback


def merge_citation_origins(first: Mapping[str, Any], second: Mapping[str, Any], *, prefer_second: bool) -> dict[str, Any]:
    chosen, other = (second, first) if prefer_second else (first, second)
    selected = {key: deepcopy(value) for key, value in chosen.items() if key != "alternative_observations"}
    alternatives = []
    candidates = [*(chosen.get("alternative_observations") or []),
                  {key: value for key, value in other.items() if key != "alternative_observations"},
                  *(other.get("alternative_observations") or [])]
    for candidate in candidates:
        if isinstance(candidate, Mapping) and candidate != selected and candidate not in alternatives:
            alternatives.append(deepcopy(dict(candidate)))
    if alternatives:
        selected["alternative_observations"] = alternatives
    return selected
