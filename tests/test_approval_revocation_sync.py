"""SQLite integration tests: revocation must not delete shared movies or Angelika."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.db import Base
from cinefeedarr.match_approvals import approve, revoke
from cinefeedarr.models import Movie, SourceRecord
from cinefeedarr.sources.base import MatchHint, SourceEntry
from cinefeedarr.sync import SyncPipeline


class IFFR:
    name = "iffr"

    def iter_entries(self, mode, known_ids):
        yield SourceEntry("iffr", "iffr-1", "Film", None, {"url": "iffr-1"})

    def match_hint(self, entry):
        return MatchHint()


@pytest.fixture
def setup(monkeypatch):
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
        monkeypatch.setattr(SyncPipeline, name, lambda self, *a, **k: None)
    with factory() as s:
        movie = Movie(title="Film", tmdb_id=123456, match_confidence="manual")
        s.add(movie)
        s.flush()
        s.add(
            SourceRecord(
                source="letterboxd",
                external_id="lb-1",
                raw_title="Film",
                raw_year=None,
                payload_json={},
                movie_id=movie.id,
                status="matched",
            )
        )
        approve(s, source="iffr", external_id="iffr-1", tmdb_id=123456, approved_by="reviewer")
        s.commit()
    yield SyncPipeline(factory, IFFR(), None, SimpleNamespace()), factory
    engine.dispose()


def test_revocation_unlinks_iffr_but_preserves_angelika(setup):
    pipeline, factory = setup
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        assert revoke(s, source="iffr", external_id="iffr-1")
        s.commit()
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        rows = {r.source: r for r in s.scalars(select(SourceRecord))}
        movie = s.scalar(select(Movie))
        assert rows["iffr"].movie_id is None
        assert rows["iffr"].status == "unmatched"
        assert rows["letterboxd"].movie_id == movie.id
        assert len(list(s.scalars(select(Movie)))) == 1
    assert pipeline.run("full").status == "ok"


def test_changed_approval_to_unknown_id_detaches_old_link(setup):
    pipeline, factory = setup
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        approve(s, source="iffr", external_id="iffr-1", tmdb_id=999999, approved_by="reviewer")
        s.commit()
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        rows = {r.source: r for r in s.scalars(select(SourceRecord))}
        assert rows["iffr"].movie_id is None
        assert rows["letterboxd"].movie_id is not None
        assert len(list(s.scalars(select(Movie)))) == 1
