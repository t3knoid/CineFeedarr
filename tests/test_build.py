"""The static build, the Function handler, preview, fetch-db and the TMDB-5 data rules."""

from __future__ import annotations

import gzip
import json
import sqlite3
import subprocess
import threading
import urllib.error
import urllib.request
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from cinefeedarr import db
from cinefeedarr.build import BuildError, build, check_sqlite, function_packages_command
from cinefeedarr.collection_membership import CollectionMembership
from cinefeedarr.handler import Runtime
from cinefeedarr.models import Movie, utcnow
from cinefeedarr.preview import make_server
from cinefeedarr.remote import FetchError, deploy, fetch_db

SLUGS = ["angelika-top-100", "angelika-90s-2000s", "angelika-last-5-years", "angelika-foreign-indie"]
TMDB_ONLY = ("poster", "TMDB-OVERVIEW-TEXT", "tmdb_rating", "rating", "votes", "genres", "overview")


@pytest.fixture
def built(catalog, settings_env) -> Path:
    movie = catalog.scalar(select(Movie).where(Movie.tmdb_id == 2))
    catalog.add_all(
        [
            CollectionMembership(
                collection="international-arthouse",
                source="iffr",
                external_id="iffr-shared",
                movie_id=movie.id,
            ),
            CollectionMembership(
                collection="iffr-2025-tiger-competition",
                source="iffr",
                external_id="iffr-shared",
                movie_id=movie.id,
            ),
        ]
    )
    catalog.commit()
    report = build(catalog, settings_env, install_packages=False)  # no network in tests
    assert report.movies == 10  # 11 films, one excluded
    return report.out_dir


@pytest.fixture
def runtime(built) -> Runtime:
    return Runtime.from_dir(built / "api", build_token="build-secret")


def get(rt: Runtime, path: str, query=(), headers=None):
    return rt.handle("GET", path, list(query), headers or {})


def assert_no_tmdb_data(text: str) -> None:
    for word in TMDB_ONLY:
        assert word not in text, word


# ------------------------------------------------------------------ build output


def test_build_writes_site_and_function(built):
    site, api = built / "site", built / "api"
    for rel in [
        "index.html",
        "explore/index.html",
        "data/index.html",
        "about/index.html",
        "404.html",
        "movies/1/index.html",
        "static/style.css",
        "feeds/international-arthouse.json",
        "feeds/iffr-2025-tiger-competition.rss",
        "data/v1/movies.json",
        "data/v1/presets.json",
        "data/v1/genres.json",
        "data/v1/status.json",
        "staticwebapp.config.json",
    ]:
        assert (site / rel).is_file(), rel
    for slug in SLUGS:
        assert (site / f"presets/{slug}/index.html").is_file()
        assert (site / f"feeds/{slug}.rss").is_file()
        assert (site / f"feeds/{slug}.json").is_file()
        assert (site / f"data/v1/presets/{slug}.json").is_file()
    assert not (site / "movies/9").exists()  # excluded film
    # The database ships with the Function only (DB-6, TMDB-4).
    assert not list(site.rglob("*.db")) and not list(site.rglob("*.gz"))
    for rel in [
        "catalog.db",
        "catalog.db.gz",
        "settings.json",
        "host.json",
        "requirements.txt",
        "catalog_api/function.json",
        "catalog_api/__init__.py",
        "cinefeedarr/handler.py",
    ]:
        assert (api / rel).is_file(), rel
    assert not (api / "cinefeedarr/static").exists()
    check_sqlite(api / "catalog.db")
    conn = sqlite3.connect(api / "catalog.db")
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    conn.close()


def test_swa_config(built):
    cfg = json.loads((built / "site/staticwebapp.config.json").read_text())
    assert cfg["platform"]["apiRuntime"] == "python:3.11"
    assert cfg["routes"][0] == {"route": "/feeds/custom.rss", "rewrite": "/api/feeds/custom.rss"}
    feeds = next(r for r in cfg["routes"] if r["route"] == "/feeds/*")
    assert feeds["headers"]["Cache-Control"] == "public, max-age=3600"
    assert cfg["mimeTypes"][".rss"] == "application/rss+xml"
    assert cfg["responseOverrides"]["404"]["rewrite"] == "/404.html"


