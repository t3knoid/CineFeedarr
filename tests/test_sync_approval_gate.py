"""SQLite integration tests for persisted approvals in SyncPipeline."""

from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.db import Base
from cinefeedarr.match_approvals import approve
from cinefeedarr.models import MatchCandidate, Movie, SourceRecord
from cinefeedarr.sources.base import MatchHint, SourceEntry
from cinefeedarr.sync import SyncPipeline
from cinefeedarr.tmdb import TMDBMovie


class Source:
    name = "iffr"
    hint = MatchHint()
    payload = {"url": "iffr-1"}

    def iter_entries(self, mode, known_ids):
        yield SourceEntry("iffr", "iffr-1", "Film", None, self.payload)

    def match_hint(self, entry):
        return self.hint


@pytest.fixture
def harness(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    for method in (
        "_remove_orphans",
        "_refresh",
        "_expire_stale",
        "_classify_and_date",
        "_apply_overrides",
        "_finish",
    ):
        monkeypatch.setattr(SyncPipeline, method, lambda self, *args, **kwargs: None)
    yield SyncPipeline(factory, Source(), None, SimpleNamespace()), factory
    engine.dispose()


def test_no_approval_remains_unmatched(harness):
    pipeline, factory = harness
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        rec = s.scalar(select(SourceRecord))
        assert rec.movie_id is None and rec.status == "unmatched"
        assert s.scalar(select(Movie)) is None


def test_persisted_approval_links_existing_movie(harness):
    pipeline, factory = harness
    with factory() as s:
        s.add(Movie(title="Film", tmdb_id=123456, match_confidence="manual"))
        approve(s, source="iffr", external_id="iffr-1", tmdb_id=123456, approved_by="reviewer")
        s.commit()
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        assert s.scalar(select(SourceRecord)).movie_id == s.scalar(select(Movie)).id


def test_approved_id_not_in_catalog_remains_pending(harness):
    pipeline, factory = harness
    with factory() as s:
        approve(s, source="iffr", external_id="iffr-1", tmdb_id=999999, approved_by="reviewer")
        s.commit()
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        assert s.scalar(select(SourceRecord)).movie_id is None
        assert s.scalar(select(Movie)) is None


def test_heuristic_candidates_are_persisted_without_creating_movie(harness):
    pipeline, factory = harness
    pipeline.source.hint = MatchHint()
    pipeline.source.payload = {}
    pipeline.tmdb = SimpleNamespace(
        search_candidates=lambda title, year, limit=5: [123456],
        movie=lambda tmdb_id: TMDBMovie(
            tmdb_id=tmdb_id,
            imdb_id=None,
            title="Film",
            original_title="Film",
            release_date=date(2024, 1, 1),
            us_release_date=None,
            original_language="en",
            origin_countries=["US"],
            production_companies=[],
            keywords=[],
            genres=[],
            runtime=90,
            overview=None,
            poster_path=None,
            vote_average=None,
            vote_count=None,
            popularity=None,
        ),
    )
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        record = s.scalar(select(SourceRecord))
        assert record.status == "unmatched"
        assert record.movie_id is None
        assert record.error == "pending manual TMDB approval"
        candidate = s.scalar(select(MatchCandidate))
        assert candidate.tmdb_id == 123456
        assert candidate.title == "Film"
        assert candidate.score > 0
        assert s.scalar(select(Movie)) is None


def test_strong_unique_candidate_is_matched_without_manual_approval(harness):
    pipeline, factory = harness
    pipeline.source.payload = {
        "url": "iffr-1",
        "director": "Director",
        "country": "US",
        "runtime_minutes": 90,
    }
    pipeline.tmdb = SimpleNamespace(
        search_candidates=lambda title, year, limit=5: [123456, 999999],
        movie=lambda tmdb_id: TMDBMovie(
            tmdb_id=tmdb_id,
            imdb_id=None,
            title="Film",
            original_title="Film",
            release_date=date(2024, 1, 1),
            us_release_date=None,
            original_language="en",
            origin_countries=["US"],
            production_companies=[],
            keywords=[],
            genres=[],
            runtime=90,
            overview=None,
            poster_path=None,
            vote_average=None,
            vote_count=None,
            popularity=None,
            directors=["Director"] if tmdb_id == 123456 else [],
        ),
    )
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        record = s.scalar(select(SourceRecord))
        assert record.status == "matched"
        assert record.movie_id == s.scalar(select(Movie)).id
        assert s.scalar(select(Movie)).tmdb_id == 123456
        assert s.scalar(select(Movie)).match_confidence == "search"


def test_trusted_source_tmdb_id_is_matched_without_manual_approval(harness):
    pipeline, factory = harness
    pipeline.source.hint = MatchHint(tmdb_id=123456)
    pipeline.tmdb = SimpleNamespace(
        movie=lambda tmdb_id: TMDBMovie(
            tmdb_id=tmdb_id,
            imdb_id=None,
            title="Film",
            original_title="Film",
            release_date=date(2024, 1, 1),
            us_release_date=None,
            original_language="en",
            origin_countries=["US"],
            production_companies=[],
            keywords=[],
            genres=[],
            runtime=90,
            overview=None,
            poster_path=None,
            vote_average=None,
            vote_count=None,
            popularity=None,
        ),
    )
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        record = s.scalar(select(SourceRecord))
        assert record.status == "matched"
        assert record.movie_id == s.scalar(select(Movie)).id
        assert s.scalar(select(Movie)).match_confidence == "source"


def test_trusted_source_imdb_id_is_matched_without_manual_approval(harness):
    pipeline, factory = harness
    pipeline.source.hint = MatchHint(imdb_id="tt1234567")
    pipeline.tmdb = SimpleNamespace(
        find_by_imdb=lambda imdb_id: 123456,
        movie=lambda tmdb_id: TMDBMovie(
            tmdb_id=tmdb_id,
            imdb_id="tt1234567",
            title="Film",
            original_title="Film",
            release_date=date(2024, 1, 1),
            us_release_date=None,
            original_language="en",
            origin_countries=["US"],
            production_companies=[],
            keywords=[],
            genres=[],
            runtime=90,
            overview=None,
            poster_path=None,
            vote_average=None,
            vote_count=None,
            popularity=None,
        ),
    )
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        record = s.scalar(select(SourceRecord))
        assert record.status == "matched"
        assert record.movie_id == s.scalar(select(Movie)).id
        assert s.scalar(select(Movie)).tmdb_id == 123456
        assert s.scalar(select(Movie)).match_confidence == "imdb"
