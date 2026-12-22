"""Issue #23: real SQLite/apply_tmdb integration with deterministic TMDBMovie data."""

from datetime import date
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
from cinefeedarr.tmdb import TMDBMovie


class IFFR:
    name = "iffr"

    def iter_entries(self, mode, known_ids):
        yield SourceEntry("iffr", "film-1", "Source Film", 2024, {"url": "film-1"})

    def match_hint(self, entry):
        return MatchHint()


@pytest.fixture
def factory(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    for name in (
        "_remove_orphans",
        "_refresh",
        "_expire_stale",
        "_classify_and_date",
        "_apply_overrides",
        "_finish",
    ):
        monkeypatch.setattr(SyncPipeline, name, lambda self, *a, **kw: None)
    with sessions() as s:
        approve(s, source="iffr", external_id="film-1", tmdb_id=123456, approved_by="reviewer")
        s.commit()
    yield sessions
    engine.dispose()


def details():
    return TMDBMovie(
        tmdb_id=123456,
        imdb_id="tt1234567",
        title="Verified Film",
        original_title="Original Film",
        release_date=date(2024, 4, 12),
        us_release_date=date(2024, 5, 3),
        original_language="fr",
        origin_countries=["FR"],
        production_companies=["Example Studio"],
        keywords=["arthouse"],
        genres=[(18, "Drama")],
        runtime=102,
        overview="A verified film.",
        poster_path="/poster.jpg",
        vote_average=7.2,
        vote_count=250,
        popularity=12.5,
    )


def test_approved_new_movie_receives_full_tmdb_metadata(factory):
    tmdb = Mock()
    tmdb.movie.return_value = details()
    pipeline = SyncPipeline(factory, IFFR(), tmdb, SimpleNamespace())
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        movie = s.scalar(select(Movie))
        assert movie is not None
        assert movie.tmdb_id == 123456
        assert movie.title == "Verified Film"
        assert movie.imdb_id == "tt1234567"
        assert movie.release_date == date(2024, 4, 12)
        assert movie.us_release_date == date(2024, 5, 3)
        assert movie.original_language == "fr"
        assert movie.origin_countries == ["FR"]
        assert movie.runtime == 102
        assert movie.overview == "A verified film."
        assert movie.tmdb_rating == 7.2
        assert movie.tmdb_votes == 250
        assert {genre.name for genre in movie.genres} == {"Drama"}
        assert s.scalar(select(SourceRecord)).movie_id == movie.id


def test_existing_catalog_movie_is_reused_without_overwriting(factory):
    with factory() as s:
        existing = Movie(tmdb_id=123456, title="Angelika Title", match_confidence="letterboxd")
        s.add(existing)
        s.commit()
        existing_id = existing.id
    tmdb = Mock()
    pipeline = SyncPipeline(factory, IFFR(), tmdb, SimpleNamespace())
    assert pipeline.run("full").status == "ok"
    with factory() as s:
        movies = list(s.scalars(select(Movie)))
        assert len(movies) == 1
        assert movies[0].id == existing_id
        assert movies[0].title == "Angelika Title"
        assert s.scalar(select(SourceRecord)).movie_id == existing_id
    tmdb.movie.assert_not_called()


def test_all_sources_use_the_shared_tmdb_enrichment_method(factory, monkeypatch):
    from cinefeedarr import sync

    calls = []
    monkeypatch.setattr(
        sync,
        "apply_tmdb",
        lambda session, movie, details, cache: calls.append((movie.tmdb_id, details.tmdb_id)),
    )
    tmdb = Mock()
    tmdb.movie.return_value = details()
    pipeline = SyncPipeline(factory, IFFR(), tmdb, SimpleNamespace())
    assert pipeline.run("full").status == "ok"
    assert calls == [(123456, 123456)]


def test_enrichment_exception_does_not_commit_partial_movie(factory, monkeypatch):
    tmdb = Mock()
    tmdb.movie.return_value = details()

    def fail_enrichment(*args, **kwargs):
        raise RuntimeError("simulated enrichment failure")

    monkeypatch.setattr("cinefeedarr.sync.apply_tmdb", fail_enrichment)
    pipeline = SyncPipeline(factory, IFFR(), tmdb, SimpleNamespace())
    result = pipeline.run("full")
    assert result.status != "ok" or result.failed > 0
    with factory() as s:
        assert s.scalar(select(Movie)) is None
        record = s.scalar(select(SourceRecord))
        assert record is None or record.movie_id is None
