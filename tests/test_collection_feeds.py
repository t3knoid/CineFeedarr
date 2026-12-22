"""Issue #23 collection-scoped feed selection and rendering tests."""

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cinefeedarr.collection_feeds import collection_json, collection_rss, movies_for_collection
from cinefeedarr.collection_membership import CollectionMembership
from cinefeedarr.db import Base
from cinefeedarr.models import Movie


@pytest.fixture
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as s:
        shared = Movie(tmdb_id=1001, imdb_id="tt0001001", title="Shared")
        angelika = Movie(tmdb_id=1002, imdb_id="tt0001002", title="Angelika Only")
        iffr = Movie(tmdb_id=1003, imdb_id="tt0001003", title="IFFR Only")
        s.add_all([shared, angelika, iffr])
        s.flush()
        s.add_all(
            [
                CollectionMembership(
                    collection="angelika", source="letterboxd", external_id="lb-shared", movie_id=shared.id
                ),
                CollectionMembership(
                    collection="angelika", source="letterboxd", external_id="lb-only", movie_id=angelika.id
                ),
                CollectionMembership(
                    collection="international-arthouse",
                    source="iffr",
                    external_id="iffr-shared",
                    movie_id=shared.id,
                ),
                CollectionMembership(
                    collection="international-arthouse",
                    source="iffr",
                    external_id="iffr-only",
                    movie_id=iffr.id,
                ),
            ]
        )
        s.commit()
        yield s
    engine.dispose()


def test_angelika_selection_excludes_iffr_only(session):
    assert {m.tmdb_id for m in movies_for_collection(session, "angelika")} == {1001, 1002}


def test_iffr_selection_excludes_angelika_only(session):
    assert {m.tmdb_id for m in movies_for_collection(session, "international-arthouse")} == {1001, 1003}


def test_shared_movie_not_duplicated_within_collection(session):
    assert len(movies_for_collection(session, "angelika")) == 2


def test_json_feed_is_collection_scoped(session):
    data = json.loads(collection_json(session, "international-arthouse"))
    assert {item["imdb_id"] for item in data} == {"tt0001001", "tt0001003"}


def test_rss_feed_is_collection_scoped(session):
    rss = collection_rss(
        session,
        "angelika",
        title="Angelika",
        link="https://example.test",
        description="Angelika movies",
        base_url="https://example.test",
    )
    assert "Angelika Only" in rss and "Shared" in rss
    assert "IFFR Only" not in rss
