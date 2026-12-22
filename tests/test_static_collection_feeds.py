"""Issue #23 static build collection feed publishing tests."""

import json

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from cinefeedarr.collection_membership import CollectionMembership
from cinefeedarr.db import Base
from cinefeedarr.models import Movie
from cinefeedarr.static_collection_feeds import write_collection_feeds


def test_static_collection_feeds_are_separated(tmp_path):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        a = Movie(tmdb_id=1001, imdb_id="tt0001001", title="Angelika Film")
        b = Movie(tmdb_id=1002, imdb_id="tt0001002", title="IFFR Film")
        session.add_all([a, b])
        session.flush()
        session.add_all(
            [
                CollectionMembership(
                    collection="angelika", source="letterboxd", external_id="lb-1", movie_id=a.id
                ),
                CollectionMembership(
                    collection="international-arthouse", source="iffr", external_id="iffr-1", movie_id=b.id
                ),
                CollectionMembership(
                    collection="iffr-2025-tiger-competition",
                    source="iffr",
                    external_id="iffr-1",
                    movie_id=b.id,
                ),
            ]
        )
        session.flush()
        paths = write_collection_feeds(
            session,
            tmp_path,
            "https://example.test",
            collections=("angelika", "international-arthouse", "iffr-2025-tiger-competition"),
        )
    assert len(paths) == 6
    angelika = json.loads((tmp_path / "feeds/angelika.json").read_text(encoding="utf-8"))
    iffr = json.loads((tmp_path / "feeds/international-arthouse.json").read_text(encoding="utf-8"))
    assert [x["imdb_id"] for x in angelika] == ["tt0001001"]
    assert [x["imdb_id"] for x in iffr] == ["tt0001002"]
    section = json.loads((tmp_path / "feeds/iffr-2025-tiger-competition.json").read_text(encoding="utf-8"))
    assert [x["imdb_id"] for x in section] == ["tt0001002"]
    assert "IFFR Film" not in (tmp_path / "feeds/angelika.rss").read_text(encoding="utf-8")
    engine.dispose()


def test_default_collection_feeds_include_known_iffr_sections(tmp_path):
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        paths = write_collection_feeds(session, tmp_path, "https://example.test")
    assert (tmp_path / "feeds/international-arthouse.json").exists()
    assert (tmp_path / "feeds/iffr-2025-tiger-competition.rss").exists()
    assert len(paths) == 20
    engine.dispose()
