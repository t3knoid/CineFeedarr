"""Minimal TMDB v3 client."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

import httpx

from .sources.http import PoliteClient

log = logging.getLogger(__name__)

API = "https://api.themoviedb.org/3"


class TMDBError(RuntimeError):
    pass


class TMDBNotFound(TMDBError):
    """TMDB answered 404: the id doesn't exist (any more)."""


@dataclass
class TMDBMovie:
    tmdb_id: int
    imdb_id: str | None
    title: str
    original_title: str | None
    release_date: date | None
    us_release_date: date | None
    original_language: str | None
    origin_countries: list[str]
    production_companies: list[str]
    keywords: list[str]
    genres: list[tuple[int, str]]
    runtime: int | None
    overview: str | None
    poster_path: str | None
    vote_average: float | None
    vote_count: int | None
    popularity: float | None
    raw: dict = field(default_factory=dict, repr=False)
    directors: list[str] = field(default_factory=list)
    production_country_names: list[str] = field(default_factory=list)

    @property
    def year(self) -> int | None:
        return self.release_date.year if self.release_date else None


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def us_theatrical_date(release_dates: dict) -> date | None:
    """Earliest US limited (2) or theatrical (3) release; Angelika runs are often limited releases."""
    best: date | None = None
    for country in release_dates.get("results", []):
        if country.get("iso_3166_1") != "US":
            continue
        for rd in country.get("release_dates", []):
            if rd.get("type") in (2, 3):
                d = _parse_date(rd.get("release_date"))
                if d and (best is None or d < best):
                    best = d
    return best


def parse_movie(data: dict) -> TMDBMovie:
    countries = data.get("origin_country") or [c["iso_3166_1"] for c in data.get("production_countries", [])]
    kw = data.get("keywords", {}) or {}
    credits = data.get("credits") or {}
    production_countries = data.get("production_countries") or []
    return TMDBMovie(
        tmdb_id=int(data["id"]),
        imdb_id=data.get("imdb_id") or (data.get("external_ids") or {}).get("imdb_id") or None,
        title=data.get("title") or data.get("original_title") or "",
        original_title=data.get("original_title"),
        release_date=_parse_date(data.get("release_date")),
        us_release_date=us_theatrical_date(data.get("release_dates") or {}),
        original_language=data.get("original_language"),
        origin_countries=list(countries),
        production_companies=[c["name"] for c in data.get("production_companies", []) if c.get("name")],
        keywords=[k["name"] for k in kw.get("keywords", []) if k.get("name")],
        genres=[(int(g["id"]), g["name"]) for g in data.get("genres", [])],
        runtime=data.get("runtime") or None,
        overview=data.get("overview") or None,
        poster_path=data.get("poster_path"),
        vote_average=data.get("vote_average"),
        vote_count=data.get("vote_count"),
        popularity=data.get("popularity"),
        raw=data,
        directors=[
            person["name"]
            for person in credits.get("crew") or []
            if person.get("job") == "Director" and person.get("name")
        ],
        production_country_names=[country["name"] for country in production_countries if country.get("name")],
    )


class TMDBClient:
    def __init__(
        self, api_key: str, user_agent: str, delay: float = 0.05, client: httpx.Client | None = None
    ):
        if not api_key:
            raise TMDBError("TMDB_API_KEY is not set")
        headers = {"User-Agent": user_agent, "Accept": "application/json"}
        self._params: dict[str, str] = {}
        if api_key.startswith("eyJ"):  # v4 read access token
            headers["Authorization"] = f"Bearer {api_key}"
        else:
            self._params["api_key"] = api_key
        http = client or httpx.Client(headers=headers, timeout=30.0)
        if client is not None:
            http.headers.update(headers)
        self.http = PoliteClient(user_agent, delay, client=http)

    def _get(self, path: str, **params) -> dict:
        resp = self.http.get(f"{API}{path}", params={**self._params, **params})
        if resp.status_code == 404:
            raise TMDBNotFound(f"not found: {path}")
        if resp.status_code == 401:
            raise TMDBError("TMDB rejected the API key (401)")
        resp.raise_for_status()
        return resp.json()

    def movie(self, tmdb_id: int) -> TMDBMovie:
        data = self._get(
            f"/movie/{tmdb_id}",
            append_to_response="external_ids,keywords,release_dates,credits",
            language="en-US",
        )
        return parse_movie(data)

    def find_by_imdb(self, imdb_id: str) -> int | None:
        data = self._get(f"/find/{imdb_id}", external_source="imdb_id")
        results = data.get("movie_results") or []
        return int(results[0]["id"]) if results else None

    def search(self, title: str, year: int | None) -> int | None:
        """Best search match: exact year first, then +/- 1 year, then no year."""
        candidates = self.search_candidates(title, year, limit=1)
        return candidates[0] if candidates else None

    def search_candidates(self, title: str, year: int | None, limit: int = 5) -> list[int]:
        """Return deterministic TMDB search ids for candidate review."""
        if limit <= 0:
            raise ValueError("limit must be positive")
        attempts: list[dict] = []
        if year:
            attempts += [{"primary_release_year": year}, {"year": year}]
        attempts.append({})
        for extra in attempts:
            data = self._get("/search/movie", query=title, include_adult="false", **extra)
            results = data.get("results") or []
            if not results:
                continue
            if year:
                within_year = []
                for item in results:
                    d = _parse_date(item.get("release_date"))
                    if d and abs(d.year - year) <= 1:
                        within_year.append(int(item["id"]))
                if within_year:
                    return list(dict.fromkeys(within_year))[:limit]
                if extra:
                    continue
            ids = [int(item["id"]) for item in results[:limit]]
            return list(dict.fromkeys(ids))
        return []

    def close(self) -> None:
        self.http.close()
