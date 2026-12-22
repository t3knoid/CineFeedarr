"""Issue #23: offline backfill from existing Angelika Letterboxd source records.

Uses the current reconciliation API; no scraping or TMDB calls.
"""
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.collection_membership import CollectionMembership, reconcile_memberships
from cinefeedarr.db import Base
from cinefeedarr.models import Movie, SourceRecord


@pytest.fixture
def db():
    engine = create_engine('sqlite+pysqlite:///:memory:')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        movies = [Movie(title='Angelika One', tmdb_id=1001),
                  Movie(title='Angelika Two', tmdb_id=1002)]
        session.add_all(movies)
        session.flush()
        session.add_all([
            SourceRecord(source='letterboxd', external_id='lb-one', raw_title='Angelika One',
                         raw_year=None, payload_json={}, movie_id=movies[0].id, status='matched'),
            SourceRecord(source='letterboxd', external_id='lb-two', raw_title='Angelika Two',
                         raw_year=None, payload_json={}, movie_id=movies[1].id, status='matched'),
            SourceRecord(source='letterboxd', external_id='lb-pending', raw_title='Unknown',
                         raw_year=None, payload_json={}, movie_id=None, status='unmatched'),
            SourceRecord(source='iffr', external_id='iffr-one', raw_title='Angelika One',
                         raw_year=None, payload_json={}, movie_id=movies[0].id, status='matched'),
        ])
        session.commit()
        yield session
    engine.dispose()


def rows(db):
    return list(db.scalars(select(CollectionMembership)))


def test_backfill_uses_existing_matched_letterboxd_records(db):
    reconcile_memberships(db, source='letterboxd', collection='angelika')
    result = rows(db)
    assert {r.external_id for r in result} == {'lb-one', 'lb-two'}
    assert all(r.source == 'letterboxd' and r.collection == 'angelika' for r in result)


def test_backfill_is_repeatable_without_duplicates(db):
    for _ in range(3):
        reconcile_memberships(db, source='letterboxd', collection='angelika')
    assert len(rows(db)) == 2
    assert len(list(db.scalars(select(Movie)))) == 2


def test_backfill_does_not_modify_iffr_membership(db):
    reconcile_memberships(db, source='iffr', collection='iffr')
    original = [(r.id, r.movie_id) for r in rows(db)]
    reconcile_memberships(db, source='letterboxd', collection='angelika')
    assert [(r.id, r.movie_id) for r in rows(db) if r.source == 'iffr'] == original


def test_backfill_does_not_change_source_links(db):
    before = {r.external_id: (r.movie_id, r.status) for r in db.scalars(select(SourceRecord))}
    reconcile_memberships(db, source='letterboxd', collection='angelika')
    after = {r.external_id: (r.movie_id, r.status) for r in db.scalars(select(SourceRecord))}
    assert after == before
