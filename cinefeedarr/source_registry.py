"""Explicit registration of source adapters, preserving legacy Letterboxd."""

from pathlib import Path

from .sources.base import SourceAdapter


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
        from .iffr_listing_providers import HTTPProvider
        from .sources.iffr import IFFRSource

        raw = settings.iffr_fixture_paths.strip()
        if raw:
            paths = [Path(item.strip()) for item in raw.split(",") if item.strip()]
            missing = [str(p) for p in paths if not p.is_file()]
            if missing:
                raise ValueError(f"IFFR saved HTML file(s) missing: {missing}")
            result["iffr"] = IFFRSource(
                pages=paths,
                festival_year=settings.iffr_festival_year,
                festival_section=settings.iffr_festival_section,
                min_runtime=settings.iffr_min_runtime,
                provider=None,
            )
        else:
            # No fixture paths: use the normal production HTTP provider.
            provider = HTTPProvider(
                settings.iffr_listing_url,
                allow_live=True,
                delay=settings.iffr_request_delay_seconds,
                timeout=settings.iffr_timeout_seconds,
                max_pages=settings.iffr_max_pages,
                user_agent=settings.user_agent,
            )
            result["iffr"] = IFFRSource(
                provider=provider,
                festival_year=settings.iffr_festival_year,
                festival_section=settings.iffr_festival_section,
                min_runtime=settings.iffr_min_runtime,
            )
    return {name: result[name] for name in names}
