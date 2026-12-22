"""ORM models. The tables are described in docs/development.md, "Data model"."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


movie_genres = Table(
    "movie_genres",
    Base.metadata,
    Column("movie_id", ForeignKey("movies.id", ondelete="CASCADE"), primary_key=True),
    Column("genre_id", ForeignKey("genres.id", ondelete="CASCADE"), primary_key=True),
)


class Genre(Base):
    __tablename__ = "genres"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # TMDB genre id
    name: Mapped[str] = mapped_column(String(64), unique=True)


class Movie(Base):
    __tablename__ = "movies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tmdb_id: Mapped[int | None] = mapped_column(Integer, unique=True, index=True)
    imdb_id: Mapped[str | None] = mapped_column(String(16), index=True)
    title: Mapped[str] = mapped_column(String(300))
    # Title and year as the source list gives them: the only titles feeds and open JSON carry (TMDB-5).
    source_title: Mapped[str | None] = mapped_column(String(300))
    source_year: Mapped[int | None] = mapped_column(Integer)
    original_title: Mapped[str | None] = mapped_column(String(300))
    year: Mapped[int | None] = mapped_column(Integer, index=True)
    release_date: Mapped[date | None] = mapped_column(Date)
    us_release_date: Mapped[date | None] = mapped_column(Date)
    original_language: Mapped[str | None] = mapped_column(String(8), index=True)
    origin_countries: Mapped[list[str]] = mapped_column(JSON, default=list)
    production_companies: Mapped[list[str]] = mapped_column(JSON, default=list)
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    runtime: Mapped[int | None] = mapped_column(Integer)
    overview: Mapped[str | None] = mapped_column(Text)
    poster_path: Mapped[str | None] = mapped_column(String(200))
    tmdb_rating: Mapped[float | None] = mapped_column(Float, index=True)
    tmdb_votes: Mapped[int | None] = mapped_column(Integer, index=True)
    popularity: Mapped[float | None] = mapped_column(Float)
    letterboxd_slug: Mapped[str | None] = mapped_column(String(200), unique=True, index=True)
    letterboxd_id: Mapped[int | None] = mapped_column(Integer)
    letterboxd_rating: Mapped[float | None] = mapped_column(Float)
    match_confidence: Mapped[str | None] = mapped_column(
        String(16)
    )  # letterboxd | imdb | search | source | manual
    is_foreign: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_independent: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    is_excluded: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    enriched_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    genres: Mapped[list[Genre]] = relationship(secondary=movie_genres, lazy="selectin")
    engagements: Mapped[list[Engagement]] = relationship(
        back_populates="movie", lazy="selectin", cascade="all, delete-orphan"
    )

    @property
    def engagement_date(self) -> date | None:
        dates = [e.engagement_date for e in self.engagements if e.engagement_date]
        return min(dates) if dates else None

    @property
    def public_title(self) -> str:
        return self.source_title or self.title

    @property
    def public_year(self) -> int | None:
        return self.source_year if self.source_title else self.year

    @property
    def poster_url(self) -> str | None:
        return f"https://image.tmdb.org/t/p/w342{self.poster_path}" if self.poster_path else None


class Engagement(Base):
    __tablename__ = "engagements"
    __table_args__ = (UniqueConstraint("movie_id", "theater", name="uq_engagement_movie_theater"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    movie_id: Mapped[int] = mapped_column(ForeignKey("movies.id", ondelete="CASCADE"), index=True)
    theater: Mapped[str] = mapped_column(String(64), default="angelika-nyc")
    source: Mapped[str] = mapped_column(String(32))
    engagement_date: Mapped[date | None] = mapped_column(Date, index=True)
    engagement_date_source: Mapped[str | None] = mapped_column(String(32))  # us_release | release | manual
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    is_current: Mapped[bool] = mapped_column(Boolean, default=False)

    movie: Mapped[Movie] = relationship(back_populates="engagements")


class SourceRecord(Base):
    __tablename__ = "source_records"
    __table_args__ = (UniqueConstraint("source", "external_id", name="uq_source_external"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    external_id: Mapped[str] = mapped_column(String(200))
    raw_title: Mapped[str] = mapped_column(String(300))
    raw_year: Mapped[int | None] = mapped_column(Integer)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    movie_id: Mapped[int | None] = mapped_column(ForeignKey("movies.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(16), default="unmatched")  # matched | unmatched | ignored
    error: Mapped[str | None] = mapped_column(Text)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MatchCandidate(Base):
    __tablename__ = "match_candidates"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "external_id",
            "tmdb_id",
            name="uq_match_candidate_source_external_tmdb",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(32), index=True)
    external_id: Mapped[str] = mapped_column(String(200), index=True)
    tmdb_id: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)
    title: Mapped[str] = mapped_column(String(300))
    year: Mapped[int | None] = mapped_column(Integer)
    reasons: Mapped[list[str]] = mapped_column(JSON, default=list)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    source: Mapped[str] = mapped_column(String(32))
    mode: Mapped[str] = mapped_column(String(16))  # incremental | full | refresh
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | ok | failed
    added: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class Preset(Base):
    __tablename__ = "presets"

    slug: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    filter_json: Mapped[dict] = mapped_column(JSON, default=dict)
    position: Mapped[int] = mapped_column(Integer, default=0)


class AppState(Base):
    """Small key/value table: sync lock, catalog mean rating, etc."""

    __tablename__ = "app_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


# Register collection membership table with Base.metadata for create_all/Alembic.
from . import collection_membership  # noqa: E402,F401
