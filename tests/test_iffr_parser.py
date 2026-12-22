"""Offline tests for the validated IFFR POC parser used by IFFRSource.

The old parse_iffr_page API belonged to the superseded adapter scaffold.
"""
from cinefeedarr.research.iffr.iffr_poc import parse_listing
from cinefeedarr.sources.iffr import IFFRSource


def _card(title: str, href: str, metadata: str) -> str:
    return (f'<li data-component="teaser-film"><h3><a href="{href}">{title}</a></h3>'
            f'<p class="text-md font-bold">{metadata}</p></li>')


def test_parser_runtime_filter_and_missing_director():
    html = ('<ul data-component="list-films">'
            + _card('Film A', '/en/film/a', "95' | Serbia | World premiere")
            + _card('Film B', '/en/film/b', "Director B | 55' | France")
            + '</ul>')
    films, report = parse_listing(html, year=2025, section_slug='tiger-competition', min_runtime=70)
    assert report['cards'] == 2
    assert len(films) == 1
    assert films[0].title == 'Film A'
    assert films[0].director == ''
    assert films[0].country == 'Serbia'
    assert films[0].runtime_minutes == 95
    assert films[0].premiere == 'World premiere'
    assert films[0].source_url.endswith('/en/film/a')


def test_parser_reports_missing_metadata_without_crashing():
    html = '<ul data-component="list-films"><li data-component="teaser-film"><h3>Missing link</h3></li></ul>'
    films, report = parse_listing(html, year=2025, section_slug='tiger-competition')
    assert films == []
    assert report['cards'] == 1
    assert len(report['skipped']) == 1


def test_adapter_exposes_source_protocol():
    assert callable(IFFRSource.iter_entries)
    assert callable(IFFRSource.match_hint)
