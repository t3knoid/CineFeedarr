"""Issue #23: offline source contract and Angelika compatibility checks."""

import pytest

from cinefeedarr.sources.base import SourceEntry
from cinefeedarr.sources.source_normalization import COMMON_FIELDS, normalize_entry


def test_letterboxd_payload_and_identity_survive_normalization():
    entry = SourceEntry(
        source="letterboxd",
        external_id="film-123",
        title=" Film ",
        year=2024,
        payload={"url": "https://letterboxd.com/film/example/", "letterboxd_slug": "example", "rating": 4.1},
    )
    normalized = normalize_entry(entry)
    assert (normalized.source, normalized.external_id, normalized.title, normalized.year) == (
        "letterboxd",
        "film-123",
        "Film",
        2024,
    )
    assert normalized.payload["letterboxd_slug"] == "example"
    assert normalized.payload["rating"] == 4.1
    assert normalized.payload["url"] == entry.payload["url"]
    assert entry.title == " Film "
    assert "director" not in entry.payload


def test_iffr_metadata_and_provenance_are_preserved():
    entry = SourceEntry(
        source="iffr",
        external_id="https://iffr.com/en/film/example",
        title="Example",
        year=None,
        payload={
            "source_url": "https://iffr.com/en/film/example",
            "director": None,
            "country": "Serbia",
            "runtime_minutes": 100,
            "festival_year": 2025,
            "festival_section": "tiger-competition",
            "premiere": "World premiere",
        },
    )
    result = normalize_entry(entry)
    assert result.payload["url"] == entry.payload["source_url"]
    assert result.payload["source_url"] == entry.payload["source_url"]
    assert result.payload["director"] is None
    assert result.payload["runtime_minutes"] == 100
    assert result.payload["festival_year"] == 2025
    assert set(COMMON_FIELDS).issubset(result.payload)
    assert result.payload.get("tmdb_id") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"source": ""},
        {"external_id": " "},
        {"title": ""},
        {"payload": {"runtime_minutes": "100"}},
        {"payload": {"festival_year": True}},
    ],
)
def test_invalid_source_data_is_rejected(changes):
    fields = dict(source="iffr", external_id="film-1", title="Film", year=None, payload={})
    fields.update(changes)
    with pytest.raises(ValueError):
        normalize_entry(SourceEntry(**fields))


def test_normalization_is_idempotent():
    entry = SourceEntry(source="iffr", external_id="film-1", title="Film", year=None, payload={})
    assert normalize_entry(normalize_entry(entry)) == normalize_entry(entry)


def test_iffr_multi_collection_lists_are_normalized():
    entry = SourceEntry(
        source="iffr",
        external_id="https://iffr.com/en/iffr/2025/films/example",
        title="Example",
        year=None,
        payload={
            "festival_years": [2025],
            "festival_sections": ["tiger-competition", "harbour"],
            "source_collections": ["Tiger Competition", "Harbour"],
            "synopsis": "A synopsis.",
        },
    )
    normalized = normalize_entry(entry)
    assert normalized.payload["festival_years"] == [2025]
    assert normalized.payload["festival_sections"] == ["tiger-competition", "harbour"]
    assert normalized.payload["source_collections"] == ["Tiger Competition", "Harbour"]
    assert normalized.payload["synopsis"] == "A synopsis."
