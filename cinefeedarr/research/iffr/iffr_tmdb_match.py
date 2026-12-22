Angelika: source page TMDB ID / IMDb / title search -> automatic catalog match
IFFR: candidate discovery -> persisted review candidate -> manual approval required"""
IFFR to TMDB Matching Proof of Concept
======================================

Matches films extracted from the International Film Festival
Rotterdam (IFFR) against The Movie Database (TMDB).

Features:
- Loads CineFeedarr's existing .env configuration
- Supports TMDB v3 API keys and v4 read access tokens
- Searches TMDB by film title
- Compares original and translated titles
- Uses festival year as a soft matching signal
- Calculates title similarity scores
- Flags ambiguous and unmatched films
- Preserves original IFFR metadata
- Handles TMDB API errors and retries
- Generates JSON output for manual review

Dependencies:
    pip install requests python-dotenv

Usage:
    python cinefeedarr/sources/iffr_tmdb_match.py \
        --input iffr_candidates.json \
        --output iffr_tmdb_review.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import unicodedata

from difflib import SequenceMatcher
from pathlib import Path

import requests
from dotenv import load_dotenv


# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------

TMDB_API_URL = "https://api.themoviedb.org/3"

DEFAULT_THRESHOLD = 0.93
DEFAULT_MARGIN = 0.12
DEFAULT_DELAY = 0.3

MAX_RETRIES = 4
REQUEST_TIMEOUT = 20


# ---------------------------------------------------------
# Environment configuration
# ---------------------------------------------------------

def load_configuration() -> str:
    """
    Load CineFeedarr's existing .env configuration.

    Supports:
    - TMDB v3 API key
    - TMDB v4 read access token
    """

    repository_root = Path(__file__).resolve().parents[2]
    env_path = repository_root / ".env"

    load_dotenv(env_path)

    tmdb_key = os.getenv("TMDB_API_KEY")

    if not tmdb_key:
        raise RuntimeError(
            f"TMDB_API_KEY is missing from {env_path}"
        )

    return tmdb_key.strip()


# ---------------------------------------------------------
# TMDB client
# ---------------------------------------------------------

def create_tmdb_session(tmdb_key: str) -> requests.Session:
    """
    Create an authenticated TMDB session.
    """

    session = requests.Session()

    session.headers.update({
        "accept": "application/json",
        "User-Agent": "CineFeedarr-IFFR-POC/1.0",
    })

    if tmdb_key.startswith("eyJ"):

        # TMDB v4 read access token
        session.headers["Authorization"] = (
            f"Bearer {tmdb_key}"
        )

    else:

        # TMDB v3 API key
        session.params.update({
            "api_key": tmdb_key
        })

    return session


# ---------------------------------------------------------
# HTTP requests
# ---------------------------------------------------------

def tmdb_request(
    session: requests.Session,
    endpoint: str,
    params: dict | None = None,
) -> dict:
    """
    Execute a TMDB API request with retry handling.
    """

    url = f"{TMDB_API_URL}{endpoint}"

    for attempt in range(MAX_RETRIES):

        try:

            response = session.get(
                url,
                params=params,
                timeout=REQUEST_TIMEOUT,
            )

            if response.status_code == 429:

                retry_after = response.headers.get(
                    "Retry-After"
                )

                try:
                    wait_time = (
                        float(retry_after)
                        if retry_after
                        else 2 ** attempt
                    )
                except ValueError:
                    wait_time = 2 ** attempt

                print(
                    f"TMDB rate limit reached. "
                    f"Waiting {wait_time} seconds."
                )

                time.sleep(wait_time)
                continue

            if response.status_code >= 500:

                wait_time = 2 ** attempt

                print(
                    f"TMDB server error "
                    f"{response.status_code}. "
                    f"Retrying in {wait_time} seconds."
                )

                time.sleep(wait_time)
                continue

            response.raise_for_status()

            return response.json()

        except requests.RequestException as exc:

            if attempt == MAX_RETRIES - 1:
                raise RuntimeError(
                    f"TMDB request failed: {exc}"
                ) from exc

            time.sleep(2 ** attempt)

    raise RuntimeError(
        "TMDB request failed after maximum retries"
    )


# ---------------------------------------------------------
# Title normalization
# ---------------------------------------------------------

def normalize_title(title: str) -> str:
    """
    Normalize film titles for comparison.

    - Convert to lowercase
    - Remove accents
    - Remove punctuation
    - Normalize whitespace
    """

    if not title:
        return ""

    normalized = unicodedata.normalize(
        "NFKD",
        title
    )

    normalized = "".join(
        char
        for char in normalized
        if not unicodedata.combining(char)
    )

    normalized = normalized.casefold()

    normalized = re.sub(
        r"[^\w\s]",
        " ",
        normalized
    )

    normalized = re.sub(
        r"\s+",
        " ",
        normalized
    )

    return normalized.strip()


# ---------------------------------------------------------
# Similarity scoring
# ---------------------------------------------------------

def calculate_similarity(
    source_title: str,
    candidate_title: str,
) -> float:
    """
    Compare normalized titles.
    """

    source = normalize_title(source_title)
    candidate = normalize_title(candidate_title)

    if not source or not candidate:
        return 0.0

    return SequenceMatcher(
        None,
        source,
        candidate
    ).ratio()


def score_candidate(
    source: dict,
    movie: dict,
) -> tuple[float, int | None]:
    """
    Score a TMDB candidate.

    Signals:
    - Title similarity
    - Original title similarity
    - Release year proximity

    Festival year is NOT assumed to be release year.
    """

    source_title = source.get("title", "")

    title_similarity = calculate_similarity(
        source_title,
        movie.get("title", "")
    )

    original_similarity = calculate_similarity(
        source_title,
        movie.get("original_title", "")
    )

    similarity = max(
        title_similarity,
        original_similarity
    )

    release_date = movie.get("release_date") or ""

    release_year = None

    if re.match(r"^\d{4}", release_date):
        release_year = int(release_date[:4])

    festival_year = source.get("festival_year")

    adjustment = 0.0

    if release_year and festival_year:

        difference = abs(
            release_year - int(festival_year)
        )

        if difference <= 2:
            adjustment = 0.03

        elif difference > 5:
            adjustment = -0.12

    score = similarity + adjustment

    score = max(
        0.0,
        min(1.0, score)
    )

    return round(score, 3), release_year


# ---------------------------------------------------------
# TMDB movie search
# ---------------------------------------------------------

def search_tmdb(
    session: requests.Session,
    title: str,
) -> list:

    """
    Search TMDB using the film title.
    """

    response = tmdb_request(
        session,
        "/search/movie",
        {
            "query": title,
            "include_adult": "false",
            "language": "en-US",
        }
    )

    return response.get("results", [])


# ---------------------------------------------------------
# Film matching
# ---------------------------------------------------------

def match_film(
    session: requests.Session,
    film: dict,
    threshold: float,
    margin: float,
) -> dict:
    """
    Find and rank possible TMDB matches.

    Does not automatically modify the original TMDB ID.
    """

    film = dict(film)

    title = film.get("title", "")

    candidates = search_tmdb(
        session,
        title
    )

    scored_candidates = []

    for movie in candidates:

        score, release_year = score_candidate(
            film,
            movie
        )

        scored_candidates.append({

            "tmdb_id": movie.get("id"),

            "title": movie.get("title"),

            "original_title": movie.get(
                "original_title"
            ),

            "release_year": release_year,

            "score": score,

            "vote_average": movie.get(
                "vote_average"
            ),

            "vote_count": movie.get(
                "vote_count"
            ),

        })

    scored_candidates.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    best = (
        scored_candidates[0]
        if scored_candidates
        else None
    )

    second_score = (
        scored_candidates[1]["score"]
        if len(scored_candidates) > 1
        else 0.0
    )

    confident = bool(
        best
        and best["score"] >= threshold
        and best["score"] - second_score >= margin
    )

    if confident:

        status = "candidate_review"

    elif scored_candidates:

        status = "ambiguous"

    else:

        status = "not_found"

    film["match_status"] = status

    film["tmdb_candidates"] = (
        scored_candidates[:5]
    )

    film["proposed_tmdb_id"] = (
        best["tmdb_id"]
        if confident
        else None
    )

    film["match_error"] = None

    return film


# ---------------------------------------------------------
# Main processing
# ---------------------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Match IFFR films against TMDB"
        )
    )

    parser.add_argument(
        "--input",
        type=Path,
        default=Path("iffr_candidates.json")
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=Path("iffr_tmdb_review.json")
    )

    parser.add_argument(
        "--threshold",
        type=float,
        default=DEFAULT_THRESHOLD
    )

    parser.add_argument(
        "--margin",
        type=float,
        default=DEFAULT_MARGIN
    )

    parser.add_argument(
        "--delay",
        type=float,
        default=DEFAULT_DELAY
    )

    args = parser.parse_args()

    if not 0 <= args.threshold <= 1:
        parser.error(
            "--threshold must be between 0 and 1"
        )

    if not 0 <= args.margin <= 1:
        parser.error(
            "--margin must be between 0 and 1"
        )

    if args.delay < 0:
        parser.error(
            "--delay cannot be negative"
        )

    tmdb_key = load_configuration()

    session = create_tmdb_session(
        tmdb_key
    )

    films = json.loads(
        args.input.read_text(
            encoding="utf-8-sig"
        )
    )

    results = []

    total = len(films)

    print()
    print("CineFeedarr IFFR TMDB Matching")
    print("=" * 40)
    print(f"Films to process: {total}")
    print()

    for index, film in enumerate(
        films,
        start=1
    ):

        title = film.get(
            "title",
            "Unknown"
        )

        try:

            result = match_film(
                session,
                film,
                args.threshold,
                args.margin
            )

        except Exception as exc:

            result = dict(film)

            result["match_status"] = "error"
            result["tmdb_candidates"] = []
            result["proposed_tmdb_id"] = None
            result["match_error"] = str(exc)

        results.append(result)

        print(
            f"[{index}/{total}] "
            f"{title}: "
            f"{result['match_status']}"
        )

        time.sleep(args.delay)

    args.output.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    args.output.write_text(
        json.dumps(
            results,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    print()
    print("Matching complete.")
    print(f"Output: {args.output}")
    print()

    statuses = [
        "candidate_review",
        "ambiguous",
        "not_found",
        "error",
    ]

    for status in statuses:

        count = sum(
            1
            for result in results
            if result["match_status"] == status
        )

        print(
            f"{status}: {count}"
        )

    print()
    print(
        "No TMDB IDs were automatically committed."
    )


if __name__ == "__main__":
    main()