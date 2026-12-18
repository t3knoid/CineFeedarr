"""Source adapter interface. New sources (other theaters, an Angelika site scraper) implement this."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class SourceEntry:
    """One film as a source lists it, before matching to TMDB."""

    source: str
    external_id: str  # stable id within the source (e.g. Letterboxd slug)
    title: str
    year: int | None
    payload: dict = field(default_factory=dict)
    is_current: bool = False


@dataclass
class MatchHint:
    """External ids a source can supply for a film, used for exact TMDB matching."""

    tmdb_id: int | None = None
    imdb_id: str | None = None
    rating: float | None = None  # source's own average rating, if any


class SourceAdapter(Protocol):
    name: str

    def iter_entries(self, mode: str, known_ids: set[str]) -> Iterator[SourceEntry]:
        """Yield entries. mode is "full" or "incremental"; incremental may stop early when
        it reaches entries already in known_ids."""
        ...

    def match_hint(self, entry: SourceEntry) -> MatchHint:
        """Return exact ids for an entry if the source can provide them (may do a network call)."""
        ...


ProgressCallback = Callable[[str], None]
