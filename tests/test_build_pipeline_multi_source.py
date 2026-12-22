"""Issue #23 Phase 2B: real build_pipeline registration and legacy compatibility."""
from types import SimpleNamespace

import pytest

from cinefeedarr.multi_source import MultiSourceRunner
from cinefeedarr.sync import SyncPipeline, build_pipeline


class StubSource:
    def __init__(self, name):
        self.name = name
    def iter_entries(self, mode, known_ids):
        return iter(())
    def match_hint(self, entry):
        raise AssertionError('Not needed by registry test')


@pytest.fixture
def settings():
    return SimpleNamespace(tmdb_api_key='', user_agent='CineFeedarr test',
                           tmdb_request_delay=0, letterboxd_request_delay=0,
                           letterboxd_list_url='https://letterboxd.com/example/list/example/')


def test_legacy_build_pipeline_keeps_single_source_contract(settings):
    pipeline = build_pipeline(lambda: None, settings=settings, with_source=False)
    assert isinstance(pipeline, SyncPipeline)
    assert pipeline.source is None


def test_explicit_sources_build_independent_sync_pipelines(settings):
    letterboxd = StubSource('letterboxd')
    iffr = StubSource('iffr')
    runner = build_pipeline(lambda: None, settings=settings,
                            sources={'letterboxd': letterboxd, 'iffr': iffr})
    assert isinstance(runner, MultiSourceRunner)
    assert list(runner.factories) == ['letterboxd', 'iffr']
    assert runner.factories['letterboxd']().source is letterboxd
    assert runner.factories['iffr']().source is iffr
    assert runner.factories['letterboxd']() is not runner.factories['letterboxd']()


def test_explicit_registry_rejects_duplicate_or_mismatched_names(settings):
    with pytest.raises(ValueError):
        build_pipeline(lambda: None, settings=settings, sources={})
    with pytest.raises(ValueError):
        build_pipeline(lambda: None, settings=settings, sources={'wrong': StubSource('iffr')})
    with pytest.raises(ValueError):
        build_pipeline(lambda: None, settings=settings,
                       sources={'iffr': StubSource('iffr'), 'other': StubSource('iffr')})
