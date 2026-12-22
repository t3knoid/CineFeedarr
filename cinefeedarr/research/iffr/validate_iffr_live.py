"""Read-only IFFR 2025 browser validation. No database or TMDB writes."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError

from cinefeedarr.iffr_listing_providers import BrowserProvider, ListingError
from cinefeedarr.research.iffr.iffr_poc import parse_listing

COLLECTIONS = {
    "Tiger Competition": "tiger-competition",
    "Big Screen Competition": "big-screen-competition",
    "Bright Future": "bright-future",
    "Harbour": "harbour",
    "Limelight": "limelight",
    "Cinema Regained": "cinema-regained",
    "Tiger Short Competition": "tiger-short-competition",
    "Short & Mid-length": "short-mid-length",
}


def scrape(
    *,
    profile: Path,
    headless: bool,
    timeout_seconds: float,
    challenge_wait_seconds: float,
    max_pages: int,
    delay_seconds: float,
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    provider = BrowserProvider(
        profile=profile,
        allow_live=True,
        headless=headless,
        timeout=timeout_seconds,
        challenge_wait=challenge_wait_seconds,
        delay=delay_seconds,
        max_pages=max_pages,
    )
    for section_name, section_slug in COLLECTIONS.items():
        pages = provider.load(year=2025, section=section_slug, min_runtime=0)
        for page in pages:
            films, report = parse_listing(
                page.html,
                year=2025,
                section_slug=section_slug,
                min_runtime=0,
            )
            if report["skipped"]:
                raise ListingError(f"Unparseable IFFR cards at {page.url}: {report['skipped']}")
            for film in films:
                key = (section_name, film.source_url)
                if key in seen:
                    continue
                seen.add(key)
                rows.append(
                    {
                        "section": section_name,
                        "type": "Film" if film.runtime_minutes else "Compilation / Event",
                        "title": film.title,
                        "metadata": film.raw_metadata or "",
                        "url": film.source_url,
                    }
                )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only IFFR 2025 browser validation")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("iffr_2025_all_collections.csv"),
    )
    parser.add_argument("--profile", type=Path, default=Path(".iffr-browser"))
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--timeout-seconds", type=float, default=30.0)
    parser.add_argument("--challenge-wait-seconds", type=float, default=120.0)
    parser.add_argument("--max-pages", type=int, default=0)
    parser.add_argument("--delay-seconds", type=float, default=1.5)
    args = parser.parse_args()

    if args.timeout_seconds <= 0 or args.challenge_wait_seconds <= 0:
        parser.error("timeouts must be positive")
    if args.max_pages < 0 or args.delay_seconds < 0:
        parser.error("max-pages must be nonnegative and delay-seconds nonnegative")

    args.profile.mkdir(parents=True, exist_ok=True)
    try:
        rows = scrape(
            profile=args.profile,
            headless=args.headless,
            timeout_seconds=args.timeout_seconds,
            challenge_wait_seconds=args.challenge_wait_seconds,
            max_pages=args.max_pages,
            delay_seconds=args.delay_seconds,
        )
    except (ListingError, PlaywrightError, RuntimeError) as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}")
        print("No database changes made.")
        return 1

    with args.output.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(
            output,
            fieldnames=["section", "type", "title", "metadata", "url"],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"Done! Saved {len(rows)} total entries to {args.output}")
    print("No database changes made.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
