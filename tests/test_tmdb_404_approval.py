"""Issue #23 contract tests for a future approved-ID TMDB validation boundary.

These tests intentionally fail collection until cinefeedarr.approved_tmdb
provides validate_approved_tmdb_id(client, tmdb_id). No network is used.
"""
from unittest.mock import Mock

import httpx
import pytest

from cinefeedarr.approved_tmdb import validate_approved_tmdb_id


@pytest.mark.parametrize('tmdb_id', [999999999, 888888888])
def test_404_does_not_validate_approved_id(tmdb_id):
    client = Mock()
    client.get_movie.side_effect = httpx.HTTPStatusError(
        'Not Found',
        request=httpx.Request('GET', f'https://api.themoviedb.org/3/movie/{tmdb_id}'),
        response=httpx.Response(404),
    )
    assert validate_approved_tmdb_id(client, tmdb_id) is None
    client.get_movie.assert_called_once_with(tmdb_id)


def test_success_returns_metadata_for_matching_id():
    client = Mock()
    client.get_movie.return_value = {'id': 123456, 'title': 'Example Film'}
    assert validate_approved_tmdb_id(client, 123456) == {
        'id': 123456, 'title': 'Example Film'
    }


def test_mismatched_response_id_is_rejected():
    client = Mock()
    client.get_movie.return_value = {'id': 42, 'title': 'Wrong Film'}
    assert validate_approved_tmdb_id(client, 123456) is None


def test_malformed_response_is_rejected():
    client = Mock()
    client.get_movie.return_value = {'title': 'Missing ID'}
    assert validate_approved_tmdb_id(client, 123456) is None
