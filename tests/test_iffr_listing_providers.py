import httpx
import pytest

from cinefeedarr.iffr_listing_providers import FixtureProvider, HTTPProvider, ListingError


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
