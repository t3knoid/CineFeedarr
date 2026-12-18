from __future__ import annotations

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from cinefeedarr import db
from cinefeedarr.models import Engagement, Movie, SourceRecord, SyncRun
from cinefeedarr.sources.base import MatchHint, SourceEntry
from cinefeedarr.sync import SyncLocked, SyncPipeline, acquire_lock, release_lock
from cinefeedarr.tmdb import TMDBClient

TMDB = {
    76: {"title": "Before Sunrise", "date": "1995-01-27", "lang": "en", "country": ["US"], "imdb": "tt0112471",
         "rating": 7.9, "votes": 5000, "companies": ["Castle Rock Entertainment"], "genres": [(10749, "Romance")]},
    680: {"title": "Pulp Fiction", "date": "1994-09-10", "lang": "en", "country": ["US"], "imdb": "tt0110912",
          "rating": 8.5, "votes": 28000, "companies": ["Miramax", "A Band Apart"], "genres": [(53, "Thriller")]},
    194: {"title": "Amélie", "date": "2001-04-25", "lang": "fr", "country": ["FR"], "imdb": "tt0211915",
          "rating": 7.9, "votes": 11000, "companies": ["Claudie Ossard Productions"], "genres": [(35, "Comedy")]},
    999: {"title": "Studio Blockbuster", "date": "2010-07-01", "lang": "en", "country": ["US"], "imdb": "tt9999999",
          "rating": 7.0, "votes": 20000, "companies": ["Warner Bros. Pictures"], "genres": [(28, "Action")]},
}


def tmdb_payload(tid: int, votes_bump: int = 0) -> dict:
    d = TMDB[tid]
    return {
        "id": tid, "imdb_id": d["imdb"], "title": d["title"], "original_title": d["title"],
        "release_date": d["date"], "original_language": d["lang"], "origin_country": d["country"],
        "production_companies": [{"name": c} for c in d["companies"]],
        "genres": [{"id": g, "name": n} for g, n in d["genres"]],
        "vote_average": d["rating"], "vote_count": d["votes"] + votes_bump, "popularity": 10.0,
        "poster_path": f"/p{tid}.jpg", "runtime": 100, "overview": "...",
        "keywords": {"keywords": []},
        "release_dates": {"results": [{"iso_3166_1": "US", "release_dates": [{"type": 3, "release_date": d["date"] + "T00:00:00.000Z"}]}]},
    }


class FakeSource:
    name = "letterboxd"

    def __init__(self, entries: list[tuple[str, str, int, MatchHint]]):
        self.entries = entries
        self.hint_calls = 0

    def iter_entries(self, mode, known_ids):
        for slug, title, year, _ in self.entries:
            yield SourceEntry("letterboxd", slug, title, year, {"url": f"https://letterboxd.com/film/{slug}/"})

    def match_hint(self, entry):
        self.hint_calls += 1
        return next(h for slug, _, _, h in self.entries if slug == entry.external_id)


@pytest.fixture
def tmdb_mock():
    with respx.mock(assert_all_called=False) as router:
        router.get(url__regex=r"https://api\.themoviedb\.org/3/movie/(?P<tid>\d+)").mock(
            side_effect=lambda request, tid: httpx.Response(200, json=tmdb_payload(int(tid)))
        )
        router.get(url__regex=r"https://api\.themoviedb\.org/3/search/movie.*").mock(
            return_value=httpx.Response(200, json={"results": [{"id": 194, "release_date": "2001-04-25"}]})
        )
        router.get(url__regex=r"https://api\.themoviedb\.org/3/find/.*").mock(
            return_value=httpx.Response(200, json={"movie_results": [{"id": 680}]})
        )
        yield router


def make_pipeline(settings, source):
    factory = sessionmaker(bind=db.get_engine(), expire_on_commit=False)
    tmdb = TMDBClient("test-key", "test-agent", delay=0)
    return SyncPipeline(factory, source, tmdb, settings), factory


ENTRIES = [
    ("before-sunrise", "Before Sunrise", 1995, MatchHint(tmdb_id=76, rating=4.29)),
    ("pulp-fiction", "Pulp Fiction", 1994, MatchHint(imdb_id="tt0110912")),  # matched through /find
    ("amelie", "Amélie", 2001, MatchHint()),  # matched through search
    ("blockbuster", "Studio Blockbuster", 2010, MatchHint(tmdb_id=999)),
]


def test_full_sync_matches_enriches_classifies(session, settings_env, tmdb_mock):
    pipeline, factory = make_pipeline(settings_env, FakeSource(ENTRIES))
    run = pipeline.run("full")
    assert run.status == "ok", run.error
    assert (run.added, run.failed) == (4, 0)
    with factory() as s:
        movies = {m.tmdb_id: m for m in s.scalars(select(Movie))}
        assert set(movies) == {76, 680, 194, 999}
        bs = movies[76]
        assert bs.match_confidence == "letterboxd" and bs.letterboxd_rating == 4.29
        assert bs.letterboxd_slug == "before-sunrise" and bs.imdb_id == "tt0112471"
        assert bs.engagement_date.isoformat() == "1995-01-27"
        assert movies[680].match_confidence == "imdb" and movies[194].match_confidence == "search"
        assert movies[194].is_foreign and not movies[76].is_foreign
        assert movies[680].is_independent  # Miramax is on the indie list
        assert not movies[999].is_independent  # Warner Bros. major
        assert [g.name for g in movies[76].genres] == ["Romance"]
        assert s.scalar(select(SyncRun).order_by(SyncRun.id.desc())).status == "ok"