def test_pages_show_branding_and_tmdb_notice(built):
    site = built / "site"
    home = (site / "index.html").read_text(encoding="utf-8")
    assert "Discover Great Films. Build a Better Radarr Library." in home
    assert "/presets/angelika-top-100/" in home
    assert "International &amp; Arthouse" in home
    assert "IFFR 2025 Tiger Competition" in home
    assert "curated from the Letterboxd list" not in home
    assert "Curated IFFR programme collections" not in home
    assert "Innovative films from emerging international filmmakers." in home
    assert 'href="/presets/iffr-2025-tiger-competition/"' in home
    about = (site / "about/index.html").read_text(encoding="utf-8")
    assert "International & Arthouse" in about
    assert "International Film Festival Rotterdam" in about
    collection_page = (site / "presets/iffr-2025-tiger-competition/index.html").read_text(encoding="utf-8")
    assert "Pulp Fiction" in collection_page
    assert 'src="https://image.tmdb.org/t/p/w342/poster2.jpg"' in collection_page
    assert 'download="cinefeedarr-angelika-top-100-' in home
    assert '<img src="/static/tmdb-logo.svg" alt="TMDB"' in home
    assert (site / "static/tmdb-logo.svg").is_file()
    for page in site.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        assert (
            "This website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB."
            in text
        ), page
    explore = (site / "explore/index.html").read_text(encoding="utf-8")
    assert 'hx-get="/api/explore"' in explore and "htmx.min.js" in explore
    # TMDB data is fine on our own pages.
    assert "TMDB-OVERVIEW-TEXT" in (site / "movies/1/index.html").read_text(encoding="utf-8")
    data = (site / "data/index.html").read_text(encoding="utf-8")
    assert "/feeds/international-arthouse.rss" in data
    assert "/feeds/iffr-2025-tiger-competition.json" in data


def test_static_feeds_follow_tmdb5(built):
    site = built / "site"
    rss = (site / "feeds/angelika-top-100.rss").read_text(encoding="utf-8")
    assert "<title>Pulp Fiction [LB] (1994)</title>" in rss  # source-list title
    assert "<link>https://cinefeedarr.test/movies/2/</link>" in rss
    assert "<tmdb:imdb_id>tt0000002</tmdb:imdb_id>" in rss
    assert "Engagement date: 1994-06-01" in rss
    assert_no_tmdb_data(rss.split("<item>", 1)[1])  # the channel description is our own filter text
    items = json.loads((site / "feeds/angelika-top-100.json").read_text(encoding="utf-8"))
    assert items and all(set(i) == {"title", "imdb_id"} for i in items)
    assert {"title": "Pulp Fiction [LB]", "imdb_id": "tt0000002"} in items


def test_open_json_follows_tmdb5(built):
    data = built / "site/data/v1"
    movies = json.loads((data / "movies.json").read_text(encoding="utf-8"))
    assert movies["count"] == 10
    assert "not endorsed, certified, or otherwise approved by TMDB" in movies["attribution"]["tmdb"]
    film = next(m for m in movies["movies"] if m["tmdb_id"] == 2)
    assert film == {
        "title": "Pulp Fiction [LB]",
        "year": 1994,
        "engagement_date": "1994-06-01",
        "is_foreign": False,
        "is_independent": False,
        "presets": ["angelika-top-100", "angelika-90s-2000s"],
        "tmdb_id": 2,
        "imdb_id": "tt0000002",
        "letterboxd_slug": "film-2",
        "page_url": "https://cinefeedarr.test/movies/2/",
    }
    assert_no_tmdb_data(json.dumps(movies["movies"]))
    presets = json.loads((data / "presets.json").read_text(encoding="utf-8"))
    assert [p["slug"] for p in presets["presets"]] == SLUGS
    assert presets["presets"][0]["collection"] == "angelika-nyc"
    top = json.loads((data / "presets/angelika-top-100.json").read_text(encoding="utf-8"))
    assert top["movies"][0]["title"] == "Pulp Fiction [LB]"
    genres = json.loads((data / "genres.json").read_text(encoding="utf-8"))
    assert "Drama" in genres["genres"]
    status = json.loads((data / "status.json").read_text(encoding="utf-8"))
    assert status["movies_listed"] == 10 and "built_at" in status


def test_build_refuses_empty_catalog(session, settings_env):
    with pytest.raises(BuildError):
        build(session, settings_env, install_packages=False)


def test_failed_build_keeps_previous_dist(built, catalog, settings_env, monkeypatch):
    marker = built / "site/index.html"
    before = marker.read_text(encoding="utf-8")

    def boom(*a, **k):
        raise BuildError("broken")

    monkeypatch.setattr("cinefeedarr.build.bundle_database", boom)
    with pytest.raises(BuildError):
        build(catalog, settings_env, install_packages=False)
    assert marker.read_text(encoding="utf-8") == before
    assert not Path(str(built) + ".tmp").exists()


def test_function_packages_command_targets_the_function_runtime(tmp_path):
    cmd = function_packages_command(tmp_path)
    assert cmd[1:4] == ["-m", "pip", "install"]
    assert cmd[cmd.index("--requirement") + 1] == str(tmp_path / "requirements.txt")
    assert cmd[cmd.index("--target") + 1] == str(tmp_path / "python_packages")
    assert cmd[cmd.index("--platform") + 1].endswith("x86_64")
    assert cmd[cmd.index("--python-version") + 1] == "3.11"
    assert "--only-binary=:all:" in cmd


