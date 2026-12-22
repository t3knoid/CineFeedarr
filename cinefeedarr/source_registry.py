"""Explicit registration of source adapters, preserving legacy Letterboxd."""

import json
from pathlib import Path

from .sources.base import SourceAdapter


def _setting(settings, name: str, default):
    return getattr(settings, name, default)


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


def _festival_years(settings) -> list[int]:
    raw = _setting(settings, "iffr_festival_years", "")
    if raw:
        return [int(item) for item in _csv(raw)]
    return [settings.iffr_festival_year]


def _festival_sections(settings) -> list[str]:
    raw = _setting(settings, "iffr_festival_sections", "")
    if raw:
        return _csv(raw)
    return [settings.iffr_festival_section]


def _fixture_mapping(raw: str) -> dict[str, list[Path]]:
    if not raw:
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("IFFR_FIXTURE_PATHS_JSON must be a JSON object")
    result: dict[str, list[Path]] = {}
    for section, value in parsed.items():
        if not isinstance(section, str) or not section:
            raise ValueError("IFFR fixture section names must be non-empty text")
        if isinstance(value, str):
            items = _csv(value)
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            items = [item.strip() for item in value if item.strip()]
        else:
            raise ValueError("IFFR fixture paths must be text or a list of text")
        result[section] = [Path(item) for item in items]
    return result


def _validate_paths(paths: list[Path]) -> None:
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise ValueError(f"IFFR saved HTML file(s) missing: {missing}")


def selected_sources(settings, names: list[str]) -> dict[str, SourceAdapter]:
    if not names or len(names) != len(set(names)):
        raise ValueError("Specify distinct source names")
    unknown = set(names) - {"letterboxd", "iffr"}
    if unknown:
        raise ValueError(f"Unknown source(s): {sorted(unknown)}")
    result = {}
    if "letterboxd" in names:
        from .sources.http import PoliteClient
        from .sources.letterboxd import LetterboxdListSource

        result["letterboxd"] = LetterboxdListSource(
            settings.letterboxd_list_url,
            PoliteClient(settings.user_agent, settings.letterboxd_request_delay),
        )
    if "iffr" in names:
        from .iffr_listing_providers import BrowserProvider, FixtureProvider, HTTPProvider
        from .sources.iffr import IFFRSource

        years = _festival_years(settings)
        sections = _festival_sections(settings)
        raw = settings.iffr_fixture_paths.strip()
        mapping_raw = _setting(settings, "iffr_fixture_paths_json", "")
        fixture_mapping = _fixture_mapping(mapping_raw)
        if fixture_mapping:
            missing_sections = [section for section in sections if section not in fixture_mapping]
            if missing_sections:
                raise ValueError(f"IFFR fixture paths missing for section(s): {missing_sections}")
            for paths in fixture_mapping.values():
                _validate_paths(paths)
            providers = {
                (year, section): FixtureProvider(fixture_mapping[section])
                for year in years
                for section in sections
            }
            result["iffr"] = IFFRSource(
                festival_years=years,
                festival_sections=sections,
                providers=providers,
                min_runtime=settings.iffr_min_runtime,
            )
        elif raw:
            if len(years) != 1 or len(sections) != 1:
                raise ValueError(
                    "IFFR_FIXTURE_PATHS supports one edition and section; "
                    "use IFFR_FIXTURE_PATHS_JSON for multiple"
                )
            paths = [Path(item.strip()) for item in raw.split(",") if item.strip()]
            _validate_paths(paths)
            result["iffr"] = IFFRSource(
                pages=paths,
                festival_year=years[0],
                festival_section=sections[0],
                min_runtime=settings.iffr_min_runtime,
                provider=None,
            )
        else:
            provider_type = _setting(settings, "iffr_provider", "browser")
            if provider_type == "browser":
                provider = BrowserProvider(
                    profile=Path(_setting(settings, "iffr_browser_profile", ".iffr-browser")),
                    allow_live=True,
                    headless=_setting(settings, "iffr_browser_headless", False),
                    timeout=_setting(settings, "iffr_browser_timeout_seconds", 30.0),
                    challenge_wait=_setting(
                        settings,
                        "iffr_browser_challenge_wait_seconds",
                        120.0,
                    ),
                    delay=_setting(settings, "iffr_browser_delay_seconds", 1.5),
                    max_pages=_setting(settings, "iffr_browser_max_pages", 0),
                )
            elif provider_type == "http":
                if len(years) != 1 or len(sections) != 1:
                    raise ValueError("HTTP IFFR provider supports one edition and section")
                provider = HTTPProvider(
                    settings.iffr_listing_url,
                    allow_live=True,
                    delay=settings.iffr_request_delay_seconds,
                    timeout=settings.iffr_timeout_seconds,
                    max_pages=settings.iffr_max_pages,
                    user_agent=settings.user_agent,
                )
            else:
                raise ValueError(f"Unknown IFFR provider: {provider_type}")
            result["iffr"] = IFFRSource(
                provider=provider,
                festival_years=years,
                festival_sections=sections,
                min_runtime=settings.iffr_min_runtime,
            )
    return {name: result[name] for name in names}
