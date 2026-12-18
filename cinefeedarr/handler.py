"""The Function's request handling, shared by the Azure Function and `preview` (LOC-1).

Routes, all GET:
  /api/v1/movies              filterable, paged film list as open JSON (PUBLIC-2, TMDB-5)
  /api/feeds/custom.rss|json  custom Radarr feeds; /feeds/custom.* is rewritten here (FEED-4)
  /api/explore                Explore results as an HTML fragment for htmx (FLT-6)
  /api/internal/catalog-db    the gzipped database, for the next build only (DB-7)

The database is the read-only copy bundled with the Function, so every response is a pure function of
the request and the deploy.
"""

from __future__ import annotations

import hmac
import json
import math
import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from . import catalog
from .config import Settings
from .db import read_only_engine
from .feeds import render_rss, render_stevenlu_json
from .filters import LIST_FIELDS, FilterError
from .public import attribution, preset_membership, public_movie
from .render import feed_urls, make_env

DB_FILE = "catalog.db"
DB_GZIP_FILE = "catalog.db.gz"
SETTINGS_FILE = "settings.json"
BUILD_TOKEN_HEADER = "x-build-token"
EXPLORE_PAGE_SIZE = 48

FEED_MEDIA = {"rss": "application/rss+xml; charset=utf-8", "json": "application/json; charset=utf-8"}
CONTROL_PARAMS = frozenset({"download", "page", "preset"})
EXPLORE_FIELDS = (
    "date_from",
    "date_to",
    "last_years",
    "year_from",
    "year_to",
    "min_rating",
    "max_rating",
    "min_votes",
    "genres",
    "genre_mode",
    "exclude_genres",
    "language",
    "country",
    "foreign",
    "independent",
    "foreign_or_independent",
    "acclaimed",
    "q",
    "sort",
)
CORS = {"Access-Control-Allow-Origin": "*"}


@dataclass
class Response:
    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


def problem(status: int, title: str, detail: str | None = None) -> Response:
    """RFC 9457 problem details (PUBLIC-3)."""
    body: dict[str, Any] = {"type": "about:blank", "title": title, "status": status}
    if detail:
        body["detail"] = detail
    return Response(
        status,
        json.dumps(body).encode(),
        {"Content-Type": "application/problem+json", "Cache-Control": "no-store", **CORS},
    )


def _json(data: Any, *, cache: str = "public, max-age=3600") -> Response:
    return Response(
        200,
        json.dumps(data, ensure_ascii=False).encode(),
        {"Content-Type": "application/json; charset=utf-8", "Cache-Control": cache, **CORS},
    )


def _merge_query(query: Iterable[tuple[str, str]], keep: Iterable[str] | None = None) -> dict[str, str]:
    """Query pairs -> filter dict: list fields join repeats with commas, others keep the last value."""
    allowed = set(keep) if keep is not None else None
    out: dict[str, list[str]] = {}
    for key, value in query:
        value = value.strip()
        if allowed is not None and key not in allowed:
            continue
        if value == "" and allowed is not None:
            continue  # blank form fields
        out.setdefault(key, []).append(value)
    return {k: (",".join(v) if k in LIST_FIELDS else v[-1]) for k, v in out.items()}


