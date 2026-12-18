"""Jinja2 environment shared by the static build and the Function's Explore fragments."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from . import __version__
from .config import Settings
from .public import TMDB_NOTICE

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = PACKAGE_DIR / "templates"
STATIC_DIR = PACKAGE_DIR / "static"
TMDB_LOGO = "tmdb-logo.svg"


def make_env(settings: Settings, *, build_date: date | None = None) -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html"]),
        trim_blocks=False,
        lstrip_blocks=False,
    )
    env.globals.update(
        settings=settings,
        base_url=settings.public_base_url.rstrip("/"),
        version=__version__,
        build_date=(build_date or date.today()).isoformat(),
        tmdb_notice=TMDB_NOTICE,
        # The approved TMDB logo, if one has been added to static/ (see the usage guide).
        tmdb_logo=f"/static/{TMDB_LOGO}" if (STATIC_DIR / TMDB_LOGO).exists() else None,
    )
    return env


def feed_urls(base_url: str, name: str, query_string: str = "", *, build_date: str) -> dict[str, Any]:
    """Feed links for a preset (static files) or a custom filter (served by the Function)."""
    base = base_url.rstrip("/")
    qs = f"?{query_string}" if query_string else ""
    dl_sep = "&" if query_string else "?"
    return {
        "rss": f"{base}/feeds/{name}.rss{qs}",
        "json": f"{base}/feeds/{name}.json{qs}",
        # Preset files download as-is; custom feeds ask the Function for an attachment.
        "download_rss": f"/feeds/{name}.rss{qs}" + (f"{dl_sep}download=1" if name == "custom" else ""),
        "download_json": f"/feeds/{name}.json{qs}" + (f"{dl_sep}download=1" if name == "custom" else ""),
        "file_rss": f"cinefeedarr-{name}-{build_date}.rss",
        "file_json": f"cinefeedarr-{name}-{build_date}.json",
    }