def test_build_installs_function_packages(catalog, settings_env, monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        target = Path(cmd[cmd.index("--target") + 1])
        (target / "sqlalchemy").mkdir(parents=True)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr("cinefeedarr.build.subprocess.run", fake_run)
    out = build(catalog, settings_env).out_dir
    assert len(calls) == 1
    assert (out / "api/python_packages/sqlalchemy").is_dir()
    assert not list((out / "site").rglob("python_packages"))


def test_failed_package_install_fails_the_build(built, catalog, settings_env, monkeypatch):
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, "", "ERROR: No matching distribution found")

    monkeypatch.setattr("cinefeedarr.build.subprocess.run", fake_run)
    with pytest.raises(BuildError, match="No matching distribution"):
        build(catalog, settings_env)
    assert (built / "site/index.html").is_file()  # previous dist/ kept


def test_entry_point_puts_bundled_packages_on_path():
    src = (Path(__file__).parent.parent / "cinefeedarr/function/catalog_api/__init__.py").read_text()
    assert src.index("sys.path.append(_PACKAGES)") < src.index("import azure.functions")


# ------------------------------------------------------------------ Function handler


def test_movies_endpoint(runtime):
    resp = get(runtime, "/api/v1/movies", [("genres", "romance"), ("sort", "title")])
    assert resp.status == 200
    assert resp.headers["Access-Control-Allow-Origin"] == "*"
    data = json.loads(resp.body)
    assert [m["title"] for m in data["movies"]] == ["Amélie [LB]", "Before Sunrise [LB]"]
    assert_no_tmdb_data(json.dumps(data["movies"]))
    assert "angelika-top-100" in data["movies"][0]["presets"]


def test_movies_paging_cap_and_preset(runtime):
    data = json.loads(get(runtime, "/api/v1/movies", [("limit", "1000"), ("acclaimed", "false")]).body)
    assert data["limit"] == 200
    data = json.loads(get(runtime, "/api/v1/movies", [("preset", "angelika-foreign-indie")]).body)
    assert data["preset"] == "angelika-foreign-indie"
    assert {m["title"] for m in data["movies"]} >= {"Amélie [LB]", "Parasite [LB]"}


def test_problem_responses(runtime):
    resp = get(runtime, "/api/v1/movies", [("bogus", "1")])
    assert resp.status == 422
    assert resp.headers["Content-Type"] == "application/problem+json"
    assert json.loads(resp.body)["status"] == 422
    assert get(runtime, "/api/v1/movies", [("preset", "nope")]).status == 404
    assert get(runtime, "/api/nothing").status == 404
    assert runtime.handle("POST", "/api/v1/movies", [], {}).status == 405


def test_custom_feeds(runtime):
    resp = get(runtime, "/api/feeds/custom.rss", [("genres", "thriller")])
    assert resp.status == 200 and resp.headers["Content-Type"].startswith("application/rss+xml")
    body = resp.body.decode()
    assert "Pulp Fiction [LB] (1994)" in body and "Before Sunrise" not in body
    assert_no_tmdb_data(body.split("<item>", 1)[1])
    resp = get(
        runtime,
        "/api/feeds/custom.json",
        [("preset", "angelika-top-100"), ("genres", "romance"), ("download", "1")],
    )
    items = json.loads(resp.body)
    assert {i["title"] for i in items} == {"Before Sunrise [LB]", "Amélie [LB]"}
    assert resp.headers["Content-Disposition"].startswith('attachment; filename="cinefeedarr-custom-')


def test_explore_fragment(runtime):
    resp = get(
        runtime,
        "/api/explore",
        [
            ("genres", "Comedy"),
            ("genres", "Romance"),
            ("genre_mode", "all"),
            ("acclaimed", "false"),
            ("acclaimed", "true"),
            ("q", ""),
            ("page", "1"),
        ],
    )
    assert resp.status == 200 and resp.headers["Content-Type"].startswith("text/html")
    html = resp.body.decode()
    assert "Amélie" in html and "Parasite" not in html
    assert "/feeds/custom.rss?genres=Comedy%2CRomance" in html
    assert resp.headers["HX-Push-Url"].startswith("/explore/?genres=")
    assert "422" not in html
    bad = get(runtime, "/api/explore", [("min_rating", "eleven")]).body.decode()
    assert "notice error" in bad


