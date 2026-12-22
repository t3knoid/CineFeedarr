"""Issue #24: collection grouping, atomic collection feeds and paginated collection pages."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from cinefeedarr import build as build_module
from cinefeedarr.build import BuildError, build, collection_page_path, group_cards
from cinefeedarr.collection_membership import CollectionMembership
from cinefeedarr.models import Movie
from cinefeedarr.presets import COLLECTION_FEEDS

ANGELIKA_PRESETS = [
    "angelika-top-100",
    "angelika-90s-2000s",
    "angelika-last-5-years",
    "angelika-foreign-indie",
]


def _add_members(catalog, collection: str, tmdb_ids: list[int]) -> None:
    for tmdb_id in tmdb_ids:
        movie = catalog.scalar(select(Movie).where(Movie.tmdb_id == tmdb_id))
        catalog.add(
            CollectionMembership(
                collection=collection, source="iffr", external_id=f"iffr-{tmdb_id}", movie_id=movie.id
            )
        )
    catalog.commit()


@pytest.fixture
def built(catalog, settings_env) -> Path:
    _add_members(catalog, "international-arthouse", [1, 2, 3])
    _add_members(catalog, "iffr-2025-tiger-competition", [2])
    return build(catalog, settings_env, install_packages=False).out_dir


def _group_sections(home: str) -> dict[str, str]:
    parts = re.split(r'<section class="collection collection-group" id="group-([a-z0-9-]+)">', home)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


# ------------------------------------------------------------------ grouping


def test_home_renders_every_group_and_card(built):
    home = (built / "site/index.html").read_text(encoding="utf-8")
    groups = _group_sections(home)
    assert list(groups) == ["iffr", "angelika"]  # COLLECTION_GROUPS position order
    assert "<h2>International &amp; Arthouse</h2>" in groups["iffr"]
    assert "<h2>Angelika Film Center, NYC</h2>" in groups["angelika"]
    paged = [slug for slug, data in COLLECTION_FEEDS.items() if data.get("page", True)]
    assert len(paged) >= 7
    for slug in paged:
        assert f'href="/presets/{slug}/"' in groups["iffr"]
    for slug in ANGELIKA_PRESETS:
        assert f'href="/presets/{slug}/"' in groups["angelika"]
        assert f"/presets/{slug}/" not in groups["iffr"]
    # Within a group, cards follow each entry's `position`.
    order = [groups["iffr"].index(f'href="/presets/{slug}/"') for slug in paged]
    assert order == sorted(order)


def _card(slug, group, position=0):
    return {"slug": slug, "group": group, "position": position}


def _preset(slug):
    return {"preset": SimpleNamespace(slug=slug)}


def test_group_cards_adds_new_groups_without_template_changes(monkeypatch):
    monkeypatch.setattr(
        build_module,
        "COLLECTION_GROUPS",
        {
            "angelika": {"name": "Angelika", "position": 20, "preset_collection": "angelika-nyc"},
            "criterion": {"name": "Criterion", "position": 5},
            "empty": {"name": "Nothing here", "position": 1},
        },
    )
    groups = group_cards(
        [_card("crit-b", "criterion", 20), _card("crit-a", "criterion", 10), _card("stray", "unknown")],
        [_preset("angelika-top-100"), _preset("zzz-unmapped")],
    )
    assert [g["id"] for g in groups] == ["criterion", "angelika", "other"]
    assert [c["slug"] for c in groups[0]["collections"]] == ["crit-a", "crit-b"]
    assert [p["preset"].slug for p in groups[1]["presets"]] == ["angelika-top-100"]
    assert [c["slug"] for c in groups[2]["collections"]] == ["stray"]
    assert [p["preset"].slug for p in groups[2]["presets"]] == ["zzz-unmapped"]


def test_angelika_urls_feeds_and_pages_unchanged(built):
    site = built / "site"
    for slug in ANGELIKA_PRESETS:
        assert (site / f"presets/{slug}/index.html").is_file()
        assert (site / f"feeds/{slug}.rss").is_file()
        assert (site / f"feeds/{slug}.json").is_file()
    assert (site / "feeds/angelika.rss").is_file()
    assert (site / "feeds/angelika.json").is_file()
    assert not (site / "presets/angelika").exists()  # feed-only collection: no page


# ------------------------------------------------------------------ collection feeds


def test_collection_feeds_are_written_by_the_core_build(built):
    feeds = built / "site/feeds"
    for slug in COLLECTION_FEEDS:
        assert (feeds / f"{slug}.rss").is_file(), slug
        assert (feeds / f"{slug}.json").is_file(), slug
    arthouse = json.loads((feeds / "international-arthouse.json").read_text(encoding="utf-8"))
    assert {x["imdb_id"] for x in arthouse} == {"tt0000001", "tt0000002", "tt0000003"}
    assert not Path(str(built) + ".tmp").exists()


def test_collection_feed_failure_keeps_previous_dist(built, catalog, settings_env, monkeypatch):
    marker = built / "site/index.html"
    before = marker.read_text(encoding="utf-8")
    feed = built / "site/feeds/international-arthouse.json"
    feed_before = feed.read_text(encoding="utf-8")

    def boom(*a, **k):
        raise BuildError("collection feed failure")

    monkeypatch.setattr(build_module, "write_collection_feeds", boom)
    with pytest.raises(BuildError, match="collection feed failure"):
        build(catalog, settings_env, install_packages=False)
    assert marker.read_text(encoding="utf-8") == before
    assert feed.read_text(encoding="utf-8") == feed_before
    assert not Path(str(built) + ".tmp").exists()


# ------------------------------------------------------------------ collection pages


def test_small_collection_is_one_page(built):
    site = built / "site"
    page = (site / "presets/international-arthouse/index.html").read_text(encoding="utf-8")
    assert "3 films" in page
    assert 'class="pager"' not in page
    assert "Source: International Film Festival Rotterdam" in page
    assert not (site / "presets/international-arthouse/page").exists()


def test_large_collection_is_paginated(catalog, settings_env, monkeypatch):
    monkeypatch.setattr(build_module, "COLLECTION_PAGE_SIZE", 2)
    _add_members(catalog, "international-arthouse", [1, 2, 3, 6, 8])  # 5 films -> 3 pages
    site = build(catalog, settings_env, install_packages=False).out_dir / "site"
    root = site / "presets/international-arthouse"
    first = (root / "index.html").read_text(encoding="utf-8")
    second = (root / "page/2/index.html").read_text(encoding="utf-8")
    last = (root / "page/3/index.html").read_text(encoding="utf-8")
    assert not (root / "page/1").exists() and not (root / "page/4").exists()
    assert "Page 1 of 3" in first and 'href="/presets/international-arthouse/page/2/"' in first
    assert "← Previous" not in first
    assert "Showing films 3–4 of 5" in second
    assert 'href="/presets/international-arthouse/"' in second  # back to the stable URL
    assert 'href="/presets/international-arthouse/page/3/"' in second
    assert "Next →" not in last and last.count('class="card"') == 1
    assert sum(text.count('class="card"') for text in (first, second, last)) == 5
    # The home card and the feeds still cover the whole collection.
    home = (site / "index.html").read_text(encoding="utf-8")
    assert 'href="/presets/international-arthouse/"' in home
    feed = json.loads((site / "feeds/international-arthouse.json").read_text(encoding="utf-8"))
    assert len(feed) == 5


def test_collection_page_path():
    assert collection_page_path("iffr-2025-harbour", 1) == "/presets/iffr-2025-harbour/"
    assert collection_page_path("iffr-2025-harbour", 4) == "/presets/iffr-2025-harbour/page/4/"
