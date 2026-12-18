"""Shared read-side logic used by the build, the Function, feeds and pages."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import Settings
from .filters import FilterParams, QueryContext, parse_filters, run_query
from .models import Genre, Movie, Preset, SyncRun, movie_genres
from .state import CATALOG_VERSION_KEY, MEAN_RATING_KEY, get_state

DEFAULT_MEAN = 6.5


class NotFound(LookupError):
    pass


def query_context(session: Session, settings: Settings) -> QueryContext:
    mean = get_state(session, MEAN_RATING_KEY)
    return QueryContext(
        settings=settings, catalog_mean=float(mean) if mean else DEFAULT_MEAN, today=date.today()
    )


def catalog_version(session: Session) -> str | None:
    return get_state(session, CATALOG_VERSION_KEY)


def get_preset(session: Session, slug: str) -> Preset:
    preset = session.get(Preset, slug)
    if preset is None:
        raise NotFound(f"preset {slug!r} not found")
    return preset


@dataclass
class ResultPage:
    movies: list[Movie]
    total: int
    limit: int
    offset: int
    filters: FilterParams


def search(
    session: Session,
    settings: Settings,
    query: Mapping[str, Any],
    *,
    preset: Preset | None = None,
    default_acclaimed: bool,
    max_limit: int,
    default_limit: int,
) -> ResultPage:
    base = dict(preset.filter_json) if preset else {}
    f = parse_filters(query, base=base)
    preset_cap = (preset.filter_json or {}).get("limit") if preset else None
    if preset_cap:
        # A preset like "top 100" is a fixed-size list: paging happens inside it.
        max_limit = min(max_limit, preset_cap)
        remaining = max(preset_cap - f.offset, 0)
        max_limit = min(max_limit, remaining) or 1
        default_limit = min(default_limit, preset_cap)
    movies, total, limit = run_query(
        session,
        f,
        query_context(session, settings),
        default_acclaimed=default_acclaimed,
        max_limit=max_limit,
        default_limit=default_limit,
    )
    if preset_cap:
        total = min(total, preset_cap)
        movies = movies[: max(preset_cap - f.offset, 0)]
    return ResultPage(movies=movies, total=total, limit=limit, offset=f.offset, filters=f)


def visible_movies():
    return select(Movie.id).where(
        Movie.is_excluded.is_(False), Movie.tmdb_id.is_not(None), Movie.enriched_at.is_not(None)
    )


def genre_counts(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(
        select(Genre.id, Genre.name, func.count(movie_genres.c.movie_id))
        .join(movie_genres, movie_genres.c.genre_id == Genre.id)
        .where(movie_genres.c.movie_id.in_(visible_movies()))
        .group_by(Genre.id, Genre.name)
        .order_by(Genre.name)
    )
    return [{"id": gid, "name": name, "count": n} for gid, name, n in rows]


def status(session: Session) -> dict[str, Any]:
    runs = session.scalars(select(SyncRun).order_by(SyncRun.id.desc()).limit(10))
    total = session.scalar(select(func.count()).select_from(visible_movies().subquery())) or 0
    tracked = session.scalar(select(func.count(Movie.id))) or 0
    from . import __version__

    return {
        "version": __version__,
        "catalog_version": catalog_version(session),
        "movies_listed": total,
        "movies_tracked": tracked,
        "sync_runs": [
            {
                "id": r.id,
                "mode": r.mode,
                "source": r.source,
                "status": r.status,
                "started_at": r.started_at.isoformat() + "Z",
                "finished_at": r.finished_at.isoformat() + "Z" if r.finished_at else None,
                "added": r.added,
                "updated": r.updated,
                "failed": r.failed,
                "error": r.error,
            }
            for r in runs
        ],
    }
