"""Collections and their predefined filters (presets). Stored in the `presets` table; these defaults are
inserted when missing, so edits made in the database survive later builds."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Preset

DEFAULT_PRESETS: list[dict] = [
    {
        "slug": "angelika-top-100",
        "collection": "angelika-nyc",
        "name": "The 100 best critically acclaimed films ever shown at Angelika NYC",
        "description": "TMDB rating 7.0+ with 1,000+ votes, ranked by weighted rating.",
        "filter_json": {"min_rating": 7.0, "min_votes": 1000, "sort": "-weighted_rating", "limit": 100},
    },
    {
        "slug": "angelika-90s-2000s",
        "collection": "angelika-nyc",
        "name": "Critically acclaimed films shown at Angelika in the 1990s and 2000s",
        "description": "Released 1990–2009, TMDB rating 7.0+ with 500+ votes, ranked by weighted rating.",
        "filter_json": {
            "year_from": 1990,
            "year_to": 2009,
            "min_rating": 7.0,
            "min_votes": 500,
            "sort": "-weighted_rating",
        },
    },
    {
        "slug": "angelika-last-5-years",
        "collection": "angelika-nyc",
        "name": "Critically acclaimed films shown at Angelika in the last 5 years",
        "description": "Angelika engagements in the last 5 years, TMDB rating 7.0+ with 500+ votes, newest first.",
        "filter_json": {"last_years": 5, "min_rating": 7.0, "min_votes": 500, "sort": "-date"},
    },
    {
        "slug": "angelika-foreign-indie",
        "collection": "angelika-nyc",
        "name": "The best foreign and independent films shown at Angelika",
        "description": "Foreign-language, non-US/UK or independent films, TMDB rating 7.0+ with 300+ votes, "
        "top 100 by weighted rating.",
        "filter_json": {
            "foreign_or_independent": True,
            "min_rating": 7.0,
            "min_votes": 300,
            "sort": "-weighted_rating",
            "limit": 100,
        },
    },
]


COLLECTIONS: dict[str, dict[str, str]] = {
    "angelika-nyc": {
        "name": "Angelika Film Center, NYC",
        "source": "Letterboxd list 'Angelika Film Center NY openings' by rundmc",
        "source_url": "https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/",
    },
}

# Home-page groups for collection feeds and presets. A collection joins a group through its `group`
# field; a preset joins through `preset_collection` (its COLLECTIONS id). Groups are rendered in
# `position` order, so a new source adds a group here instead of a branch in the templates.
COLLECTION_GROUPS: dict[str, dict[str, Any]] = {
    "iffr": {"name": "International & Arthouse", "position": 10},
    "angelika": {"name": "Angelika Film Center, NYC", "position": 20, "preset_collection": "angelika-nyc"},
}
# Fallback group for collections or presets that name no known group.
OTHER_GROUP = "other"
OTHER_GROUP_NAME = "More collections"

# Collection feed registry. Required: name, description, source, source_url, group, position
# (order within the group). Optional: `page` (default True) — False publishes only the feed files,
# without a home card or a collection page; the Angelika collection is shown through its presets.
COLLECTION_FEEDS: dict[str, dict[str, Any]] = {
    "angelika": {
        "name": "Angelika Film Center, NYC",
        "description": "Films that played at the Angelika Film Center in NYC.",
        "source": "Letterboxd list 'Angelika Film Center NY openings' by rundmc",
        "source_url": "https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/",
        "group": "angelika",
        "position": 0,
        "page": False,
    },
    "international-arthouse": {
        "name": "International & Arthouse",
        "description": "IFFR programme collections of independent, international and arthouse cinema.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/archive",
        "group": "iffr",
        "position": 10,
    },
    "iffr-2025-tiger-competition": {
        "name": "IFFR 2025 Tiger Competition",
        "description": "Innovative films from emerging international filmmakers.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/tiger-competition",
        "group": "iffr",
        "position": 20,
    },
    "iffr-2025-big-screen-competition": {
        "name": "IFFR 2025 Big Screen Competition",
        "description": "International cinema bridging mainstream and arthouse filmmaking.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/big-screen-competition",
        "group": "iffr",
        "position": 30,
    },
    "iffr-2025-bright-future": {
        "name": "IFFR 2025 Bright Future",
        "description": "Emerging filmmakers and new cinematic voices.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/bright-future",
        "group": "iffr",
        "position": 40,
    },
    "iffr-2025-harbour": {
        "name": "IFFR 2025 Harbour",
        "description": "Contemporary independent and international cinema.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/harbour",
        "group": "iffr",
        "position": 50,
    },
    "iffr-2025-cinema-regained": {
        "name": "IFFR 2025 Cinema Regained",
        "description": "Restored classics, film heritage, and cinema history.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/cinema-regained",
        "group": "iffr",
        "position": 60,
    },
    "iffr-2025-limelight": {
        "name": "IFFR 2025 Limelight",
        "description": "Festival highlights and internationally recognized films.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/limelight",
        "group": "iffr",
        "position": 70,
    },
    "iffr-2025-tiger-short-competition": {
        "name": "IFFR 2025 Tiger Short Competition",
        "description": "Experimental short and mid-length films.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/tiger-short-competition",
        "group": "iffr",
        "position": 80,
    },
    "iffr-2025-short-mid-length": {
        "name": "IFFR 2025 Short & Mid-length",
        "description": "Short-form cinema and experimental works.",
        "source": "International Film Festival Rotterdam",
        "source_url": "https://iffr.com/en/iffr/2025/short-mid-length",
        "group": "iffr",
        "position": 90,
    },
}


def preset_collection(slug: str) -> str | None:
    """Collection id from a preset slug's prefix (COL-4)."""
    for data in DEFAULT_PRESETS:
        if data["slug"] == slug:
            return data["collection"]
    prefix = slug.split("-", 1)[0]
    return next((c for c in COLLECTIONS if c.split("-", 1)[0] == prefix), None)


def seed_presets(session: Session) -> None:
    existing = set(session.scalars(select(Preset.slug)))
    for position, data in enumerate(DEFAULT_PRESETS):
        if data["slug"] not in existing:
            fields = {k: v for k, v in data.items() if k != "collection"}
            session.add(Preset(position=position, **fields))
    session.commit()


def list_presets(session: Session) -> list[Preset]:
    return list(session.scalars(select(Preset).order_by(Preset.position, Preset.slug)))
