"""Issue #23: offline production backfill command tests."""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.backfill_memberships import backfill_angelika
from cinefeedarr.collection_membership import CollectionMembership
from cinefeedarr.db import Base
from cinefeedarr.models import Movie, SourceRecord


@pytest.fixture
def factory():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with sessions() as s:
        movie = Movie(tmdb_id=123456, title='Angelika Film')
        s.add(movie)
        s.flush()
        s.add(SourceRecord(source='letterboxd', external_id='lb-1', raw_title='Angelika Film',
                           raw_year=None, payload_json={}, movie_id=movie.id, status='matched'))
        s.commit()
    yield sessions
    engine.dispose()


def count(factory):
    with factory() as s:
        return len(list(s.scalars(select(CollectionMembership))))


def test_default_dry_run_reports_without_writing(factory):
    with factory() as s:
        report = backfill_angelika(s)
    assert (report.before, report.after, report.added, report.dry_run) == (0, 1, 1, True)
    assert count(factory) == 0


def test_apply_persists_and_second_run_is_noop(factory):
    with factory() as s:
        first = backfill_angelika(s, dry_run=False)
    assert first.added == 1
    assert count(factory) == 1
    with factory() as s:
        second = backfill_angelika(s, dry_run=False)
    assert (second.added, second.removed, second.updated) == (0, 0, 0)
    assert count(factory) == 1


def test_command_preserves_source_record_and_movie(factory):
    with factory() as s:
        original = s.scalar(select(SourceRecord))
        movie_id = original.movie_id
        backfill_angelika(s, dry_run=False)
    with factory() as s:
        assert s.scalar(select(SourceRecord)).movie_id == movie_id
        assert s.scalar(select(Movie)).id == movie_id
