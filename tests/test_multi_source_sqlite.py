"""Issue #23: SQLite-backed catalog provenance and deduplication regressions.

These tests use real CineFeedarr ORM models and SQLite, not mocked storage.
They intentionally do not call live adapters or TMDB.
"""
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from cinefeedarr.db import Base
from cinefeedarr.models import Movie, SourceRecord


@pytest.fixture
def session():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def record(source, external_id, title='Shared Film', movie_id=None):
    return SourceRecord(source=source, external_id=external_id,
                        raw_title=title, raw_year=None,
                        payload_json={'url': external_id}, movie_id=movie_id)


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_distinct_sources_can_coexist_without_movies(session):
    session.add_all([record('letterboxd', 'lb-1'), record('iffr', 'iffr-1')])
    session.commit()
    assert count(session, SourceRecord) == 2
    assert count(session, Movie) == 0
    assert {r.source for r in session.scalars(select(SourceRecord))} == {'letterboxd', 'iffr'}


def test_source_identity_unique_per_source_not_globally(session):
    session.add_all([record('letterboxd', 'shared-id'), record('iffr', 'shared-id')])
    session.commit()
    assert count(session, SourceRecord) == 2
    session.add(record('iffr', 'shared-id'))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert count(session, SourceRecord) == 2


def test_two_sources_link_to_one_verified_movie(session):
    movie = Movie(title='Shared Film', tmdb_id=123456)
    session.add(movie)
    session.flush()
    session.add_all([record('letterboxd', 'lb-1', movie_id=movie.id),
                     record('iffr', 'iffr-1', movie_id=movie.id)])
    session.commit()
    assert count(session, Movie) == 1
    assert count(session, SourceRecord) == 2
    assert {r.movie_id for r in session.scalars(select(SourceRecord))} == {movie.id}
    session.add(Movie(title='Duplicate', tmdb_id=123456))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert count(session, Movie) == 1


def test_rollback_of_failed_iffr_write_preserves_committed_letterboxd(session):
    session.add(record('letterboxd', 'angelika-1'))
    session.commit()
    session.add_all([record('iffr', 'same'), record('iffr', 'same')])
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    assert [(r.source, r.external_id) for r in session.scalars(select(SourceRecord))] == [
        ('letterboxd', 'angelika-1')]
