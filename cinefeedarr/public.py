"""Open data shapes shared by the static JSON files and the Function (PUBLIC-1, PUBLIC-2).

Film entries carry facts and ids only (TMDB-5): the source list's title and year, the engagement date,
CineFeedarr's own foreign and independent labels, preset membership, and TMDB and IMDb ids.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from . import catalog
from .config import Settings
from .models import Movie
from .presets import COLLECTION_FEEDS, COLLECTIONS, list_presets, preset_collection

TMDB_NOTICE = (
    "This website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB."
)


def attribution() -> dict[str, Any]:
    return {
        "tmdb": TMDB_NOTICE,
        "sources": [
            {"collection": cid, "source": c["source"], "url": c["source_url"]}
            for cid, c in {**COLLECTIONS, **COLLECTION_FEEDS}.items()
        ],
        "data_policy": "Facts and ids only. Ratings, genres and other TMDB data appear only on cinefeedarr.app pages.",
    }


def public_movie(m: Movie, base_url: str, presets: list[str]) -> dict[str, Any]:
    return {
        "title": m.public_title,
        "year": m.public_year,
        "engagement_date": m.engagement_date.isoformat() if m.engagement_date else None,
        "is_foreign": m.is_foreign,
        "is_independent": m.is_independent,
        "presets": presets,
        "tmdb_id": m.tmdb_id,
        "imdb_id": m.imdb_id,
        "letterboxd_slug": m.letterboxd_slug,
        "page_url": f"{base_url.rstrip('/')}/movies/{m.tmdb_id}/",
    }


_membership_cache: dict[tuple[str | None, str], dict[int, list[str]]] = {}


def preset_membership(session: Session, settings: Settings) -> dict[int, list[str]]:
    """tmdb_id -> preset slugs, cached per catalog version (the Function's database never changes)."""
    key = (catalog.catalog_version(session), settings.public_base_url)
    cached = _membership_cache.get(key)
    if cached is not None:
        return cached
    members: dict[int, list[str]] = {}
    for p in list_presets(session):
        page = catalog.search(
            session,
            settings,
            {},
            preset=p,
            default_acclaimed=True,
            max_limit=100_000,
            default_limit=100_000,
        )
        for m in page.movies:
            if m.tmdb_id is not None:
                members.setdefault(m.tmdb_id, []).append(p.slug)
    _membership_cache.clear()
    _membership_cache[key] = members
    return members


def preset_info(p, base_url: str, total: int) -> dict[str, Any]:
    base = base_url.rstrip("/")
    return {
        "slug": p.slug,
        "collection": preset_collection(p.slug),
        "name": p.name,
        "description": p.description,
        "filters": p.filter_json,
        "count": total,
        "page_url": f"{base}/presets/{p.slug}/",
        "feeds": {"rss": f"{base}/feeds/{p.slug}.rss", "json": f"{base}/feeds/{p.slug}.json"},
        "data_url": f"{base}/data/v1/presets/{p.slug}.json",
    }
