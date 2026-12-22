from datetime import date

from cinefeedarr.matching import score_candidate
from cinefeedarr.sources.base import SourceEntry
from cinefeedarr.tmdb import TMDBMovie


def details():
    return TMDBMovie(
        tmdb_id=123456,
        imdb_id=None,
        title="Example Film",
        original_title="Example Film",
        release_date=date(2024, 5, 10),
        us_release_date=None,
        original_language="sr",
        origin_countries=["RS"],
        production_companies=[],
        keywords=[],
        genres=[],
        runtime=102,
        overview=None,
        poster_path=None,
        vote_average=None,
        vote_count=None,
        popularity=None,
        directors=["Example Director"],
        production_country_names=["Serbia"],
    )


def test_metadata_aware_candidate_score_is_deterministic():
    entry = SourceEntry(
        "iffr",
        "iffr-1",
        "Example Film",
        2024,
        {
            "director": "Example Director",
            "country": "Serbia",
            "runtime_minutes": 100,
        },
    )
    candidate = score_candidate(entry, details())
    assert candidate.tmdb_id == 123456
    assert candidate.score == 11.0
    assert candidate.reasons == (
        "title",
        "year",
        "director",
        "runtime",
        "country",
    )


def test_candidate_score_handles_missing_metadata():
    entry = SourceEntry("iffr", "iffr-1", "Different Film", None, {})
    candidate = score_candidate(entry, details())
    assert candidate.score == 0.0
    assert candidate.reasons == ()