def test_sync_is_idempotent_and_never_deletes(session, settings_env, tmdb_mock):
    source = FakeSource(ENTRIES)
    pipeline, factory = make_pipeline(settings_env, source)
    pipeline.run("full")
    calls = source.hint_calls
    # Second run with one film gone from the source: nothing deleted, no re-matching of known films.
    source.entries = ENTRIES[:2]
    run = pipeline.run("full")
    assert run.status == "ok" and run.added == 0
    assert source.hint_calls == calls
    with factory() as s:
        assert s.scalar(select(Movie).where(Movie.tmdb_id == 194)) is not None
        assert len(list(s.scalars(select(Engagement)))) == 4
        assert len(list(s.scalars(select(SourceRecord)))) == 4


def test_overrides_force_match_exclude_set_field(session, settings_env, tmdb_mock, tmp_path):
    overrides = (
        "- action: exclude\n  tmdb_id: 999\n"
        "- action: set_field\n  tmdb_id: 76\n  field: engagement_date\n  value: '1995-02-03'\n"
        "- action: set_field\n  tmdb_id: 680\n  field: is_independent\n  value: 'false'\n"
    )
    (tmp_path / "overrides.yaml").write_text(overrides, encoding="utf-8")
    pipeline, factory = make_pipeline(settings_env, FakeSource(ENTRIES))
    pipeline.run("full")
    # A force_match added later re-points an already matched record.
    (tmp_path / "overrides.yaml").write_text(
        overrides + "- action: force_match\n  external_id: amelie\n  tmdb_id: 76\n", encoding="utf-8"
    )
    pipeline.run("full")
    with factory() as s:
        movies = {m.tmdb_id: m for m in s.scalars(select(Movie))}
        assert movies[999].is_excluded
        assert movies[76].engagement_date.isoformat() == "1995-02-03"
        assert movies[680].is_independent is False
        rec = s.scalar(select(SourceRecord).where(SourceRecord.external_id == "amelie"))
        assert rec.movie_id == movies[76].id and movies[76].match_confidence == "manual"


def test_unmatched_records_are_retried(session, settings_env, tmdb_mock):
    tmdb_mock.get(url__regex=r"https://api\.themoviedb\.org/3/search/movie.*").mock(
        return_value=httpx.Response(200, json={"results": []})
    )
    pipeline, factory = make_pipeline(settings_env, FakeSource([("unknown", "Unknown Film", 1990, MatchHint())]))
    run = pipeline.run("full")
    assert run.status == "ok" and run.failed == 1
    with factory() as s:
        rec = s.scalar(select(SourceRecord))
        assert rec.status == "unmatched" and rec.error == "no TMDB match"


def test_refresh_updates_votes(session, settings_env, tmdb_mock):
    pipeline, factory = make_pipeline(settings_env, FakeSource(ENTRIES[:1]))
    pipeline.run("full")
    with factory() as s:
        m = s.scalar(select(Movie))
        m.enriched_at = m.enriched_at.replace(year=2000)
        s.commit()
    tmdb_mock.get(url__regex=r"https://api\.themoviedb\.org/3/movie/(?P<tid>\d+)").mock(
        side_effect=lambda request, tid: httpx.Response(200, json=tmdb_payload(int(tid), votes_bump=100))
    )
    pipeline.source = None
    run = pipeline.run("refresh")
    assert run.status == "ok"
    with factory() as s:
        assert s.scalar(select(Movie)).tmdb_votes == 5100


def test_lock_prevents_concurrent_sync(session, settings_env, tmdb_mock):
    pipeline, factory = make_pipeline(settings_env, FakeSource(ENTRIES))
    with factory() as s:
        assert acquire_lock(s)
        with pytest.raises(SyncLocked):
            pipeline.run("full")
        release_lock(s)
    assert pipeline.run("full").status == "ok"


def test_bad_tmdb_key_fails_run_but_keeps_data(session, settings_env, tmdb_mock):
    pipeline, factory = make_pipeline(settings_env, FakeSource(ENTRIES[:1]))
    pipeline.run("full")
    tmdb_mock.get(url__regex=r"https://api\.themoviedb\.org/3/movie/(?P<tid>\d+)").mock(
        return_value=httpx.Response(401, json={})
    )
    with factory() as s:
        m = s.scalar(select(Movie))
        m.enriched_at = m.enriched_at.replace(year=2000)
        s.commit()
    run = pipeline.run("refresh")
    assert run.status == "failed" and "401" in run.error
    with factory() as s:
        assert s.scalar(select(Movie)).title == "Before Sunrise"
