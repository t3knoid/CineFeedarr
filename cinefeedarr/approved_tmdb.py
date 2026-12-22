"""Validate an explicitly approved TMDB movie ID without modifying storage.

The caller supplies an existing TMDB client exposing get_movie(tmdb_id).
A 404 means the movie is unavailable; other HTTP failures propagate.
"""

import httpx


def validate_approved_tmdb_id(client, tmdb_id: int):
    """Return matching movie metadata or None for a missing/invalid movie."""
    if type(tmdb_id) is not int or tmdb_id <= 0:
        return None
    try:
        movie = client.get_movie(tmdb_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return None
        raise
    if not isinstance(movie, dict):
        return None
    if type(movie.get('id')) is not int or movie['id'] != tmdb_id:
        return None
    if not isinstance(movie.get('title'), str) or not movie['title'].strip():
        return None
    return movie
