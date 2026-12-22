"""Issue #23: SQLite integration of MultiSourceRunner with real SyncPipeline.run.

Network/TMDB stages are disabled so these tests exercise source ingestion,
locking, commits and orchestration without approving heuristic TMDB matches.
"""

from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from cinefeedarr.db import Base
from cinefeedarr.models import SourceRecord
from cinefeedarr.multi_source import MultiSourceRunner
from cinefeedarr.sources.base import MatchHint, SourceEntry
from cinefeedarr.sync import SyncPipeline


@dataclass
class StaticSource:
    name: str
    entries: tuple[SourceEntry, ...]
    fail: bool = False

    def iter_entries(self, mode, known_ids):
        if self.fail:
            raise RuntimeError("fixture source unavailable")
        yield from self.entries

    def match_hint(self, entry):
        return MatchHint()


def entry(source, external_id):
    return SourceEntry(
        source=source, external_id=external_id, title="Example Film", year=None, payload={"url": external_id}
    )


@pytest.fixture
def harness(monkeypatch):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    # Exercise actual SyncPipeline.run and _fetch, but disable downstream
    # matching/classification/refresh. Those need separate TMDB fixture tests.
    for method in (
        "_match",
        "_remove_orphans",
        "_refresh",
        "_expire_stale",
        "_classify_and_date",
        "_apply_overrides",
        "_finish",
    ):
        monkeypatch.setattr(SyncPipeline, method, lambda self, *args, **kwargs: None)

    def make_runner(sources):
        return MultiSourceRunner(
            {s.name: (lambda s=s: SyncPipeline(factory, s, None, SimpleNamespace())) for s in sources}
        )

    yield factory, make_runner
    engine.dispose()


def records(factory):
    with factory() as db:
        return sorted((r.source, r.external_id, r.movie_id) for r in db.scalars(select(SourceRecord)))


def test_real_sync_runs_ingest_both_sources_and_are_repeatable(harness):
    factory, make_runner = harness
    runner = make_runner(
        [
            StaticSource("letterboxd", (entry("letterboxd", "lb-1"),)),
            StaticSource("iffr", (entry("iffr", "iffr-1"),)),
        ]
    )
    first = runner.run("full")
    assert [r.status for r in first] == ["ok", "ok"], first
    assert records(factory) == [("iffr", "iffr-1", None), ("letterboxd", "lb-1", None)]
    second = runner.run("full")
    assert [r.status for r in second] == ["ok", "ok"], second
    assert records(factory) == [("iffr", "iffr-1", None), ("letterboxd", "lb-1", None)]


def test_failed_iffr_sync_keeps_committed_letterboxd_records(harness):
    factory, make_runner = harness
    runner = make_runner(
        [
            StaticSource("letterboxd", (entry("letterboxd", "angelika-1"),)),
            StaticSource("iffr", (entry("iffr", "iffr-1"),), fail=True),
        ]
    )
    results = runner.run("full")
    assert results[0].status == "ok"
    assert results[1].status == "failed"
    assert records(factory) == [("letterboxd", "angelika-1", None)]


def test_fetch_normalizes_payload_and_preserves_source_url(harness):
    factory, make_runner = harness
    runner = make_runner(
        [
            StaticSource(
                "iffr",
                (
                    SourceEntry(
                        "iffr",
                        "iffr-1",
                        "Example Film",
                        None,
                        {
                            "source_url": "https://iffr.com/en/film/example",
                            "runtime_minutes": 95,
                        },
                    ),
                ),
            ),
        ]
    )
    assert runner.run("full")[0].status == "ok"
    with factory() as session:
        record = session.scalar(select(SourceRecord))
        assert record.payload_json["url"] == "https://iffr.com/en/film/example"
        assert record.payload_json["source_url"] == "https://iffr.com/en/film/example"
        assert record.payload_json["runtime_minutes"] == 95


def test_fetch_rejects_invalid_normalized_metadata(harness):
    factory, make_runner = harness
    runner = make_runner(
        [
            StaticSource(
                "iffr",
                (
                    SourceEntry(
                        "iffr",
                        "iffr-1",
                        "Example Film",
                        None,
                        {"runtime_minutes": "95"},
                    ),
                ),
            ),
        ]
    )
    result = runner.run("full")[0]
    assert result.status == "failed"
    assert "runtime_minutes" in result.error
    assert records(factory) == []
