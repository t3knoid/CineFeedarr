"""SQLite integration checks for approved TMDB creation in SyncPipeline."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.db import Base
from cinefeedarr.match_approvals import approve
from cinefeedarr.models import Movie, SourceRecord
from cinefeedarr.sources.base import MatchHint, SourceEntry
from cinefeedarr.sync import SyncPipeline
from cinefeedarr.tmdb import TMDBNotFound


class IFFR:
    name = "iffr"

    def iter_entries(self, mode, known_ids):
        yield SourceEntry("iffr", "film-1", "Film", None, {"url": "film-1"})

    def match_hint(self, entry):
        return MatchHint()


@pytest.fixture
def harness(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    for name in (
        "_remove_orphans",
        "_refresh",
        "_expire_stale",
        "_classify_and_date",
        "_apply_overrides",
        "_finish",
    ):
        monkeypatch.setattr(SyncPipeline, name, lambda self, *a, **kw: None)
    # Enrichment is tested elsewhere. Here assert the real matching/SQLite path.
    monkeypatch.setattr("cinefeedarr.sync.apply_tmdb", lambda s, m, details, cache: None)
    with factory() as session:
        approve(session, source="iffr", external_id="film-1", tmdb_id=123456, approved_by="reviewer")
        session.commit()
    yield factory
    engine.dispose()


def test_approved_new_movie_created_once(harness):
    client = Mock()
    client.movie.return_value = SimpleNamespace(tmdb_id=123456, title="Film")
    pipeline = SyncPipeline(harness, IFFR(), client, SimpleNamespace())
    assert pipeline.run("full").status == "ok"
    assert pipeline.run("full").status == "ok"
    with harness() as session:
        movies = list(session.scalars(select(Movie)))
        assert len(movies) == 1
        assert movies[0].tmdb_id == 123456
        assert session.scalar(select(SourceRecord)).movie_id == movies[0].id
    client.movie.assert_called_once_with(123456)


def test_tmdb_404_leaves_approved_record_unmatched(harness):
    client = Mock()
    client.movie.side_effect = TMDBNotFound("not found")
    pipeline = SyncPipeline(harness, IFFR(), client, SimpleNamespace())
    assert pipeline.run("full").status == "ok"
    with harness() as session:
        assert session.scalar(select(Movie)) is None
        record = session.scalar(select(SourceRecord))
        assert record.movie_id is None
        assert record.status == "unmatched"


def test_mismatched_tmdb_response_does_not_create_movie(harness):
    client = Mock()
    client.movie.return_value = SimpleNamespace(tmdb_id=999, title="Wrong Film")
    pipeline = SyncPipeline(harness, IFFR(), client, SimpleNamespace())
    assert pipeline.run("full").status == "ok"
    with harness() as session:
        assert session.scalar(select(Movie)) is None
        assert session.scalar(select(SourceRecord)).movie_id is None
