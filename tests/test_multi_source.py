"""Issue #23: multi-source orchestration and Angelika regression tests."""
from types import SimpleNamespace

import pytest

from cinefeedarr.multi_source import MultiSourceRunner


def test_letterboxd_only_preserves_existing_pipeline_invocation():
    calls = []
    class ExistingPipeline:
        def run(self, mode='incremental'):
            calls.append(mode)
            return SimpleNamespace(status='ok')
    result = MultiSourceRunner({'letterboxd': ExistingPipeline}).run('full')
    assert calls == ['full']
    assert [(r.source, r.status) for r in result] == [('letterboxd', 'ok')]


def test_multiple_sources_are_sequential_and_independent():
    calls = []
    def factory(name):
        class Pipeline:
            def run(self, mode='incremental'):
                calls.append((name, mode))
                return SimpleNamespace(status='ok')
        return Pipeline
    results = MultiSourceRunner({
        'letterboxd': factory('letterboxd'), 'iffr': factory('iffr')
    }).run()
    assert calls == [('letterboxd', 'incremental'), ('iffr', 'incremental')]
    assert all(r.status == 'ok' for r in results)


def test_failed_source_does_not_prevent_angelika_source():
    calls = []
    class Broken:
        def run(self, mode='incremental'):
            raise RuntimeError('IFFR fixture unavailable')
    class Letterboxd:
        def run(self, mode='incremental'):
            calls.append('angelika')
            return SimpleNamespace(status='ok')
    results = MultiSourceRunner({'iffr': Broken, 'letterboxd': Letterboxd}).run()
    assert [(r.source, r.status) for r in results] == [('iffr', 'failed'), ('letterboxd', 'ok')]
    assert calls == ['angelika']


def test_pipeline_reported_failure_is_preserved():
    class Failed:
        def run(self, mode='incremental'):
            return SimpleNamespace(status='failed', error='sync rolled back')
    result = MultiSourceRunner({'iffr': Failed}).run()[0]
    assert result.status == 'failed'
    assert result.error == 'sync rolled back'


@pytest.mark.parametrize('mode', ['bad', '', None])
def test_invalid_mode_is_rejected(mode):
    with pytest.raises(ValueError):
        MultiSourceRunner({'letterboxd': lambda: None}).run(mode)
