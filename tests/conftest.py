from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pytest

from cinefeedarr import config, db
from cinefeedarr.models import Engagement, Genre, Movie, utcnow


@pytest.fixture
def settings_env(tmp_path, monkeypatch) -> Iterator[config.Settings]:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://cinefeedarr.test")
    monkeypatch.setenv("TMDB_API_KEY", "")
    monkeypatch.setenv("BUILD_TOKEN", "build-secret")
    monkeypatch.setenv("SITE_URL", "https://live.cinefeedarr.test")
    monkeypatch.setenv("DIST_DIR", str(tmp_path / "dist"))
    monkeypatch.setenv("SEED_OVERRIDES_PATH", str(tmp_path / "overrides.yaml"))
    config.get_settings.cache_clear()
    db.reset_engine()
    yield config.get_settings()
    db.reset_engine()
    config.get_settings.cache_clear()


@pytest.fixture
def session(settings_env):
    db.init_db()
    from cinefeedarr.presets import seed_presets

    with db.session_scope() as s:
        seed_presets(s)
    with db.session_scope() as s:
        yield s


def make_movie(
    s,
    tmdb_id: int,
    title: str,
    year: int,
    rating: float,
    votes: int,
    *,
    genres: list[str] = ("Drama",),
    language: str = "en",
    countries: list[str] = ("US",),
    imdb: str | None = "auto",
    foreign: bool | None = None,
    independent: bool = True,
    engagement: date | None = None,
    excluded: bool = False,
) -> Movie:
    gids = {"Drama": 18, "Comedy": 35, "Documentary": 99, "Romance": 10749, "Thriller": 53, "Horror": 27}
    genre_rows = []
    for name in genres:
        g = s.get(Genre, gids[name]) or Genre(id=gids[name], name=name)
        s.add(g)
        genre_rows.append(g)
    m = Movie(
        tmdb_id=tmdb_id,
        imdb_id=f"tt{tmdb_id:07d}" if imdb == "auto" else imdb,
        title=title,
        year=year,
        release_date=date(year, 6, 1),
        us_release_date=date(year, 6, 1),
        original_language=language,
        origin_countries=list(countries),
        tmdb_rating=rating,
        tmdb_votes=votes,
        poster_path=f"/poster{tmdb_id}.jpg",
        overview="TMDB-OVERVIEW-TEXT",
        is_foreign=(language != "en") if foreign is None else foreign,
        is_independent=independent,
        is_excluded=excluded,
        enriched_at=utcnow(),
        letterboxd_slug=f"film-{tmdb_id}",
        source_title=f"{title} [LB]",
        source_year=year,
        genres=genre_rows,
    )
    m.engagements.append(
        Engagement(
            theater="angelika-nyc",
            source="letterboxd",
            engagement_date=engagement or date(year, 6, 1),
            engagement_date_source="us_release",
        )
    )
    s.add(m)
    s.flush()
    return m


@pytest.fixture
def catalog(session):
    """A small catalog covering every preset."""
    today = date.today()
    make_movie(session, 1, "Before Sunrise", 1995, 7.9, 5000, genres=["Romance", "Drama"])
    make_movie(session, 2, "Pulp Fiction", 1994, 8.5, 28000, genres=["Thriller"], independent=False)
    make_movie(session, 3, "Amélie", 2001, 7.9, 11000, genres=["Comedy", "Romance"], language="fr", countries=["FR"])
    make_movie(session, 4, "Obscure Gem", 1998, 9.2, 40)  # too few votes
    make_movie(session, 5, "Weak Film", 1999, 5.1, 3000)
    make_movie(session, 6, "Recent Hit", today.year - 1, 7.6, 900, engagement=today - timedelta(days=200))
    make_movie(session, 7, "Recent Low Votes", today.year, 8.0, 120, engagement=today - timedelta(days=30))
    make_movie(session, 8, "Old Classic Reissue", 1960, 8.1, 2000, engagement=date(2015, 3, 1))
    make_movie(session, 9, "Excluded Film", 2000, 8.8, 9000, excluded=True)
    make_movie(session, 10, "No IMDb", 2003, 7.4, 800, imdb=None, genres=["Documentary"])
    make_movie(session, 11, "Parasite", 2019, 8.5, 18000, genres=["Thriller", "Comedy"], language="ko", countries=["KR"],
               engagement=today - timedelta(days=365 * 2))
    session.commit()
    return session
