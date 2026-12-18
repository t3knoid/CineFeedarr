"""Foreign and independent classification."""

from __future__ import annotations

from collections.abc import Iterable

ENGLISH_ORIGIN_COUNTRIES = {"US", "GB"}
INDIE_KEYWORDS = {"independent film"}


def _matches(company: str, names: Iterable[str]) -> bool:
    c = company.casefold()
    return any(n.casefold() in c for n in names if n)


def is_foreign(original_language: str | None, origin_countries: list[str]) -> bool:
    """Original language is not English, or the film has no US/UK origin country."""
    if original_language and original_language != "en":
        return True
    return bool(origin_countries) and not (set(origin_countries) & ENGLISH_ORIGIN_COUNTRIES)


def is_independent(
    keywords: list[str],
    companies: list[str],
    indie_distributors: list[str],
    major_studios: list[str],
) -> bool:
    """Independent if any of:
    - it carries the TMDB keyword "independent film";
    - one of its companies is a specialty/indie label (checked first, so "Sony Pictures Classics"
      wins over the "Sony Pictures" major);
    - it has known companies and none of them is a major studio.
    """
    if any(k.casefold() in INDIE_KEYWORDS for k in keywords):
        return True
    if any(_matches(c, indie_distributors) for c in companies):
        return True
    if not companies:
        return False
    return not any(_matches(c, major_studios) for c in companies)
