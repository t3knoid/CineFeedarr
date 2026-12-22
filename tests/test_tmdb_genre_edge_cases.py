"""SQLite regression tests for TMDB genre enrichment edge cases (Issue #23)."""
from dataclasses import replace
from datetime import date

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.db import Base
from cinefeedarr.models import Genre, Movie
from cinefeedarr.sync import apply_tmdb
from cinefeedarr.tmdb import TMDBMovie


@pytest.fixture
def session():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as s:
        yield s
    engine.dispose()


def tmdb_movie(tmdb_id=123456, genres=()):
    return TMDBMovie(
        tmdb_id=tmdb_id, imdb_id=None, title='Genre Test',
        original_title=None, release_date=date(2024, 1, 1),
        us_release_date=None, original_language='en', origin_countries=['US'],
        production_companies=[], keywords=[], genres=list(genres), runtime=90,
        overview=None, poster_path=None, vote_average=None, vote_count=None,
        popularity=None,
    )


def enrich(session, movie, details, cache=None):
    apply_tmdb(session, movie, details, {} if cache is None else cache)
    session.flush()


def test_no_genres_does_not_create_genre_rows(session):
    movie = Movie(title='Genre Test', tmdb_id=123456)
    session.add(movie)
    enrich(session, movie, tmdb_movie())
    assert movie.genres == []
    assert list(session.scalars(select(Genre))) == []


def test_repeated_genre_enrichment_does_not_duplicate_links(session):
    movie = Movie(title='Genre Test', tmdb_id=123456)
    session.add(movie)
    data = tmdb_movie(genres=[(18, 'Drama'), (99, 'Documentary')])
    cache = {}
    enrich(session, movie, data, cache)
    enrich(session, movie, data, cache)
    assert {g.id for g in movie.genres} == {18, 99}
    assert len(movie.genres) == 2
    assert len(list(session.scalars(select(Genre)))) == 2


def test_shared_genre_is_reused_across_movies(session):
    a = Movie(title='First', tmdb_id=123456)
    b = Movie(title='Second', tmdb_id=123457)
    session.add_all([a, b])
    cache = {}
    enrich(session, a, tmdb_movie(123456, [(18, 'Drama')]), cache)
    enrich(session, b, tmdb_movie(123457, [(18, 'Drama')]), cache)
    assert a.genres[0].id == b.genres[0].id == 18
    assert len(list(session.scalars(select(Genre)))) == 1


def test_genre_refresh_replaces_stale_membership(session):
    movie = Movie(title='Genre Test', tmdb_id=123456)
    session.add(movie)
    cache = {}
    enrich(session, movie, tmdb_movie(genres=[(18, 'Drama'), (99, 'Documentary')]), cache)
    enrich(session, movie, tmdb_movie(genres=[(53, 'Thriller')]), cache)
    assert {g.id for g in movie.genres} == {53}
