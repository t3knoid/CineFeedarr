"""Issue #23 SQLite collection provenance and revocation tests."""

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.collection_membership import (
    CollectionMembership,
    reconcile_memberships,
    reconcile_source_memberships,
)
from cinefeedarr.db import Base
from cinefeedarr.models import Movie, SourceRecord


@pytest.fixture
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as s:
        movie = Movie(title="Shared Film", tmdb_id=123456)
        s.add(movie)
        s.flush()
        s.add_all(
            [
                SourceRecord(
                    source="letterboxd",
                    external_id="lb-1",
                    raw_title="Shared Film",
                    raw_year=None,
                    payload_json={},
                    movie_id=movie.id,
                    status="matched",
                ),
                SourceRecord(
                    source="iffr",
                    external_id="iffr-1",
                    raw_title="Shared Film",
                    raw_year=None,
                    payload_json={},
                    movie_id=movie.id,
                    status="matched",
                ),
            ]
        )
        s.commit()
        yield s
    engine.dispose()


def memberships(session):
    return list(session.scalars(select(CollectionMembership)))


def test_shared_movie_belongs_to_two_collections(session):
    reconcile_memberships(session, source="letterboxd", collection="angelika")
    reconcile_memberships(session, source="iffr", collection="international-arthouse")
    rows = memberships(session)
    assert len(rows) == 2
    assert {r.collection for r in rows} == {"angelika", "international-arthouse"}
    assert len({r.movie_id for r in rows}) == 1


def test_repeat_reconciliation_is_idempotent(session):
    for _ in range(3):
        reconcile_memberships(session, source="iffr", collection="international-arthouse")
    assert len(memberships(session)) == 1


def test_iffr_revocation_preserves_angelika_and_movie(session):
    reconcile_memberships(session, source="letterboxd", collection="angelika")
    reconcile_memberships(session, source="iffr", collection="international-arthouse")
    record = session.scalar(select(SourceRecord).where(SourceRecord.source == "iffr"))
    record.movie_id = None
    record.status = "unmatched"
    reconcile_memberships(session, source="iffr", collection="international-arthouse")
    assert [(r.collection, r.source) for r in memberships(session)] == [("angelika", "letterboxd")]
    assert session.scalar(select(Movie)) is not None


def test_reapproval_restores_only_iffr_membership(session):
    reconcile_memberships(session, source="letterboxd", collection="angelika")
    record = session.scalar(select(SourceRecord).where(SourceRecord.source == "iffr"))
    record.movie_id = None
    record.status = "unmatched"
    reconcile_memberships(session, source="iffr", collection="international-arthouse")
    record.movie_id = session.scalar(select(Movie)).id
    record.status = "matched"
    reconcile_memberships(session, source="iffr", collection="international-arthouse")
    assert len(memberships(session)) == 2


def test_iffr_section_membership_is_reconciled(session):
    record = session.scalar(select(SourceRecord).where(SourceRecord.source == "iffr"))
    record.payload_json = {
        "festival_years": [2025],
        "festival_sections": ["tiger-competition", "harbour"],
    }
    reconcile_source_memberships(
        session,
        source="iffr",
        collection="international-arthouse",
    )
    rows = memberships(session)
    assert {row.collection for row in rows} == {
        "international-arthouse",
        "iffr-2025-tiger-competition",
        "iffr-2025-harbour",
    }
