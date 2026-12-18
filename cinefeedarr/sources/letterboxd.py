"""Letterboxd list scraper for "Angelika Film Center NY openings" (curated by rundmc).

List pages: 100 posters per page at <list>/page/N/. Each poster is a
`div.react-component[data-component-class=LazyPoster]` carrying data-item-name="Title (Year)",
data-item-slug and data-postered-identifier ({"uid": "film:<id>"}). Film pages carry the TMDB id
on <body data-tmdb-id data-tmdb-type> and an IMDb link.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .base import MatchHint, SourceEntry
from .http import PoliteClient

log = logging.getLogger(__name__)

SOURCE = "letterboxd"
BASE = "https://letterboxd.com"
_TITLE_YEAR = re.compile(r"^(?P<title>.*?)\s*\((?P<year>\d{4})\)\s*$")
_IMDB = re.compile(r"imdb\.com/title/(tt\d+)")
_RATING = re.compile(r"([\d.]+) out of 5")


@dataclass
class ListPage:
    entries: list[SourceEntry]
    next_url: str | None
    last_page: int = 1


def split_title_year(name: str) -> tuple[str, int | None]:
    m = _TITLE_YEAR.match(name.strip())
    if m:
        return m.group("title"), int(m.group("year"))
    return name.strip(), None


def parse_list_page(html: str, page_url: str) -> ListPage:
    soup = BeautifulSoup(html, "html.parser")
    entries: list[SourceEntry] = []
    for node in soup.select("[data-item-slug]"):
        slug = node.get("data-item-slug")
        if not slug or not isinstance(slug, str):
            continue
        name = node.get("data-item-full-display-name") or node.get("data-item-name") or slug
        title, year = split_title_year(str(name))
        lb_id: int | None = None
        ident = node.get("data-postered-identifier")
        if isinstance(ident, str):
            try:
                uid = json.loads(ident).get("uid", "")
                if uid.startswith("film:"):
                    lb_id = int(uid.split(":", 1)[1])
            except (ValueError, AttributeError):
                pass
        link = node.get("data-item-link") or f"/film/{slug}/"
        entries.append(
            SourceEntry(
                source=SOURCE,
                external_id=slug,
                title=title,
                year=year,
                payload={"letterboxd_id": lb_id, "url": urljoin(BASE, str(link))},
            )
        )
    nxt = soup.select_one("a.next")
    next_url = urljoin(page_url, str(nxt["href"])) if nxt and nxt.get("href") else None
    numbers = [
        int(a.get_text(strip=True))
        for a in soup.select(".paginate-page a")
        if a.get_text(strip=True).isdigit()
    ]
    return ListPage(entries=entries, next_url=next_url, last_page=max(numbers, default=1))


def parse_film_page(html: str) -> MatchHint:
    soup = BeautifulSoup(html, "html.parser")
    hint = MatchHint()
    body = soup.find("body")
    if body is not None:
        tmdb_type = body.get("data-tmdb-type")
        tmdb_id = body.get("data-tmdb-id")
        if tmdb_type == "movie" and isinstance(tmdb_id, str) and tmdb_id.isdigit():
            hint.tmdb_id = int(tmdb_id)
    m = _IMDB.search(html)
    if m:
        hint.imdb_id = m.group(1)
    meta = soup.find("meta", attrs={"name": "twitter:data2"})
    if meta is not None:
        rm = _RATING.search(str(meta.get("content", "")))
        if rm:
            hint.rating = float(rm.group(1))
    return hint


class LetterboxdListSource:
    name = SOURCE

    def __init__(self, list_url: str, client: PoliteClient):
        self.list_url = list_url.rstrip("/") + "/"
        self.client = client

    def _fetch_page(self, url: str) -> ListPage:
        resp = self.client.get(url)
        resp.raise_for_status()
        return parse_list_page(resp.text, url)

    def iter_entries(self, mode: str, known_ids: set[str]) -> Iterator[SourceEntry]:
        """full: every page in list order. incremental: the curator appends new films at the end of the
        list, so walk back from the last page and stop at the first page with nothing new.

        (The list's sorted views, e.g. /by/added/, sit behind a Cloudflare challenge for automated
        clients, so only the default list order is used.)"""
        first = self._fetch_page(self.list_url)
        if mode != "incremental":
            yield from self._walk_forward(first)
            return
        page_no = first.last_page
        while page_no >= 1:
            page = first if page_no == 1 else self._fetch_page(f"{self.list_url}page/{page_no}/")
            log.info("letterboxd page %s (incremental): %s entries", page_no, len(page.entries))
            new = [e for e in page.entries if e.external_id not in known_ids]
            yield from page.entries
            if not new:
                break
            page_no -= 1

    def _walk_forward(self, first: ListPage) -> Iterator[SourceEntry]:
        page: ListPage | None = first
        page_no = 1
        while page is not None:
            log.info("letterboxd page %s: %s entries", page_no, len(page.entries))
            yield from page.entries
            if not page.next_url:
                break
            page_no += 1
            page = self._fetch_page(page.next_url)

    def match_hint(self, entry: SourceEntry) -> MatchHint:
        url = entry.payload.get("url") or f"{BASE}/film/{entry.external_id}/"
        resp = self.client.get(url)
        if resp.status_code == 404:
            return MatchHint()
        resp.raise_for_status()
        return parse_film_page(resp.text)
