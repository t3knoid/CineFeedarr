"""Issue #23: non-destructive normalization of SourceEntry payloads.

Adapters retain their own provenance and any unrecognized source metadata.
This module does not resolve or approve TMDB candidates.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .base import SourceEntry

COMMON_FIELDS = (
    "url",
    "source_url",
    "director",
    "country",
    "runtime_minutes",
    "original_title",
    "release_year",
    "source_collection",
    "festival_year",
    "festival_section",
    "premiere",
    "synopsis",
)
TEXT_LIST_FIELDS = ("festival_sections", "source_collections")
INT_LIST_FIELDS = ("festival_years",)


def _optional_text(value: object, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be text or None")
    return value.strip() or None


def _optional_int(value: object, field: str, minimum: int, maximum: int) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise ValueError(f"{field} must be an integer between {minimum} and {maximum}, or None")
    return value


def _text_list(value: object, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValueError(f"{field} must be a list of text values")
    normalized = [_optional_text(item, field) for item in value]
    return [item for item in normalized if item is not None]


def _int_list(value: object, field: str, minimum: int, maximum: int) -> list[int]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list of integers")
    result: list[int] = []
    for item in value:
        normalized = _optional_int(item, field, minimum, maximum)
        if normalized is not None:
            result.append(normalized)
    return result


def normalize_entry(entry: SourceEntry) -> SourceEntry:
    """Return a validated copy; never mutate the adapter's original entry.

    Unknown payload keys are retained, including Letterboxd-specific metadata.
    No TMDB identifier is generated or inferred.
    """
    source = _optional_text(entry.source, "source")
    external_id = _optional_text(entry.external_id, "external_id")
    title = _optional_text(entry.title, "title")
    if not all((source, external_id, title)):
        raise ValueError("source, external_id and title are required")
    if entry.year is not None:
        _optional_int(entry.year, "year", 1870, 2100)
    if not isinstance(entry.payload, dict):
        raise ValueError("payload must be a dictionary")
    payload = dict(entry.payload)
    # Preserve existing 'url' keys and expose the normalized source_url alias.
    if "url" not in payload and "source_url" in payload:
        payload["url"] = payload["source_url"]
    if "source_url" not in payload and "url" in payload:
        payload["source_url"] = payload["url"]
    for field in COMMON_FIELDS:
        value = payload.get(field)
        if field in {"runtime_minutes"}:
            payload[field] = _optional_int(value, field, 0, 10000)
        elif field in {"release_year", "festival_year"}:
            payload[field] = _optional_int(value, field, 1870, 2100)
        else:
            payload[field] = _optional_text(value, field)
    for field in TEXT_LIST_FIELDS:
        payload[field] = _text_list(payload.get(field), field)
    for field in INT_LIST_FIELDS:
        payload[field] = _int_list(payload.get(field), field, 1870, 2100)
    return replace(entry, source=source, external_id=external_id, title=title, payload=payload)
