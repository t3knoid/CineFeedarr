"""IFFR listing acquisition, independent of SourceAdapter and database writes.

HTTP retrieval is disabled unless explicitly authorized by the caller.
All pages are staged and parsed before any result is returned.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit, urlunsplit

import httpx
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from cinefeedarr.research.iffr.iffr_poc import SECTIONS, parse_listing
from cinefeedarr.sources.http import PoliteClient


class ListingError(RuntimeError):
    """Retrieval is incomplete; callers MUST NOT reconcile source membership."""


@dataclass(frozen=True)
class ListingPage:
    url: str
    html: str


class ListingProvider(Protocol):
    def load(self, *, year: int, section: str, min_runtime: int = 70) -> list[ListingPage]: ...


def _check_page(page: ListingPage, *, year: int, section: str, min_runtime: int):
    films, report = parse_listing(page.html, year=year, section_slug=section, min_runtime=min_runtime)
    if report["skipped"]:
        raise ListingError(f"Unparseable film cards at {page.url}: {report['skipped']}")
    if report["cards"] == 0 or (not films and report["filtered"] == 0):
        raise ListingError(f"Empty or unrecognized listing at {page.url}")
    return report


class FixtureProvider:
    def __init__(self, paths: list[Path]):
        self.paths = [Path(p) for p in paths]

    def load(self, *, year: int, section: str, min_runtime: int = 70) -> list[ListingPage]:
        if not self.paths:
            raise ListingError("No IFFR fixture files configured")
        pages = []
        for path in self.paths:
            try:
                html = path.read_text(encoding="utf-8-sig")
            except OSError as exc:
                raise ListingError(f"Cannot read IFFR fixture {path}") from exc
            page = ListingPage(str(path), html)
            _check_page(page, year=year, section=section, min_runtime=min_runtime)
            pages.append(page)
        return pages


class HTTPProvider:
    """Permission-gated, bounded public listing retrieval.

    The injected httpx.Client enables deterministic tests. No HTTP request is
    attempted unless allow_live=True, including when an injected client exists.
    """

    def __init__(
        self,
        url: str,
        *,
        allow_live: bool = False,
        client: httpx.Client | None = None,
        max_pages: int = 10,
        timeout: float = 20.0,
        delay: float = 2.0,
        sleep=time.sleep,
        max_bytes: int = 2_000_000,
        retries: int = 3,
        user_agent: str = "CineFeedarr/0.1 (public listing fetcher)",
    ):
        if max_pages < 1 or timeout <= 0 or delay < 0 or max_bytes < 1 or retries < 0:
            raise ValueError("Invalid IFFR HTTP limits")
        self.url, self.allow_live, self.client = url, allow_live, client
        self.max_pages, self.timeout, self.delay = max_pages, timeout, delay
        self.sleep, self.max_bytes = sleep, max_bytes
        self.retries, self.user_agent = retries, user_agent

    @staticmethod
    def _url(url: str, *, expected_path: str | None = None) -> str:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.hostname not in {"iffr.com", "www.iffr.com"}:
            raise ListingError(f"Forbidden IFFR listing URL: {url}")
        if parts.username or parts.password or parts.port or parts.fragment:
            raise ListingError(f"Invalid IFFR listing URL: {url}")
        path = parts.path.rstrip("/")
        if expected_path and path != expected_path and not path.startswith(expected_path + "/page/"):
            raise ListingError(f"Pagination escaped listing path: {url}")
        return urlunsplit(("https", parts.netloc.lower(), path, parts.query, ""))

    def load(self, *, year: int, section: str, min_runtime: int = 70) -> list[ListingPage]:
        if not self.allow_live:
            raise ListingError("Live IFFR retrieval disabled; confirm permission before enabling")
        root = self._url(self.url)
        root_path = urlsplit(root).path
        expected = f"/en/iffr/{year}/{section}"
        if root_path != expected:
            raise ListingError(f"IFFR URL must target {expected}")
        own = self.client is None
        polite = PoliteClient(
            self.user_agent,
            self.delay,
            timeout=self.timeout,
            client=self.client,
            sleep=self.sleep,
        )
        pages, visited, next_url = [], set(), root
        try:
            while next_url:
                url = self._url(next_url, expected_path=root_path)
                if url in visited:
                    raise ListingError("IFFR pagination loop")
                if len(pages) >= self.max_pages:
                    raise ListingError("IFFR pagination exceeds max_pages")
                visited.add(url)
                try:
                    response = polite.get(
                        url,
                        retries=self.retries,
                        timeout=self.timeout,
                        follow_redirects=False,
                    )
                except httpx.HTTPError as exc:
                    raise ListingError(f"IFFR HTTP retrieval failed: {type(exc).__name__}") from exc
                if response.status_code != 200:
                    raise ListingError(f"IFFR returned HTTP {response.status_code} for {url}")
                if "text/html" not in response.headers.get("content-type", "").lower():
                    raise ListingError(f"Unexpected IFFR content type at {url}")
                if len(response.content) > self.max_bytes:
                    raise ListingError(f"IFFR page too large at {url}")
                page = ListingPage(url, response.text)
                report = _check_page(page, year=year, section=section, min_runtime=min_runtime)
                pages.append(page)
                next_url = report.get("next_page")
            return pages
        finally:
            if own:
                polite.close()


class BrowserProvider:
    """Persistent Playwright browser for IFFR's Cloudflare-protected archives."""

    def __init__(
        self,
        *,
        profile: Path,
        allow_live: bool = False,
        headless: bool = False,
        timeout: float = 30.0,
        challenge_wait: float = 120.0,
        delay: float = 1.5,
        max_pages: int = 0,
    ):
        if timeout <= 0 or challenge_wait <= 0 or delay < 0 or max_pages < 0:
            raise ValueError("Invalid IFFR browser limits")
        self.profile = Path(profile)
        self.allow_live = allow_live
        self.headless = headless
        self.timeout = timeout
        self.challenge_wait = challenge_wait
        self.delay = delay
        self.max_pages = max_pages

    def load(self, *, year: int, section: str, min_runtime: int = 70) -> list[ListingPage]:
        if not self.allow_live:
            raise ListingError("Live IFFR retrieval disabled; confirm permission before enabling")
        if section not in SECTIONS:
            raise ListingError(f"Unsupported IFFR section: {section}")

        self.profile.mkdir(parents=True, exist_ok=True)
        root = f"https://iffr.com/en/iffr/{year}/{section}"
        pages: list[ListingPage] = []
        with sync_playwright() as playwright:
            context = playwright.chromium.launch_persistent_context(
                user_data_dir=str(self.profile),
                headless=self.headless,
                locale="en-US",
                args=["--disable-blink-features=AutomationControlled"],
            )
            context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page_number = 1
                while self.max_pages == 0 or page_number <= self.max_pages:
                    url = root if page_number == 1 else f"{root}/page/{page_number}"
                    response = page.goto(
                        url,
                        wait_until="domcontentloaded",
                        timeout=int(self.timeout * 1000),
                    )
                    status = response.status if response else None
                    if status in (403, 503):
                        page.wait_for_timeout(4000)
                        try:
                            page.wait_for_selector(
                                "main h3",
                                timeout=int(self.challenge_wait * 1000),
                            )
                        except PlaywrightTimeoutError as exc:
                            raise ListingError(
                                f"IFFR Cloudflare verification did not complete at {url}"
                            ) from exc
                        status = 200
                    if status == 404:
                        break
                    if status != 200:
                        raise ListingError(f"IFFR returned HTTP {status} for {url}")

                    listing = ListingPage(url, page.content())
                    report = _check_page(
                        listing,
                        year=year,
                        section=section,
                        min_runtime=min_runtime,
                    )
                    pages.append(listing)
                    next_url = report.get("next_page")
                    if not next_url:
                        break
                    page_number += 1
                    if self.delay:
                        page.wait_for_timeout(int(self.delay * 1000))
            finally:
                context.close()
        return pages