class Runtime:
    def __init__(
        self, engine: Engine, settings: Settings, *, build_token: str = "", db_gzip: Path | None = None
    ):
        self.settings = settings
        self.sessions = sessionmaker(bind=engine, expire_on_commit=False)
        self.build_token = build_token
        self.db_gzip = db_gzip
        self.env = make_env(settings)

    @classmethod
    def from_dir(cls, api_dir: str | Path, *, build_token: str | None = None) -> Runtime:
        """Open the database and settings that `build` bundled into the Function's folder."""
        api_dir = Path(api_dir)
        data = json.loads((api_dir / SETTINGS_FILE).read_text(encoding="utf-8"))
        settings = Settings(**data)
        token = os.environ.get("BUILD_TOKEN", "") if build_token is None else build_token
        return cls(
            read_only_engine(api_dir / DB_FILE), settings, build_token=token, db_gzip=api_dir / DB_GZIP_FILE
        )

    # ------------------------------------------------------------------ dispatch

    def handle(
        self, method: str, path: str, query: Iterable[tuple[str, str]], headers: Mapping[str, str]
    ) -> Response:
        query = list(query)
        headers = {k.lower(): v for k, v in headers.items()}
        path = "/" + path.strip("/")
        if method not in ("GET", "HEAD"):
            return problem(405, "Method Not Allowed", "Only GET is supported.")
        try:
            if path == "/api/v1/movies":
                return self.movies(query)
            if path in ("/api/feeds/custom.rss", "/api/feeds/custom.json"):
                return self.custom_feed(path.rsplit(".", 1)[1], query)
            if path == "/api/explore":
                return self.explore(query)
            if path == "/api/internal/catalog-db":
                return self.catalog_db(headers)
        except FilterError as exc:
            return problem(422, "Invalid filter", str(exc))
        except catalog.NotFound as exc:
            return problem(404, "Not Found", str(exc))
        return problem(404, "Not Found", "No such endpoint. See https://cinefeedarr.app/data/")

    # ------------------------------------------------------------------ routes

    def _preset(self, session: Session, query: list[tuple[str, str]]):
        slug = next((v for k, v in reversed(query) if k == "preset"), None)
        return catalog.get_preset(session, slug) if slug else None

    def movies(self, query: list[tuple[str, str]]) -> Response:
        s = self.settings
        with self.sessions() as session:
            preset = self._preset(session, query)
            filters = {k: v for k, v in _merge_query(query).items() if k not in CONTROL_PARAMS}
            page = catalog.search(
                session,
                s,
                filters,
                preset=preset,
                default_acclaimed=False,
                max_limit=s.api_page_max,
                default_limit=s.api_page_default,
            )
            members = preset_membership(session, s)
            return _json(
                {
                    "total": page.total,
                    "limit": page.limit,
                    "offset": page.offset,
                    "preset": preset.slug if preset else None,
                    "filters": page.filters.explicit(),
                    "catalog_version": catalog.catalog_version(session),
                    "movies": [
                        public_movie(m, s.public_base_url, members.get(m.tmdb_id or 0, []))
                        for m in page.movies
                    ],
                    "attribution": attribution(),
                }
            )

    def custom_feed(self, fmt: str, query: list[tuple[str, str]]) -> Response:
        s = self.settings
        base = s.public_base_url.rstrip("/")
        with self.sessions() as session:
            preset = self._preset(session, query)
            filters = {k: v for k, v in _merge_query(query).items() if k not in CONTROL_PARAMS}
            page = catalog.search(
                session,
                s,
                filters,
                preset=preset,
                default_acclaimed=True,
                max_limit=s.feed_max,
                default_limit=s.feed_max,
            )
            version = catalog.catalog_version(session)
            if fmt == "rss":
                explicit = page.filters.explicit()
                described = ", ".join(f"{k}={v}" for k, v in explicit.items()) or "acclaimed defaults"
                kept = [(k, v) for k, v in query if k != "download"]
                body = render_rss(
                    page.movies,
                    title="CineFeedarr — " + (f"{preset.name} (filtered)" if preset else "custom list"),
                    link=f"{base}/explore/?{urlencode(kept)}",
                    description=f"Filters: {described}",
                    base_url=base,
                    built=datetime.fromisoformat(version) if version else None,
                )
            else:
                body = render_stevenlu_json(page.movies)
        headers = {"Content-Type": FEED_MEDIA[fmt], "Cache-Control": "public, max-age=3600", **CORS}
        if any(k == "download" and v.lower() in {"1", "true", "yes"} for k, v in query):
            headers["Content-Disposition"] = (
                f'attachment; filename="cinefeedarr-custom-{date.today().isoformat()}.{fmt}"'
            )
        return Response(200, body.encode(), headers)

    def explore(self, query: list[tuple[str, str]]) -> Response:
        s = self.settings
        filters = _merge_query(query, keep=EXPLORE_FIELDS)
        try:
            page_no = max(int(next((v for k, v in reversed(query) if k == "page"), "1") or 1), 1)
        except ValueError:
            page_no = 1
        page_qs = urlencode(filters)
        ctx: dict[str, Any] = {
            "query": filters,
            "result": None,
            "error": None,
            "page": page_no,
            "pages": 1,
            "page_qs": page_qs,
            "feeds": feed_urls(s.public_base_url, "custom", page_qs, build_date=date.today().isoformat()),
        }
        with self.sessions() as session:
            try:
                result = catalog.search(
                    session,
                    s,
                    {**filters, "offset": (page_no - 1) * EXPLORE_PAGE_SIZE, "limit": EXPLORE_PAGE_SIZE},
                    default_acclaimed=True,
                    max_limit=EXPLORE_PAGE_SIZE,
                    default_limit=EXPLORE_PAGE_SIZE,
                )
                ctx["result"] = result
                ctx["pages"] = max(1, math.ceil(result.total / EXPLORE_PAGE_SIZE))
            except FilterError as exc:
                ctx["error"] = str(exc)
            html = self.env.get_template("_results.html").render(**ctx)
        push = "/explore/" + (f"?{page_qs}" if page_qs else "")
        return Response(
            200,
            html.encode(),
            {
                "Content-Type": "text/html; charset=utf-8",
                "Cache-Control": "public, max-age=300",
                "HX-Push-Url": push,
            },
        )

    def catalog_db(self, headers: Mapping[str, str]) -> Response:
        supplied = headers.get(BUILD_TOKEN_HEADER, "")
        ok = bool(self.build_token) and hmac.compare_digest(supplied.encode(), self.build_token.encode())
        if not ok or self.db_gzip is None or not self.db_gzip.exists():
            # Same answer as an unknown path, so the endpoint can't be probed.
            return problem(404, "Not Found", "No such endpoint. See https://cinefeedarr.app/data/")
        return Response(
            200,
            self.db_gzip.read_bytes(),
            {"Content-Type": "application/gzip", "Cache-Control": "no-store"},
        )
