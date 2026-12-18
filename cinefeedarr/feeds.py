"""Radarr feed rendering. Feeds carry facts and ids only, never TMDB data (TMDB-5).

- RSS 2.0 for Radarr's "RSS List" import: Radarr parses "Title (Year)" from each item's <title>. Each
  item links to the film's CineFeedarr page and carries the TMDB and IMDb ids as hints.
- JSON for Radarr's "StevenLu Custom" import: [{"title", "imdb_id"}], matched by imdb_id. Radarr
  fetches posters and details from TMDB itself.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, time
from email.utils import format_datetime
from xml.sax.saxutils import escape

from .models import Movie


def _rfc822(d: date | datetime | None) -> str:
    if d is None:
        d = datetime.now(UTC)
    if not isinstance(d, datetime):
        d = datetime.combine(d, time(12, 0), tzinfo=UTC)
    elif d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return format_datetime(d, usegmt=True)


def radarr_title(movie: Movie) -> str:
    year = movie.public_year
    return f"{movie.public_title} ({year})" if year else movie.public_title


def film_url(base_url: str, movie: Movie) -> str:
    return f"{base_url.rstrip('/')}/movies/{movie.tmdb_id}/"


def render_rss(
    movies: list[Movie],
    *,
    title: str,
    link: str,
    description: str,
    base_url: str,
    built: datetime | None = None,
) -> str:
    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:tmdb="https://www.themoviedb.org">',
        "<channel>",
        f"<title>{escape(title)}</title>",
        f"<link>{escape(link)}</link>",
        f"<description>{escape(description)}</description>",
        "<language>en-us</language>",
        f"<lastBuildDate>{_rfc822(built)}</lastBuildDate>",
        "<generator>CineFeedarr</generator>",
    ]
    for m in movies:
        out += [
            "<item>",
            f"<title>{escape(radarr_title(m))}</title>",
            f"<link>{escape(film_url(base_url, m))}</link>",
            f'<guid isPermaLink="false">tmdb-{m.tmdb_id}</guid>',
            f"<tmdb:id>{m.tmdb_id}</tmdb:id>",
        ]
        if m.imdb_id:
            out.append(f"<tmdb:imdb_id>{escape(m.imdb_id)}</tmdb:imdb_id>")
        if m.engagement_date:
            out.append(f"<description>Engagement date: {m.engagement_date.isoformat()}</description>")
        out += [f"<pubDate>{_rfc822(m.engagement_date)}</pubDate>", "</item>"]
    out += ["</channel>", "</rss>", ""]
    return "\n".join(out)


def render_stevenlu_json(movies: list[Movie]) -> str:
    """Films without an IMDb id are left out (StevenLu matches by IMDb id); they stay in the RSS feed."""
    items = [{"title": m.public_title, "imdb_id": m.imdb_id} for m in movies if m.imdb_id]
    return json.dumps(items, ensure_ascii=False, indent=2)
