import httpx
import pytest

from cinefeedarr.iffr_listing_providers import (
    BrowserProvider,
    FixtureProvider,
    HTTPProvider,
    ListingError,
    ListingPage,
    _check_page,
)


def html(next_link=""):
    nav = f'<nav class="pagination"><a class="next" href="{next_link}">Next</a></nav>' if next_link else ""
    return (
        '<ul data-component="list-films"><li data-component="teaser-film">'
        '<h3><a href="/en/film/example">Example</a></h3>'
        '<p class="text-md font-bold">Director | 90\u2019 | Netherlands</p>'
        "</li></ul>" + nav
    )


def test_fixture_load(tmp_path):
    p = tmp_path / "page.html"
    p.write_text(html(), encoding="utf-8")
    assert len(FixtureProvider([p]).load(year=2025, section="tiger-competition")) == 1


def test_missing_fixture_rejected(tmp_path):
    with pytest.raises(ListingError, match="Cannot read"):
        FixtureProvider([tmp_path / "missing"]).load(year=2025, section="tiger-competition")


def test_live_requires_explicit_permission():
    with pytest.raises(ListingError, match="disabled"):
        HTTPProvider("https://iffr.com/en/iffr/2025/tiger-competition").load(
            year=2025, section="tiger-competition"
        )


def test_two_page_http_mock():
    def handler(request):
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=html("/en/iffr/2025/tiger-competition/page/2")
            if request.url.path.endswith("tiger-competition")
            else html(),
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        pages = HTTPProvider(
            "https://iffr.com/en/iffr/2025/tiger-competition", allow_live=True, client=client, delay=0
        ).load(year=2025, section="tiger-competition")
    assert len(pages) == 2


def test_live_provider_records_configured_user_agent():
    provider = HTTPProvider(
        "https://iffr.com/en/iffr/2025/tiger-competition",
        allow_live=True,
        user_agent="CineFeedarr test",
    )
    assert provider.user_agent == "CineFeedarr test"


def test_browser_provider_loads_pagination_without_network(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from cinefeedarr import iffr_listing_providers

    urls = []

    class Page:
        def goto(self, url, **kwargs):
            urls.append(url)
            return SimpleNamespace(status=200)

        def content(self):
            if urls[-1].endswith("/page/2"):
                return html()
            return html("/en/iffr/2025/tiger-competition/page/2")

        def wait_for_timeout(self, milliseconds):
            return None

        def wait_for_selector(self, selector, timeout):
            return None

    class Context:
        def __init__(self):
            self.pages = [Page()]

        def add_init_script(self, script):
            return None

        def close(self):
            return None

    class Chromium:
        def launch_persistent_context(self, **kwargs):
            return Context()

    class Playwright:
        chromium = Chromium()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr(iffr_listing_providers, "sync_playwright", lambda: Playwright())
    pages = BrowserProvider(
        profile=tmp_path,
        allow_live=True,
        headless=True,
        delay=0,
        max_pages=2,
    ).load(year=2025, section="tiger-competition")

    assert len(pages) == 2
    assert urls == [
        "https://iffr.com/en/iffr/2025/tiger-competition",
        "https://iffr.com/en/iffr/2025/tiger-competition/page/2",
    ]


@pytest.mark.parametrize("status", [403, 404, 429, 500])
def test_http_errors_fail_closed(status):
    with (
        httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(status))) as client,
        pytest.raises(ListingError, match=f"HTTP {status}"),
    ):
        HTTPProvider(
            "https://iffr.com/en/iffr/2025/tiger-competition", allow_live=True, client=client, retries=0
        ).load(year=2025, section="tiger-competition")


def test_pagination_off_host_rejected():
    with (
        httpx.Client(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200, headers={"content-type": "text/html"}, text=html("https://other.example/page/2")
                )
            )
        ) as client,
        pytest.raises(ListingError, match="Forbidden"),
    ):
        HTTPProvider(
            "https://iffr.com/en/iffr/2025/tiger-competition", allow_live=True, client=client, delay=0
        ).load(year=2025, section="tiger-competition")


def test_empty_listing_fails_closed():
    with (
        httpx.Client(
            transport=httpx.MockTransport(
                lambda r: httpx.Response(200, headers={"content-type": "text/html"}, text="<html></html>")
            )
        ) as client,
        pytest.raises(ListingError, match="Empty"),
    ):
        HTTPProvider("https://iffr.com/en/iffr/2025/tiger-competition", allow_live=True, client=client).load(
            year=2025, section="tiger-competition"
        )


def test_runtime_filtered_final_page_is_valid():
    page = ListingPage(
        "https://iffr.com/en/iffr/2025/cinema-regained/page/5",
        (
            '<ul data-component="list-films"><li data-component="teaser-film">'
            '<h3><a href="/en/iffr/2025/films/short">Short</a></h3>'
            '<p class="text-md font-bold">Director | 65\' | Serbia</p>'
            "</li></ul>"
        ),
    )
    report = _check_page(
        page,
        year=2025,
        section="cinema-regained",
        min_runtime=70,
    )
    assert report["cards"] == 1
    assert report["filtered"] == 1
