"""`build`: render the static site and bundle the Function into dist/.

dist/site/  public files: pages, feeds, /data/v1 JSON, static assets, staticwebapp.config.json
dist/api/   the Function: entry point, the cinefeedarr package, the read-only database (DB-6),
            settings.json and the Function's Python packages (python_packages/). Never served as
            static files (TMDB-4).

The build renders into a temporary folder and swaps it in at the end, so a failed build leaves the
previous dist/ untouched.
"""

from __future__ import annotations

import gzip
import json
import logging
import math
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalog
from .collection_feeds import movies_for_collection
from .config import Settings
from .feeds import render_rss, render_stevenlu_json
from .filters import SORT_FIELDS
from .handler import DB_FILE, DB_GZIP_FILE, SETTINGS_FILE
from .models import Genre, Movie
from .presets import (
    COLLECTION_FEEDS,
    COLLECTION_GROUPS,
    COLLECTIONS,
    OTHER_GROUP,
    OTHER_GROUP_NAME,
    list_presets,
    preset_collection,
)
from .public import attribution, preset_info, public_movie
from .render import PACKAGE_DIR, STATIC_DIR, feed_urls, make_env
from .static_collection_feeds import write_collection_feeds

log = logging.getLogger(__name__)

FEED_CACHE = "public, max-age=3600"
SAMPLE_SIZE = 6
# Films per collection page. A collection larger than this is split into /presets/<slug>/ (page 1,
# the stable URL) and /presets/<slug>/page/<n>/; the feeds always hold every film.
COLLECTION_PAGE_SIZE = 120
# Package parts the Function doesn't need.
FUNCTION_EXCLUDE = ("static", "migrations", "function", "sources", "__pycache__")
# Where the Function's third-party packages go; catalog_api/__init__.py puts it on sys.path.
FUNCTION_PACKAGES_DIR = "python_packages"
# The Static Web Apps managed Function runs Python 3.11 on 64-bit Linux (HOST-7).
FUNCTION_PLATFORM = "manylinux2014_x86_64"
FUNCTION_PYTHON = "3.11"


class BuildError(RuntimeError):
    pass


@dataclass
class BuildReport:
    out_dir: Path
    pages: int
    movies: int
    presets: int
    db_bytes: int


def swa_config() -> dict[str, Any]:
    """staticwebapp.config.json (HOST-2): routes, rewrites, content types, cache headers, 404 page."""
    open_data = {"Cache-Control": FEED_CACHE, "Access-Control-Allow-Origin": "*"}
    return {
        "platform": {"apiRuntime": "python:3.11"},
        "trailingSlash": "auto",
        "routes": [
            {"route": "/feeds/custom.rss", "rewrite": "/api/feeds/custom.rss"},
            {"route": "/feeds/custom.json", "rewrite": "/api/feeds/custom.json"},
            {"route": "/feeds/*", "headers": open_data},
            {"route": "/data/v1/*", "headers": open_data},
            {"route": "/static/*", "headers": {"Cache-Control": "public, max-age=86400"}},
        ],
        "mimeTypes": {".rss": "application/rss+xml", ".json": "application/json"},
        "responseOverrides": {"404": {"rewrite": "/404.html"}},
        "globalHeaders": {
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "strict-origin-when-cross-origin",
        },
    }


def sqlite_path(url: str) -> Path:
    if not url.startswith("sqlite:///") or ":memory:" in url:
        raise BuildError(f"build needs a SQLite file database, not {url!r}")
    return Path(url.removeprefix("sqlite:///"))


def check_sqlite(path: Path) -> None:
    """Valid SQLite file with the catalog tables that passes an integrity check (DB-5, DB-6)."""
    with open(path, "rb") as fh:
        if fh.read(16) != b"SQLite format 3\x00":
            raise BuildError(f"{path} is not a SQLite database")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise BuildError(f"{path} failed its integrity check: {result}")
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        missing = {"movies", "presets", "engagements", "alembic_version"} - tables
        if missing:
            raise BuildError(f"{path} is missing tables: {', '.join(sorted(missing))}")
    finally:
        conn.close()


