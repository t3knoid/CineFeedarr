"""Build settings, read only from environment variables (or a local .env file)."""

from __future__ import annotations

from functools import lru_cache
from typing import ClassVar, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_MAJOR_STUDIOS = [
    "Walt Disney Pictures",
    "Walt Disney Studios",
    "Disney",
    "Pixar",
    "Marvel Studios",
    "Lucasfilm",
    "Warner Bros.",
    "New Line Cinema",
    "Universal Pictures",
    "Illumination",
    "DreamWorks Animation",
    "Paramount Pictures",
    "Columbia Pictures",
    "Sony Pictures",
    "TriStar Pictures",
    "20th Century Fox",
    "20th Century Studios",
    "Twentieth Century Fox",
    "Lionsgate",
    "Metro-Goldwyn-Mayer",
]

DEFAULT_INDIE_DISTRIBUTORS = [
    "A24",
    "NEON",
    "IFC Films",
    "IFC Productions",
    "Sony Pictures Classics",
    "Focus Features",
    "Searchlight Pictures",
    "Fox Searchlight Pictures",
    "Magnolia Pictures",
    "Janus Films",
    "Kino Lorber",
    "Oscilloscope",
    "Music Box Films",
    "Strand Releasing",
    "Film Movement",
    "Roadside Attractions",
    "Bleecker Street",
    "Greenwich Entertainment",
    "Utopia",
    "Sideshow",
    "MUBI",
    "Zeitgeist Films",
    "Cohen Media Group",
    "Fine Line Features",
    "Miramax",
    "October Films",
    "Good Machine",
    "Killer Films",
    "Participant",
    "Annapurna Pictures",
    "Plan B Entertainment",
]


def _split_csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Core
    database_url: str = "sqlite:///./data/cinefeedarr.db"
    # Base URL written into pages, feeds and JSON. Local builds default to the preview server;
    # the scheduled build sets https://cinefeedarr.app.
    public_base_url: str = "http://localhost:8000"
    log_level: str = "INFO"

    # Build and deploy
    dist_dir: str = "dist"
    # The live site, where fetch-db downloads the previous database from.
    site_url: str = "https://cinefeedarr.app"
    # Shared secret for /api/internal/catalog-db: a GitHub secret and a Static Web Apps app setting.
    build_token: str = ""
    # Azure Static Web Apps deployment token, used by `deploy`.
    swa_deployment_token: str = ""

    # TMDB: either a v3 API key or a v4 read access token (starts with "eyJ").
    tmdb_api_key: str = ""
    tmdb_request_delay: float = 0.05
    tmdb_refresh_batch: int = 300

    # IFFR is explicitly opt-in; no default fixture paths or live retrieval.
    iffr_fixture_paths: str = ""  # comma-separated saved HTML paths
    iffr_fixture_paths_json: str = ""  # JSON: section slug -> comma-separated saved paths
    iffr_festival_year: int = 2025
    iffr_festival_section: str = "tiger-competition"
    iffr_festival_years: str = "2025"
    iffr_festival_sections: str = (
        "tiger-competition,big-screen-competition,bright-future,harbour,cinema-regained,limelight"
    )
    iffr_min_runtime: int = 70
    iffr_provider: Literal["browser", "http"] = "browser"
    iffr_listing_url: str = "https://iffr.com/en/iffr/2025/tiger-competition"
    iffr_request_delay_seconds: float = 2.0
    iffr_timeout_seconds: float = 20.0
    iffr_max_pages: int = 10
    iffr_browser_profile: str = ".iffr-browser"
    iffr_browser_headless: bool = False
    iffr_browser_timeout_seconds: float = 30.0
    iffr_browser_challenge_wait_seconds: float = 120.0
    iffr_browser_delay_seconds: float = 1.5
    iffr_browser_max_pages: int = 0
    # Letterboxd source
    letterboxd_list_url: str = "https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/"
    letterboxd_request_delay: float = 1.0
    user_agent: str = "CineFeedarr/0.1 (+https://cinefeedarr.app)"

    # Acclaim thresholds and ranking
    acclaim_min_rating: float = 7.0
    acclaim_min_votes: int = 500
    weighted_rating_prior_votes: int = 1000

    # Independent heuristic
    indie_distributors: str = ""
    major_studios: str = ""
    indie_lists_mode: Literal["extend", "replace"] = "extend"

    # Paging limits for the Function's /api/v1/movies, and the size cap of a custom feed
    api_page_default: int = 50
    api_page_max: int = 200
    feed_max: int = 1000

    seed_overrides_path: str = Field(default="data/overrides.yaml")

    # Settings the Function needs to answer like the build: written to dist/api/settings.json.
    FUNCTION_FIELDS: ClassVar[tuple[str, ...]] = (
        "public_base_url",
        "acclaim_min_rating",
        "acclaim_min_votes",
        "weighted_rating_prior_votes",
        "api_page_default",
        "api_page_max",
        "feed_max",
    )

    @property
    def major_studio_list(self) -> list[str]:
        extra = _split_csv(self.major_studios)
        if self.indie_lists_mode == "replace" and extra:
            return extra
        return DEFAULT_MAJOR_STUDIOS + extra

    @property
    def indie_distributor_list(self) -> list[str]:
        extra = _split_csv(self.indie_distributors)
        if self.indie_lists_mode == "replace" and extra:
            return extra
        return DEFAULT_INDIE_DISTRIBUTORS + extra


@lru_cache
def get_settings() -> Settings:
    return Settings()
