"""Issue #23: SQLite regression cases for explicit, manually approved links.

Approval is simulated by this test's helper; it is NOT a production approval API.
No live TMDB requests or automatic heuristic approval occur.
"""
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from cinefeedarr.db import Base
from cinefeedarr.models import Movie, SourceRecord


@pytest.fixture
def db():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def stage(db, source, external_id, title='Example Film'):
    rec = SourceRecord(source=source, external_id=external_id, raw_title=title,
                       raw_year=None, payload_json={'url': external_id})
    db.add(rec)
    db.commit()
    return rec


def approve_for_test(db, rec, tmdb_id):
    """Model an explicit approval, never a guessed candidate."""
    movie = db.scalar(select(Movie).where(Movie.tmdb_id == tmdb_id))
    if movie is None:
        movie = Movie(title=rec.raw_title, tmdb_id=tmdb_id, match_confidence='manual')
        db.add(movie)
        db.flush()
    rec.movie_id = movie.id
    db.commit()
    return movie


def total(db, model):
    return db.scalar(select(func.count()).select_from(model))


def test_unapproved_iffr_candidate_stays_unlinked(db):
    rec = stage(db, 'iffr', 'iffr-1')
    assert rec.movie_id is None
    assert total(db, Movie) == 0


def test_explicit_approval_creates_one_linked_movie(db):
    rec = stage(db, 'iffr', 'iffr-1')
    movie = approve_for_test(db, rec, 123456)
    assert rec.movie_id == movie.id
    assert movie.match_confidence == 'manual'
    assert total(db, Movie) == 1
    assert total(db, SourceRecord) == 1


def test_approved_iffr_reuses_existing_angelika_movie(db):
    angelika = stage(db, 'letterboxd', 'lb-1')
    existing = approve_for_test(db, angelika, 123456)
    iffr = stage(db, 'iffr', 'iffr-1')
    linked = approve_for_test(db, iffr, 123456)
    assert linked.id == existing.id
    assert angelika.movie_id == iffr.movie_id
    assert total(db, Movie) == 1
    assert total(db, SourceRecord) == 2


def test_repeated_approval_does_not_duplicate_movie(db):
    rec = stage(db, 'iffr', 'iffr-1')
    first = approve_for_test(db, rec, 123456)
    second = approve_for_test(db, rec, 123456)
    assert first.id == second.id
    assert total(db, Movie) == 1
    assert total(db, SourceRecord) == 1
