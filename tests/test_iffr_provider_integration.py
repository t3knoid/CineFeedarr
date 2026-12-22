from types import SimpleNamespace

import pytest

from cinefeedarr.iffr_listing_providers import BrowserProvider, ListingError
from cinefeedarr.source_registry import selected_sources
from cinefeedarr.sources.iffr import IFFRSource


def config(**changes):
    base = dict(
        iffr_fixture_paths="",
        iffr_listing_url="https://iffr.com/en/iffr/2025/tiger-competition",
        iffr_request_delay_seconds=0,
        iffr_timeout_seconds=5,
        iffr_max_pages=2,
        iffr_festival_year=2025,
        iffr_festival_section="tiger-competition",
        iffr_min_runtime=70,
        user_agent="CineFeedarr test",
    )
    return SimpleNamespace(**(base | changes))


def test_browser_is_default_when_no_fixtures():
    source = selected_sources(config(), ["iffr"])["iffr"]
    assert isinstance(source.provider, BrowserProvider)
    assert source.provider.allow_live is True


def test_browser_registration_uses_same_adapter():
    source = selected_sources(config(), ["iffr"])["iffr"]
    assert isinstance(source, IFFRSource)
    assert isinstance(source.provider, BrowserProvider)
    assert source.provider.allow_live is True


def test_fixture_registration_remains_compatible(tmp_path):
    page = tmp_path / "page.html"
    page.write_text("fixture")
    source = selected_sources(config(iffr_fixture_paths=str(page)), ["iffr"])["iffr"]
    assert isinstance(source, IFFRSource)
    assert source.pages == [page]


def test_provider_failure_before_any_entries():
    class Broken:
        def load(self, **kwargs):
            raise ListingError("partial retrieval")

    source = IFFRSource(provider=Broken())
    with pytest.raises(ListingError, match="partial"):
        list(source.iter_entries("full", set()))


def test_letterboxd_only_never_constructs_iffr(monkeypatch):
    from cinefeedarr.sources.iffr import IFFRSource

    monkeypatch.setattr(
        IFFRSource, "__init__", lambda *a, **k: (_ for _ in ()).throw(AssertionError("IFFR constructed"))
    )
    cfg = config(letterboxd_list_url="https://example.invalid", user_agent="test", letterboxd_request_delay=0)
    assert list(selected_sources(cfg, ["letterboxd"])) == ["letterboxd"]
