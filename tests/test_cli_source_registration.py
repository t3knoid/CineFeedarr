"""Deterministic Issue #23 CLI/source-registry tests; no network or DB writes."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from cinefeedarr import __main__ as cli
from cinefeedarr.source_registry import selected_sources


def settings(**kw):
    defaults = dict(iffr_fixture_paths='', iffr_festival_year=2025,
                    iffr_festival_section='tiger-competition', iffr_min_runtime=70,
                    letterboxd_list_url='https://example.invalid/list',
                    user_agent='test', letterboxd_request_delay=0)
    return SimpleNamespace(**(defaults | kw))


def test_iffr_is_opt_in_and_requires_fixtures():
    assert list(selected_sources(settings(), ['letterboxd'])) == ['letterboxd']
    # Production IFFR no longer requires fixture paths.
    from cinefeedarr.iffr_listing_providers import HTTPProvider
    configured = settings(iffr_listing_url='https://iffr.com/en/iffr/2025/tiger-competition',
                          iffr_request_delay_seconds=0, iffr_timeout_seconds=5,
                          iffr_max_pages=2)
    assert isinstance(selected_sources(configured, ['iffr'])['iffr'].provider, HTTPProvider)


def test_missing_fixture_fails_closed(tmp_path):
    with pytest.raises(ValueError, match='missing'):
        selected_sources(settings(iffr_fixture_paths=str(tmp_path / 'missing.html')), ['iffr'])


def test_fixture_constructor_uses_config(tmp_path):
    one, two = tmp_path / 'one.html', tmp_path / 'two.html'
    one.write_text('<html></html>')
    two.write_text('<html></html>')
    adapter = selected_sources(settings(iffr_fixture_paths=f'{one},{two}',
                       iffr_festival_year=2024, iffr_min_runtime=80), ['iffr'])['iffr']
    assert adapter.pages == [one, two]
    assert adapter.festival_year == 2024
    assert adapter.festival_section == 'tiger-competition'
    assert adapter.min_runtime == 80


def test_invalid_source_rejected():
    with pytest.raises(ValueError, match='Unknown'):
        selected_sources(settings(), ['unregistered'])


def test_legacy_sync_uses_original_pipeline(monkeypatch):
    monkeypatch.setattr(cli, '_setup', lambda: None)
    from cinefeedarr import db, sync
    monkeypatch.setattr(db, 'get_engine', lambda: Mock())
    legacy = Mock()
    legacy.run.return_value = SimpleNamespace(status='ok', added=1, updated=0, failed=0, error=None)
    build = Mock(return_value=legacy)
    monkeypatch.setattr(sync, 'build_pipeline', build)
    assert cli.main(['sync']) == 0
    assert build.call_args.kwargs == {'with_source': True}


def test_explicit_iffr_uses_registry_and_runner(monkeypatch, tmp_path):
    from cinefeedarr import db, sync, source_registry
    monkeypatch.setattr(cli, '_setup', lambda: None)
    monkeypatch.setattr(db, 'get_engine', lambda: Mock())
    fake = object()
    monkeypatch.setattr(source_registry, 'selected_sources', lambda s, names: {'iffr': fake})
    runner = Mock()
    runner.run.return_value = [SimpleNamespace(source='iffr', status='ok', run=SimpleNamespace(added=0, updated=0, failed=0), error=None)]
    build = Mock(return_value=runner)
    monkeypatch.setattr(sync, 'build_pipeline', build)
    assert cli.main(['sync', '--source', 'iffr']) == 0
    assert build.call_args.kwargs == {'sources': {'iffr': fake}}
    runner.run.assert_called_once_with('incremental')


def test_all_sources_requires_iffr_config(monkeypatch):
    from cinefeedarr import db
    monkeypatch.setattr(cli, '_setup', lambda: None)
    monkeypatch.setattr(db, 'get_engine', lambda: Mock())
    # Default config has no IFFR paths; explicitly requesting all fails closed.
    monkeypatch.setenv('IFFR_FIXTURE_PATHS', 'missing-iffr-fixture.html')
    from cinefeedarr.config import get_settings
    get_settings.cache_clear()
    try:
        assert cli.main(['sync', '--all-sources']) == 2
    finally:
        get_settings.cache_clear()
