"""Filter parameters and query building. One filter model drives the JSON API, feeds and downloads."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import Float, String, and_, case, cast, func, literal, not_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from .config import Settings
from .models import Engagement, Genre, Movie

SORT_FIELDS = ("weighted_rating", "tmdb_rating", "tmdb_votes", "date", "year", "title", "popularity")
LIST_FIELDS = ("genres", "exclude_genres", "language", "exclude_language", "country")


class FilterError(ValueError):
    pass


class FilterParams(BaseModel):
    model_config = {"extra": "forbid"}

    date_from: date | None = None
    date_to: date | None = None
    last_years: int | None = Field(default=None, ge=1, le=50)
    year_from: int | None = Field(default=None, ge=1880, le=2100)
    year_to: int | None = Field(default=None, ge=1880, le=2100)
    min_rating: float | None = Field(default=None, ge=0, le=10)
    max_rating: float | None = Field(default=None, ge=0, le=10)
    min_votes: int | None = Field(default=None, ge=0)
    genres: list[str] = Field(default_factory=list)
    genre_mode: Literal["any", "all"] = "any"
    exclude_genres: list[str] = Field(default_factory=list)
    language: list[str] = Field(default_factory=list)
    exclude_language: list[str] = Field(default_factory=list)
    country: list[str] = Field(default_factory=list)
    foreign: bool | None = None
    independent: bool | None = None
    foreign_or_independent: bool | None = None
    acclaimed: bool | None = None
    q: str | None = Field(default=None, max_length=200)
    sort: str = "-weighted_rating"
    limit: int | None = Field(default=None, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)

    @field_validator("sort")
    @classmethod
    def _check_sort(cls, v: str) -> str:
        if v.lstrip("-") not in SORT_FIELDS:
            raise ValueError(f"sort must be one of {', '.join(SORT_FIELDS)} (prefix '-' for descending)")
        return v

    @field_validator("language", "exclude_language")
    @classmethod
    def _lower(cls, v: list[str]) -> list[str]:
        return [x.lower() for x in v]

    @field_validator("country")
    @classmethod
    def _upper(cls, v: list[str]) -> list[str]:
        return [x.upper() for x in v]

    def explicit(self) -> dict[str, Any]:
        """Only the parameters that were set (for echoing back in responses)."""
        return self.model_dump(exclude_defaults=True, mode="json")


def _csv(value: Any) -> list[str]:
    if isinstance(value, list):
        items: list[str] = []
        for v in value:
            items += _csv(v)
        return items
    return [part.strip() for part in str(value).split(",") if part.strip()]


def parse_filters(
    query: Mapping[str, Any],
    *,
    base: dict[str, Any] | None = None,
) -> FilterParams:
    """Build FilterParams from query parameters layered over `base` (e.g. a preset).

    Unknown parameters raise FilterError (-> HTTP 422) so typos don't silently return everything.
    """
    data: dict[str, Any] = dict(base or {})
    for key in query:
        value = query[key]
        if key in LIST_FIELDS:
            data[key] = _csv(value)
        else:
            data[key] = value
    unknown = set(data) - set(FilterParams.model_fields)
    if unknown:
        raise FilterError(
            f"unknown parameter(s): {', '.join(sorted(unknown))}. "
            f"Valid: {', '.join(sorted(FilterParams.model_fields))}"
        )
    try:
        return FilterParams.model_validate(data)
    except ValidationError as exc:
        msgs = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors())
        raise FilterError(msgs) from exc


# ---------------------------------------------------------------- query building


def engagement_date_expr():
    return (
        select(func.min(Engagement.engagement_date))
        .where(Engagement.movie_id == Movie.id)
        .correlate(Movie)
        .scalar_subquery()
    )


def weighted_rating_expr(mean: float, prior: int):
    v = cast(func.coalesce(Movie.tmdb_votes, 0), Float)
    r = func.coalesce(Movie.tmdb_rating, 0.0)
    m = literal(float(prior))
    return (v / (v + m)) * r + (m / (v + m)) * literal(float(mean))


def _genre_cond(names: list[str]):
    ids = [int(n) for n in names if n.isdigit()]
    lowered = [n.casefold() for n in names if not n.isdigit()]
    conds = []
    if ids:
        conds.append(Genre.id.in_(ids))
    if lowered:
        conds.append(func.lower(Genre.name).in_(lowered))
    return or_(*conds)


def _country_cond(code: str):
    # origin_countries is a JSON array stored as text, e.g. ["FR", "BE"]
    return cast(Movie.origin_countries, String).like(f'%"{code}"%')


@dataclass
class QueryContext:
    settings: Settings
    catalog_mean: float
    today: date


def build_query(f: FilterParams, ctx: QueryContext, *, default_acclaimed: bool) -> Select:
    s = ctx.settings
    eng_date = engagement_date_expr()
    stmt = select(Movie).where(
        Movie.is_excluded.is_(False), Movie.tmdb_id.is_not(None), Movie.enriched_at.is_not(None)
    )

    date_from = f.date_from
    if f.last_years:
        try:
            date_from = ctx.today.replace(year=ctx.today.year - f.last_years)
        except ValueError:  # Feb 29
            date_from = ctx.today.replace(year=ctx.today.year - f.last_years, day=28)
    if date_from:
        stmt = stmt.where(eng_date >= date_from)
    if f.date_to:
        stmt = stmt.where(eng_date <= f.date_to)
    if f.year_from:
        stmt = stmt.where(Movie.year >= f.year_from)
    if f.year_to:
        stmt = stmt.where(Movie.year <= f.year_to)

    acclaimed = default_acclaimed if f.acclaimed is None else f.acclaimed
    min_rating = f.min_rating if f.min_rating is not None else (s.acclaim_min_rating if acclaimed else None)
    min_votes = f.min_votes if f.min_votes is not None else (s.acclaim_min_votes if acclaimed else None)
    if min_rating is not None:
        stmt = stmt.where(Movie.tmdb_rating >= min_rating)
    if f.max_rating is not None:
        stmt = stmt.where(Movie.tmdb_rating <= f.max_rating)
    if min_votes is not None:
        stmt = stmt.where(Movie.tmdb_votes >= min_votes)

    if f.genres:
        if f.genre_mode == "all":
            stmt = stmt.where(and_(*[Movie.genres.any(_genre_cond([g])) for g in f.genres]))
        else:
            stmt = stmt.where(Movie.genres.any(_genre_cond(f.genres)))
    if f.exclude_genres:
        stmt = stmt.where(not_(Movie.genres.any(_genre_cond(f.exclude_genres))))
    if f.language:
        stmt = stmt.where(Movie.original_language.in_(f.language))
    if f.exclude_language:
        stmt = stmt.where(
            or_(Movie.original_language.is_(None), Movie.original_language.not_in(f.exclude_language))
        )
    if f.country:
        stmt = stmt.where(or_(*[_country_cond(c) for c in f.country]))
    if f.foreign is not None:
        stmt = stmt.where(Movie.is_foreign.is_(f.foreign))
    if f.independent is not None:
        stmt = stmt.where(Movie.is_independent.is_(f.independent))
    if f.foreign_or_independent is not None:
        either = or_(Movie.is_foreign.is_(True), Movie.is_independent.is_(True))
        stmt = stmt.where(either if f.foreign_or_independent else not_(either))
    if f.q:
        like = f"%{f.q.strip()}%"
        stmt = stmt.where(or_(Movie.title.ilike(like), Movie.original_title.ilike(like)))
    return stmt


def order_query(stmt: Select, f: FilterParams, ctx: QueryContext) -> Select:
    desc = f.sort.startswith("-")
    key = f.sort.lstrip("-")
    exprs = {
        "weighted_rating": weighted_rating_expr(ctx.catalog_mean, ctx.settings.weighted_rating_prior_votes),
        "tmdb_rating": Movie.tmdb_rating,
        "tmdb_votes": Movie.tmdb_votes,
        "date": engagement_date_expr(),
        "year": Movie.year,
        "title": func.lower(Movie.title),
        "popularity": Movie.popularity,
    }
    expr = exprs[key]
    nulls_last = case((expr.is_(None), 1), else_=0)
    primary = expr.desc() if desc else expr.asc()
    return stmt.order_by(nulls_last, primary, func.lower(Movie.title), Movie.id)


def run_query(
    session: Session,
    f: FilterParams,
    ctx: QueryContext,
    *,
    default_acclaimed: bool,
    max_limit: int,
    default_limit: int,
) -> tuple[list[Movie], int, int]:
    """Returns (movies, total, effective_limit)."""
    stmt = build_query(f, ctx, default_acclaimed=default_acclaimed)
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    limit = min(f.limit or default_limit, max_limit)
    stmt = order_query(stmt, f, ctx).limit(limit).offset(f.offset)
    return list(session.scalars(stmt)), int(total), limit