def bundle_database(source: Path, api_dir: Path) -> int:
    """Clean single-file copy for the Function (rollback journal, no WAL), plus a gzipped copy that
    /api/internal/catalog-db hands to the next build."""
    target = api_dir / DB_FILE
    src = sqlite3.connect(str(source))
    try:
        src.execute("VACUUM INTO ?", (str(target),))
    finally:
        src.close()
    conn = sqlite3.connect(str(target))
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
    finally:
        conn.close()
    check_sqlite(target)
    with open(target, "rb") as fin, gzip.open(api_dir / DB_GZIP_FILE, "wb", compresslevel=9) as fout:
        shutil.copyfileobj(fin, fout)
    return target.stat().st_size


def copy_function(api_dir: Path, settings: Settings) -> None:
    shutil.copytree(
        PACKAGE_DIR / "function", api_dir, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(
        PACKAGE_DIR,
        api_dir / "cinefeedarr",
        ignore=lambda d, names: (
            [n for n in names if n in FUNCTION_EXCLUDE or n.endswith(".pyc")]
            if Path(d) == PACKAGE_DIR
            else [n for n in names if n == "__pycache__" or n.endswith(".pyc")]
        ),
    )
    data = {name: getattr(settings, name) for name in Settings.FUNCTION_FIELDS}
    (api_dir / SETTINGS_FILE).write_text(json.dumps(data, indent=2), encoding="utf-8")


def function_packages_command(api_dir: Path) -> list[str]:
    """pip command that installs the Function's requirements as Linux wheels for its Python version,
    whatever machine the build runs on."""
    return [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--requirement",
        str(api_dir / "requirements.txt"),
        "--target",
        str(api_dir / FUNCTION_PACKAGES_DIR),
        "--platform",
        FUNCTION_PLATFORM,
        "--implementation",
        "cp",
        "--python-version",
        FUNCTION_PYTHON,
        "--only-binary=:all:",
        "--no-compile",
        "--disable-pip-version-check",
        "--quiet",
    ]


def install_function_packages(api_dir: Path) -> None:
    """Bundle the Function's packages into dist/api. `deploy` uploads dist/api as a finished app and
    Static Web Apps doesn't install requirements.txt for it, so without this the Function can't
    import its dependencies and every /api route fails."""
    result = subprocess.run(function_packages_command(api_dir), capture_output=True, text=True, check=False)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()[-2000:]
        raise BuildError(f"installing the Function's packages failed:\n{detail}")


class SiteWriter:
    def __init__(self, root: Path):
        self.root = root
        self.pages = 0

    def write(self, rel: str, content: str | bytes) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8", newline="\n")
        if rel.endswith(".html"):
            self.pages += 1

    def json(self, rel: str, data: Any) -> None:
        self.write(rel, json.dumps(data, ensure_ascii=False, indent=1) + "\n")


def _all(session: Session, settings: Settings, preset) -> catalog.ResultPage:
    return catalog.search(
        session, settings, {}, preset=preset, default_acclaimed=True, max_limit=100_000, default_limit=100_000
    )


def collection_page_path(slug: str, page: int) -> str:
    """Site-relative URL of one page of a collection; page 1 keeps the collection's stable URL."""
    return f"/presets/{slug}/" if page <= 1 else f"/presets/{slug}/page/{page}/"


def group_cards(
    collection_cards: list[dict[str, Any]], preset_cards: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Home-page groups from COLLECTION_GROUPS: each holds its collection cards (by `position`) and
    its preset cards (in preset order). Groups without cards are left out; cards naming no known
    group go to a trailing fallback group, so nothing silently disappears."""
    groups: dict[str, dict[str, Any]] = {
        gid: {
            "id": gid,
            "name": g["name"],
            "position": g.get("position", 0),
            "collections": [],
            "presets": [],
        }
        for gid, g in COLLECTION_GROUPS.items()
    }
    preset_groups = {
        g["preset_collection"]: gid for gid, g in COLLECTION_GROUPS.items() if g.get("preset_collection")
    }

    def bucket(gid: str | None) -> dict[str, Any]:
        if gid in groups:
            return groups[gid]
        return groups.setdefault(
            OTHER_GROUP,
            {
                "id": OTHER_GROUP,
                "name": OTHER_GROUP_NAME,
                "position": math.inf,
                "collections": [],
                "presets": [],
            },
        )

    for card in collection_cards:
        bucket(card["group"])["collections"].append(card)
    for card in preset_cards:
        bucket(preset_groups.get(preset_collection(card["preset"].slug) or ""))["presets"].append(card)
    for g in groups.values():
        g["collections"].sort(key=lambda c: (c["position"], c["slug"]))
    ordered = sorted(groups.values(), key=lambda g: (g["position"], g["id"]))
    return [g for g in ordered if g["collections"] or g["presets"]]


def render_site(
    session: Session, settings: Settings, site: Path, *, allow_empty: bool = False
) -> tuple[int, int, int]:
    today = date.today()
    build_date = today.isoformat()
    base = settings.public_base_url.rstrip("/")
    env = make_env(settings, build_date=today)
    out = SiteWriter(site)

    status = catalog.status(session)
    if status["movies_listed"] == 0 and not allow_empty:
        raise BuildError("the catalog has no listed films; run `sync` first (or pass --allow-empty)")
    version = status["catalog_version"]
    built = datetime.fromisoformat(version) if version else None

    presets = list_presets(session)
    lists = {p.slug: _all(session, settings, p) for p in presets}
    members: dict[int, list[str]] = {}
    for slug, page in lists.items():
        for m in page.movies:
            members.setdefault(m.tmdb_id or 0, []).append(slug)

    def page(template: str, rel: str, **ctx: Any) -> None:
        out.write(rel, env.get_template(template).render(**ctx))

    # Home
    cards = [
        {
            "preset": p,
            "total": lists[p.slug].total,
            "sample": lists[p.slug].movies[:SAMPLE_SIZE],
            "feeds": feed_urls(base, p.slug, build_date=build_date),
        }
        for p in presets
    ]
    collection_feed_cards = []
    for slug, data in COLLECTION_FEEDS.items():
        if not data.get("page", True):
            continue  # feed files only (see write_collection_feeds below)
        movies = movies_for_collection(session, slug)
        feeds = feed_urls(base, slug, build_date=build_date)
        collection_feed_cards.append(
            {
                "slug": slug,
                "name": data["name"],
                "description": data["description"],
                "source_url": data["source_url"],
                "group": data.get("group"),
                "position": data.get("position", 0),
                "total": len(movies),
                "sample": movies[:SAMPLE_SIZE],
                "page_url": collection_page_path(slug, 1),
                "feeds": feeds,
            }
        )
        pages = max(1, math.ceil(len(movies) / COLLECTION_PAGE_SIZE))
        for number in range(1, pages + 1):
            start = (number - 1) * COLLECTION_PAGE_SIZE
            page(
                "collection.html",
                collection_page_path(slug, number).lstrip("/") + "index.html",
                collection={**data, "slug": slug},
                movies=movies[start : start + COLLECTION_PAGE_SIZE],
                total=len(movies),
                first=start + 1,
                page_number=number,
                pages=pages,
                prev_url=collection_page_path(slug, number - 1) if number > 1 else None,
                next_url=collection_page_path(slug, number + 1) if number < pages else None,
                feeds=feeds,
            )
    page(
        "index.html",
        "index.html",
        groups=group_cards(collection_feed_cards, cards),
        cards=cards,
        status=status,
    )

    # Presets, their feeds and their JSON
    preset_infos = []
    for p in presets:
        result = lists[p.slug]
        page(
            "preset.html",
            f"presets/{p.slug}/index.html",
            preset=p,
            result=result,
            feeds=feed_urls(base, p.slug, build_date=build_date),
        )
        out.write(
            f"feeds/{p.slug}.rss",
            render_rss(
                result.movies,
                title=f"CineFeedarr — {p.name}",
                link=f"{base}/presets/{p.slug}/",
                description=p.description,
                base_url=base,
                built=built,
            ),
        )
        out.write(f"feeds/{p.slug}.json", render_stevenlu_json(result.movies))
        info = preset_info(p, base, result.total)
        preset_infos.append(info)
        out.json(
            f"data/v1/presets/{p.slug}.json",
            {
                **info,
                "generated_at": _now(),
                "movies": [public_movie(m, base, members.get(m.tmdb_id or 0, [])) for m in result.movies],
                "attribution": attribution(),
            },
        )

    # Collection feeds (every COLLECTION_FEEDS entry), written into the temporary site so a
    # failure here leaves the previous dist/ untouched.
    write_collection_feeds(session, site, base)

    # Film pages and movies.json
    movies = list(
        session.scalars(
            select(Movie).where(Movie.id.in_(catalog.visible_movies())).order_by(Movie.title, Movie.id)
        )
    )
    for m in movies:
        page("movie.html", f"movies/{m.tmdb_id}/index.html", movie=m)
    out.json(
        "data/v1/movies.json",
        {
            "generated_at": _now(),
            "catalog_version": version,
            "count": len(movies),
            "movies": [public_movie(m, base, members.get(m.tmdb_id or 0, [])) for m in movies],
            "attribution": attribution(),
        },
    )

    # Other open data
    out.json(
        "data/v1/presets.json",
        {
            "generated_at": _now(),
            "collections": [{"id": cid, **c} for cid, c in COLLECTIONS.items()],
            "presets": preset_infos,
            "attribution": attribution(),
        },
    )
    genre_names = sorted({g["name"] for g in catalog.genre_counts(session)})
    if not genre_names:
        genre_names = sorted(session.scalars(select(Genre.name)))
    out.json("data/v1/genres.json", {"genres": genre_names, "attribution": attribution()})
    out.json(
        "data/v1/status.json",
        {**status, "built_at": _now(), "attribution": attribution()},
    )

    # Remaining pages
    page(
        "explore.html",
        "explore/index.html",
        genres=catalog.genre_counts(session),
        sort_fields=SORT_FIELDS,
        query={},
    )
    page(
        "data.html",
        "data/index.html",
        presets=presets,
        collection_feeds=collection_feed_cards,
    )
    page("about.html", "about/index.html", status=status)
    page("404.html", "404.html")

    shutil.copytree(STATIC_DIR, site / "static", dirs_exist_ok=True)
    out.json("staticwebapp.config.json", swa_config())
    return out.pages, len(movies), len(presets)


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def build(
    session: Session, settings: Settings, *, allow_empty: bool = False, install_packages: bool = True
) -> BuildReport:
    """install_packages=False leaves out the Function's packages: enough for `preview`, which runs
    the Function's code in-process, but not for `deploy`."""
    out_dir = Path(settings.dist_dir)
    tmp = out_dir.with_name(out_dir.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    site, api = tmp / "site", tmp / "api"
    site.mkdir(parents=True)
    api.mkdir(parents=True)
    try:
        pages, movies, presets = render_site(session, settings, site, allow_empty=allow_empty)
        copy_function(api, settings)
        if install_packages:
            install_function_packages(api)
        session.close()  # release the database before copying it
        db_bytes = bundle_database(sqlite_path(settings.database_url), api)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    if out_dir.exists():
        shutil.rmtree(out_dir)
    tmp.rename(out_dir)
    return BuildReport(out_dir=out_dir, pages=pages, movies=movies, presets=presets, db_bytes=db_bytes)
