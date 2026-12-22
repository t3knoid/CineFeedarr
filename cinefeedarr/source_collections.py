"""Source-to-collection configuration for CineFeedarr.

SOURCE_COLLECTIONS_JSON is a JSON object mapping source names to collection slugs.
Default mappings preserve Angelika and place IFFR in international-arthouse.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping

DEFAULT_SOURCE_COLLECTIONS = {"letterboxd": "angelika", "iffr": "international-arthouse"}
_SLUG = re.compile(r"^[a-z][a-z0-9_-]{0,99}$")


def source_collection_map(raw: str | None = None) -> dict[str, str]:
    if raw is None:
        raw = os.getenv("SOURCE_COLLECTIONS_JSON", "")
    result = DEFAULT_SOURCE_COLLECTIONS.copy()
    if not raw.strip():
        return result
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("SOURCE_COLLECTIONS_JSON must be a JSON object")
    for source, collection in parsed.items():
        if not isinstance(source, str) or not _SLUG.fullmatch(source):
            raise ValueError(f"Invalid source identifier: {source!r}")
        if not isinstance(collection, str) or not _SLUG.fullmatch(collection):
            raise ValueError(f"Invalid collection identifier for {source!r}")
        result[source] = collection
    return result


def collection_for_source(source: str, mapping: Mapping[str, str] | None = None) -> str:
    mapping = source_collection_map() if mapping is None else mapping
    try:
        return mapping[source]
    except KeyError as exc:
        raise ValueError(f"No collection mapping configured for source {source!r}") from exc


def iffr_collection_slug(year: int, section: str) -> str:
    if isinstance(year, bool) or not isinstance(year, int) or not 1972 <= year <= 2100:
        raise ValueError("IFFR festival year must be an integer")
    if not isinstance(section, str) or not _SLUG.fullmatch(section):
        raise ValueError("IFFR festival section must be a valid slug")
    return f"iffr-{year}-{section}"
