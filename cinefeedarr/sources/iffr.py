"""IFFR SourceAdapter: fixture or browser listings, same sync contract."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from cinefeedarr.iffr_listing_providers import FixtureProvider, ListingProvider
from cinefeedarr.research.iffr.iffr_poc import SECTIONS, parse_listing

from .base import MatchHint, SourceEntry


def canonical_url(url: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", ""))


class IFFRSource:
    name = "iffr"

    def __init__(
        self,
        pages: list[Path] | None = None,
        festival_year: int = 2025,
        festival_section: str = "tiger-competition",
        min_runtime: int = 70,
        *,
        provider: ListingProvider | None = None,
        festival_years: list[int] | None = None,
        festival_sections: list[str] | None = None,
        providers: dict[tuple[int, str], ListingProvider] | None = None,
    ):
        years = festival_years or [festival_year]
        sections = festival_sections or [festival_section]
        if not years or any(not 1972 <= year <= 2100 for year in years):
            raise ValueError("festival_years must contain valid years")
        if not sections or any(section not in SECTIONS for section in sections):
            raise ValueError(f"Unsupported IFFR section(s): {sections}")
        if min_runtime < 0:
            raise ValueError("min_runtime must be nonnegative")
        if provider is not None and (pages is not None or providers is not None):
            raise ValueError("Supply provider, providers, or pages, not multiple")
        if pages is not None and providers is not None:
            raise ValueError("Supply providers or pages, not both")
        if pages is not None and (len(years) != 1 or len(sections) != 1):
            raise ValueError("Multiple editions or sections require providers")
        self.pages = [Path(p) for p in pages] if pages is not None else []
        self.provider = (
            provider if provider is not None else (FixtureProvider(self.pages) if pages is not None else None)
        )
        self.providers = providers or {}
        self.festival_years = list(years)
        self.festival_sections = list(sections)
        self.festival_year = self.festival_years[0]
        self.festival_section = self.festival_sections[0]
        self.min_runtime = min_runtime

    def iter_entries(self, mode: str, known_ids: set[str]) -> Iterator[SourceEntry]:
        if mode not in ("full", "incremental"):
            raise ValueError("mode must be full or incremental")
        entries_by_url: dict[str, SourceEntry] = {}
        for year in self.festival_years:
            for section in self.festival_sections:
                provider = self.providers.get((year, section), self.provider)
                if provider is None:
                    raise ValueError(f"No IFFR provider configured for {year}/{section}")
                pages = provider.load(
                    year=year,
                    section=section,
                    min_runtime=self.min_runtime,
                )
                for page in pages:
                    films, report = parse_listing(
                        page.html,
                        year=year,
                        section_slug=section,
                        min_runtime=self.min_runtime,
                    )
                    if report["skipped"] or (not films and report["filtered"] == 0):
                        raise ValueError(f"Incomplete IFFR listing: {page.url}")
                    for film in films:
                        url = canonical_url(film.source_url)
                        entry = entries_by_url.get(url)
                        if entry is None:
                            entry = SourceEntry(
                                source=self.name,
                                external_id=url,
                                title=film.title,
                                year=film.release_year,
                                payload={
                                    "url": url,
                                    "source_url": url,
                                    "director": film.director or None,
                                    "country": film.country,
                                    "runtime_minutes": film.runtime_minutes,
                                    "original_title": film.original_title,
                                    "release_year": film.release_year,
                                    "synopsis": film.synopsis,
                                    "source_metadata": film.raw_metadata,
                                    "festival_year": year,
                                    "festival_years": [year],
                                    "festival_section": section,
                                    "festival_sections": [section],
                                    "source_collection": film.section,
                                    "source_collections": [film.section],
                                    "section": film.section,
                                    "premiere": film.premiere,
                                },
                            )
                            entries_by_url[url] = entry
                        else:
                            payload = entry.payload
                            if year not in payload["festival_years"]:
                                payload["festival_years"].append(year)
                            if section not in payload["festival_sections"]:
                                payload["festival_sections"].append(section)
                            if film.section not in payload["source_collections"]:
                                payload["source_collections"].append(film.section)
                            if entry.year is None and film.release_year is not None:
                                entry.year = film.release_year
                                payload["release_year"] = film.release_year
                            if payload.get("synopsis") is None and film.synopsis:
                                payload["synopsis"] = film.synopsis
                            if payload.get("original_title") is None and film.original_title:
                                payload["original_title"] = film.original_title
                            if payload.get("source_metadata") is None and film.raw_metadata:
                                payload["source_metadata"] = film.raw_metadata
        yield from entries_by_url.values()

    def match_hint(self, entry: SourceEntry) -> MatchHint:
        # No heuristic IDs are automatically approved.
        return MatchHint()
