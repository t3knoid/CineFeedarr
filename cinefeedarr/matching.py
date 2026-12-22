"""Reusable TMDB candidate discovery and metadata-aware scoring."""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import MatchCandidate as MatchCandidateRow
from .sources.base import SourceEntry
from .tmdb import TMDBMovie


class TMDBCandidateClient(Protocol):
    def search_candidates(self, title: str, year: int | None, limit: int = 5) -> list[int]: ...

    def movie(self, tmdb_id: int) -> TMDBMovie: ...


@dataclass(frozen=True)
class MatchCandidate:
    tmdb_id: int
    title: str
    year: int | None
    score: float
    reasons: tuple[str, ...]


CONFIDENT_SCORE = 9.0
CONFIDENT_MARGIN = 1.5


def _normalized(value: str | None) -> str:
    return " ".join((value or "").casefold().split())


def _title_similarity(source: str, candidate: str) -> float:
    if not source or not candidate:
        return 0.0
    return SequenceMatcher(None, _normalized(source), _normalized(candidate)).ratio()


def score_candidate(entry: SourceEntry, details: TMDBMovie) -> MatchCandidate:
    """Score a TMDB candidate using normalized source metadata."""
    reasons: list[str] = []
    score = 0.0
    source_title = _normalized(entry.title)
    candidate_title = _normalized(details.title)
    original_title = _normalized(details.original_title)
    if source_title and source_title == candidate_title:
        score += 4.0
        reasons.append("title")
    elif source_title and source_title == original_title:
        score += 3.5
        reasons.append("original_title")
    elif source_title:
        similarity = _title_similarity(entry.title, details.title)
        if similarity >= 0.8:
            score += similarity * 3.0
            reasons.append("title_similarity")

    candidate_year = details.year
    source_year = entry.year
    if source_year is None:
        festival_year = entry.payload.get("festival_year")
        if isinstance(festival_year, int):
            source_year = festival_year
    if source_year is not None and candidate_year is not None:
        if source_year == candidate_year:
            score += 2.0
            reasons.append("year")
        elif abs(source_year - candidate_year) <= 1:
            score += 1.0
            reasons.append("year_proximity")

    source_director = _normalized(entry.payload.get("director"))
    candidate_directors = {_normalized(name) for name in details.directors}
    if source_director and source_director in candidate_directors:
        score += 2.0
        reasons.append("director")

    source_runtime = entry.payload.get("runtime_minutes")
    if isinstance(source_runtime, int) and details.runtime is not None:
        difference = abs(source_runtime - details.runtime)
        if difference <= 5:
            score += 1.5
            reasons.append("runtime")
        elif difference <= 10:
            score += 1.0
            reasons.append("runtime_proximity")

    source_country = _normalized(entry.payload.get("country"))
    candidate_countries = {_normalized(name) for name in details.production_country_names} | {
        _normalized(code) for code in details.origin_countries
    }
    if source_country and source_country in candidate_countries:
        score += 1.5
        reasons.append("country")

    return MatchCandidate(
        tmdb_id=details.tmdb_id,
        title=details.title,
        year=candidate_year,
        score=round(score, 3),
        reasons=tuple(reasons),
    )


class TMDBMatchingService:
    """Discover and score candidates without approving them."""

    def __init__(self, client: TMDBCandidateClient):
        self.client = client

    def discover(self, entry: SourceEntry, limit: int = 5) -> list[MatchCandidate]:
        ids = self.client.search_candidates(entry.title, entry.year, limit=limit)
        candidates = [score_candidate(entry, self.client.movie(tmdb_id)) for tmdb_id in ids]
        return sorted(candidates, key=lambda item: (-item.score, item.tmdb_id))

    def confident_candidate(
        self,
        candidates: list[MatchCandidate],
    ) -> MatchCandidate | None:
        """Return only a strong, uniquely separated candidate."""
        if not candidates or candidates[0].score < CONFIDENT_SCORE:
            return None
        if len(candidates) > 1 and candidates[0].score - candidates[1].score < CONFIDENT_MARGIN:
            return None
        return candidates[0]


def persist_candidates(
    session: Session,
    entry: SourceEntry,
    candidates: list[MatchCandidate],
) -> None:
    """Replace review candidates for one source record without approving them."""
    existing = session.scalars(
        select(MatchCandidateRow).where(
            MatchCandidateRow.source == entry.source,
            MatchCandidateRow.external_id == entry.external_id,
        )
    ).all()
    by_tmdb_id = {row.tmdb_id: row for row in existing}
    wanted = {candidate.tmdb_id: candidate for candidate in candidates}
    for row in existing:
        if row.tmdb_id not in wanted:
            session.delete(row)
    for tmdb_id, candidate in wanted.items():
        row = by_tmdb_id.get(tmdb_id)
        if row is None:
            row = MatchCandidateRow(
                source=entry.source,
                external_id=entry.external_id,
                tmdb_id=tmdb_id,
            )
            session.add(row)
        row.score = candidate.score
        row.title = candidate.title
        row.year = candidate.year
        row.reasons = list(candidate.reasons)
    session.flush()
