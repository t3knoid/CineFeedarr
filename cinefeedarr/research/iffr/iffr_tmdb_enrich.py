"""Enrich IFFR TMDB review candidates using movie details and credits.
Run from repo root: python -m cinefeedarr.sources.iffr_tmdb_enrich
Requires requests, python-dotenv; uses existing TMDB_API_KEY in .env.
Never writes verified TMDB IDs into source records automatically.
"""

import argparse
import contextlib
import json
import os
import re
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import requests
from dotenv import load_dotenv

API = "https://api.themoviedb.org/3"
COUNTRIES = {
    "Serbia": "RS",
    "Montenegro": "ME",
    "India": "IN",
    "Taiwan": "TW",
    "Croatia": "HR",
    "Mexico": "MX",
    "China": "CN",
    "Germany": "DE",
    "Austria": "AT",
    "Portugal": "PT",
    "Iran": "IR",
    "Malaysia": "MY",
    "Belgium": "BE",
    "Congo, Democratic Republic": "CD",
}


def normalize(text):
    text = unicodedata.normalize("NFKD", str(text or "")).casefold()
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.findall(r"[^\W_]+", text, flags=re.UNICODE))


def similarity(a, b):
    a, b = normalize(a), normalize(b)
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def request(session, movie_id, delay):
    for attempt in range(4):
        try:
            r = session.get(f"{API}/movie/{movie_id}", params={"append_to_response": "credits"}, timeout=25)
            if r.status_code == 429 or r.status_code >= 500:
                wait = min(30, 2**attempt)
                if r.status_code == 429:
                    with contextlib.suppress(ValueError):
                        wait = min(60, max(1, float(r.headers.get("Retry-After", wait))))
                time.sleep(wait)
                continue
            r.raise_for_status()
            time.sleep(delay)
            return r.json()
        except requests.RequestException:
            if attempt == 3:
                raise
            time.sleep(2**attempt)
    raise RuntimeError(f"TMDB details unavailable for {movie_id}")


def enrich(film, candidate, details):
    directors = [
        c.get("name", "") for c in details.get("credits", {}).get("crew", []) if c.get("job") == "Director"
    ]
    source_directors = [x.strip() for x in film.get("director", "").split(",") if x.strip()]
    director_sim = max((similarity(a, b) for a in source_directors for b in directors), default=None)
    runtime = details.get("runtime") or None
    source_runtime = film.get("runtime_minutes")
    runtime_delta = abs(runtime - int(source_runtime)) if runtime and source_runtime else None
    codes = {c.get("iso_3166_1") for c in details.get("production_countries", [])}
    source_country = COUNTRIES.get(film.get("country", ""))
    country_agree = source_country in codes if source_country and codes else None
    title_sim = max(
        similarity(film.get("title"), details.get("title")),
        similarity(film.get("title"), details.get("original_title")),
    )
    year = (
        int(details["release_date"][:4]) if re.match(r"^\d{4}", details.get("release_date") or "") else None
    )
    festival = film.get("festival_year")
    year_delta = abs(year - int(festival)) if year and festival else None
    # Transparent heuristic, not a calibrated probability.
    score = title_sim * 0.45
    score += 0.30 * (director_sim if director_sim is not None else 0.0)
    score += 0.15 * (
        1
        if runtime_delta is not None and runtime_delta <= 5
        else 0.5
        if runtime_delta is not None and runtime_delta <= 15
        else 0
    )
    score += 0.10 * (1 if country_agree is True else 0)
    conflicts = []
    if director_sim is not None and director_sim < 0.65:
        conflicts.append("director_mismatch")
    if runtime_delta is not None and runtime_delta > 20:
        conflicts.append("runtime_mismatch")
    if country_agree is False:
        conflicts.append("country_mismatch")
    if year_delta is not None and year_delta > 5:
        conflicts.append("year_far_from_festival")
    strong = (
        title_sim >= 0.88
        and not conflicts
        and (
            (director_sim is not None and director_sim >= 0.85)
            or (runtime_delta is not None and runtime_delta <= 5 and country_agree is True)
        )
    )
    return {
        **candidate,
        "tmdb_title": details.get("title"),
        "tmdb_directors": directors,
        "tmdb_runtime": runtime,
        "tmdb_countries": sorted(x for x in codes if x),
        "tmdb_release_year": year,
        "title_similarity": round(title_sim, 3),
        "director_similarity": round(director_sim, 3) if director_sim is not None else None,
        "runtime_difference": runtime_delta,
        "country_agreement": country_agree,
        "year_difference": year_delta,
        "metadata_score": round(score, 3),
        "conflicts": conflicts,
        "strong_metadata": strong,
    }


def main():
    p = argparse.ArgumentParser(description="Enrich IFFR matching candidates with TMDB metadata")
    p.add_argument("--input", type=Path, default=Path("iffr_tmdb_review.json"))
    p.add_argument("--output", type=Path, default=Path("iffr_tmdb_enriched.json"))
    p.add_argument("--delay", type=float, default=0.3)
    p.add_argument("--max-candidates", type=int, default=5)
    args = p.parse_args()
    if args.delay < 0 or not 1 <= args.max_candidates <= 20:
        p.error("Invalid delay or max-candidates")
    load_dotenv(Path.cwd() / ".env")
    key = os.getenv("TMDB_API_KEY", "").strip()
    if not key:
        p.error("TMDB_API_KEY missing from environment/.env")
    session = requests.Session()
    session.headers.update({"accept": "application/json", "User-Agent": "CineFeedarr-IFFR-POC/1.0"})
    if key.startswith("eyJ"):
        session.headers["Authorization"] = f"Bearer {key}"
    else:
        session.params.update({"api_key": key})
    rows = json.loads(args.input.read_text(encoding="utf-8-sig"))
    cache = {}
    for i, film in enumerate(rows, 1):
        enriched = []
        for candidate in film.get("tmdb_candidates", [])[: args.max_candidates]:
            movie_id = candidate.get("tmdb_id")
            if not movie_id:
                continue
            try:
                if movie_id not in cache:
                    cache[movie_id] = request(session, movie_id, args.delay)
                enriched.append(enrich(film, candidate, cache[movie_id]))
            except (requests.RequestException, RuntimeError, ValueError, KeyError) as e:
                enriched.append({**candidate, "error": str(e), "strong_metadata": False, "metadata_score": 0})
        enriched.sort(key=lambda x: x.get("metadata_score", 0), reverse=True)
        film["enriched_candidates"] = enriched
        best = enriched[0] if enriched else None
        runner = enriched[1].get("metadata_score", 0) if len(enriched) > 1 else 0
        if best and best.get("strong_metadata") and best["metadata_score"] - runner >= 0.08:
            film["enrichment_status"] = "strong_candidate_review"
            film["enriched_proposed_tmdb_id"] = best["tmdb_id"]
        else:
            film["enrichment_status"] = "needs_review" if enriched else "no_candidates"
            film["enriched_proposed_tmdb_id"] = None
        print(f"[{i}/{len(rows)}] {film.get('title')}: {film['enrichment_status']}")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {args.output}; original tmdb_id fields unchanged. Review before import.")


if __name__ == "__main__":
    main()