def test_catalog_db_needs_token(runtime, built):
    assert get(runtime, "/api/internal/catalog-db").status == 404
    assert get(runtime, "/api/internal/catalog-db", headers={"X-Build-Token": "wrong"}).status == 404
    resp = get(runtime, "/api/internal/catalog-db", headers={"X-Build-Token": "build-secret"})
    assert resp.status == 200 and resp.headers["Cache-Control"] == "no-store"
    assert gzip.decompress(resp.body)[:16] == b"SQLite format 3\x00"
    no_token = Runtime.from_dir(built / "api", build_token="")
    assert get(no_token, "/api/internal/catalog-db", headers={"X-Build-Token": ""}).status == 404


# ------------------------------------------------------------------ preview


def test_preview_serves_site_and_function(built):
    server = make_server(built, port=0, build_token="build-secret")
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    try:
        with urllib.request.urlopen(base + "/") as r:
            assert b"CineFeedarr" in r.read()
        with urllib.request.urlopen(base + "/feeds/angelika-top-100.rss") as r:
            assert r.headers["Content-Type"].startswith("application/rss+xml")
            assert r.headers["Cache-Control"] == "public, max-age=3600"
        with urllib.request.urlopen(
            base + "/feeds/custom.json?genres=romance"
        ) as r:  # rewritten to the Function
            assert {i["title"] for i in json.loads(r.read())} == {"Before Sunrise [LB]", "Amélie [LB]"}
        with urllib.request.urlopen(base + "/api/v1/movies?limit=2") as r:
            assert len(json.loads(r.read())["movies"]) == 2
        with pytest.raises(urllib.error.HTTPError) as exc:
            opener.open(base + "/movies/1")
        assert exc.value.code == 301 and exc.value.headers["Location"] == "/movies/1/"
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(base + "/nope/")
        assert exc.value.code == 404 and b"Not found" in exc.value.read()
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(base + "/../api/catalog.db")
        assert exc.value.code == 404
    finally:
        server.shutdown()
        server.server_close()


# ------------------------------------------------------------------ fetch-db and deploy


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_db_replaces_local_database(built, settings_env, tmp_path, monkeypatch):
    gz = (built / "api/catalog.db.gz").read_bytes()
    target = tmp_path / "fetched" / "catalog.db"
    monkeypatch.setattr(settings_env, "database_url", f"sqlite:///{target}")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["token"] = request.headers.get("x-build-token")
        return httpx.Response(200, content=gz)

    assert fetch_db(settings_env, client=_client(handler)) == target
    assert seen == {"url": "https://live.cinefeedarr.test/api/internal/catalog-db", "token": "build-secret"}
    check_sqlite(target)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={}),
        httpx.Response(200, content=b"not gzip"),
        httpx.Response(200, content=gzip.compress(b"not a database at all, just text")),
    ],
)
def test_fetch_db_failures_keep_local_database(settings_env, tmp_path, monkeypatch, response):
    target = tmp_path / "keep.db"
    target.write_bytes(b"local")
    monkeypatch.setattr(settings_env, "database_url", f"sqlite:///{target}")
    with pytest.raises(FetchError):
        fetch_db(settings_env, client=_client(lambda r: response))
    assert target.read_bytes() == b"local"
    assert not list(tmp_path.glob("catalog-*.db"))


def test_fetch_db_needs_token(settings_env, monkeypatch):
    monkeypatch.setattr(settings_env, "build_token", "")
    with pytest.raises(FetchError, match="BUILD_TOKEN"):
        fetch_db(settings_env)


def test_deploy_dry_run(built, settings_env, capsys):
    (built / "api/python_packages").mkdir()
    assert deploy(settings_env, dry_run=True) == 0
    out = capsys.readouterr().out
    assert "static-web-apps-cli" in out and "--api-version 3.11" in out
    assert "build-secret" not in out


def test_deploy_refuses_bundle_without_packages(built, settings_env):
    with pytest.raises(BuildError, match="python_packages"):
        deploy(settings_env, dry_run=True)


# ------------------------------------------------------------------ TMDB-1


def test_stale_tmdb_data_is_cleared(catalog, settings_env):
    from sqlalchemy.orm import sessionmaker

    from cinefeedarr.sync import SyncPipeline

    m = catalog.get(Movie, 1)
    m.enriched_at = utcnow() - timedelta(days=200)
    catalog.commit()
    pipeline = SyncPipeline(
        sessionmaker(bind=db.get_engine(), expire_on_commit=False), None, None, settings_env
    )
    run = pipeline.run("refresh")
    assert run.status == "ok"
    catalog.expire_all()
    m = catalog.get(Movie, 1)
    assert m.enriched_at is None and m.tmdb_rating is None and m.poster_path is None and m.genres == []
    assert m.tmdb_id == 1 and m.imdb_id == "tt0000001" and m.title == "Before Sunrise [LB]"
