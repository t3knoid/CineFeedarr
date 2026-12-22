"""IFFR SourceAdapter: fixture or permission-gated HTTP listings, same sync contract."""
from __future__ import annotations
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from collections.abc import Iterator
from .base import SourceEntry, MatchHint
from cinefeedarr.research.iffr.iffr_poc import parse_listing, SECTIONS
from cinefeedarr.iffr_listing_providers import FixtureProvider, ListingProvider


def canonical_url(url: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip('/'), '', ''))


class IFFRSource:
    name = 'iffr'

    def __init__(self, pages: list[Path] | None = None, festival_year: int = 2025,
                 festival_section: str = 'tiger-competition', min_runtime: int = 70,
                 *, provider: ListingProvider | None = None):
        if festival_section not in SECTIONS:
            raise ValueError(f'Unsupported IFFR section: {festival_section}')
        if min_runtime < 0:
            raise ValueError('min_runtime must be nonnegative')
        if provider is not None and pages is not None:
            raise ValueError('Supply provider or pages, not both')
        self.pages = [Path(p) for p in pages] if pages is not None else []
        self.provider = provider if provider is not None else FixtureProvider(self.pages)
        self.festival_year = festival_year
        self.festival_section = festival_section
        self.min_runtime = min_runtime

    def iter_entries(self, mode: str, known_ids: set[str]) -> Iterator[SourceEntry]:
        if mode not in ('full', 'incremental'):
            raise ValueError('mode must be full or incremental')
        # Fully stage and validate every page before yielding a single record.
        pages = self.provider.load(year=self.festival_year, section=self.festival_section,
                                   min_runtime=self.min_runtime)
        seen: set[str] = set()
        entries: list[SourceEntry] = []
        for page in pages:
            films, report = parse_listing(page.html, year=self.festival_year,
                                          section_slug=self.festival_section,
                                          min_runtime=self.min_runtime)
            if report['skipped'] or not films:
                raise ValueError(f'Incomplete IFFR listing: {page.url}')
            for film in films:
                url = canonical_url(film.source_url)
                if url in seen:
                    continue
                seen.add(url)
                entries.append(SourceEntry(
                    source=self.name, external_id=url, title=film.title,
                    year=film.release_year,
                    payload={'url': url, 'director': film.director or None,
                             'country': film.country, 'runtime_minutes': film.runtime_minutes,
                             'festival_year': film.festival_year,
                             'festival_section': self.festival_section,
                             'section': film.section, 'premiere': film.premiere},
                ))
        yield from entries

    def match_hint(self, entry: SourceEntry) -> MatchHint:
        # No heuristic IDs are automatically approved.
        return MatchHint()
