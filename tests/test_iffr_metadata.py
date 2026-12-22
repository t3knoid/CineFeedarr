"""Compare production IFFR parsing with the verified research JSON baseline.

Install under tests/test_iffr_metadata.py. Keep the baseline JSON in
 tests/fixtures/iffr/iffr_candidates.json.
"""
import json
from pathlib import Path

from cinefeedarr.sources.iffr import IFFRSource

FIXTURES = Path(__file__).parent / 'fixtures' / 'iffr'


def test_iffr_metadata_matches_research_baseline():
    baseline = json.loads((FIXTURES / 'iffr_candidates.json').read_text(encoding='utf-8-sig'))
    adapter = IFFRSource(
        [FIXTURES / 'tiger-2025.html', FIXTURES / 'tiger-2025-page-2.html'],
        festival_year=2025, festival_section='tiger-competition', min_runtime=70,
    )
    entries = list(adapter.iter_entries('full', set()))
    expected = {row['source_url']: row for row in baseline}
    actual = {entry.payload['url']: entry for entry in entries}
    assert len(baseline) == len(expected) == 14, 'Baseline must contain 14 unique URLs'
    assert len(entries) == len(actual) == 14, 'Adapter must return 14 unique URLs'
    assert actual.keys() == expected.keys(), (
        f'Missing URLs: {sorted(expected.keys() - actual.keys())}; '
        f'Unexpected URLs: {sorted(actual.keys() - expected.keys())}'
    )
    differences = []
    for url, row in expected.items():
        entry = actual[url]
        checks = {
            'title': (entry.title, row['title']),
            'director': (entry.payload.get('director') or '', row['director'] or ''),
            'country': (entry.payload.get('country'), row['country']),
            'runtime_minutes': (entry.payload.get('runtime_minutes'), row['runtime_minutes']),
            'festival_year': (entry.payload.get('festival_year'), row['festival_year']),
            'festival_section': (entry.payload.get('festival_section'), 'tiger-competition'),
            'premiere': (entry.payload.get('premiere'), row['premiere']),
            'release_year': (entry.year, row['release_year']),
        }
        for field, (got, want) in checks.items():
            if got != want:
                differences.append(f'{row["title"]}: {field}: got {got!r}, expected {want!r}')
    assert not differences, '\n' + '\n'.join(differences)
