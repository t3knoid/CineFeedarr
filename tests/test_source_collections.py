"""Issue #23 source-to-collection configuration tests."""

import pytest

from cinefeedarr.source_collections import (
    collection_for_source,
    iffr_collection_slug,
    source_collection_map,
)


def test_defaults_preserve_angelika_and_assign_iffr():
    mapping = source_collection_map("")
    assert mapping["letterboxd"] == "angelika"
    assert mapping["iffr"] == "international-arthouse"


def test_custom_mapping_overrides_and_adds_sources():
    mapping = source_collection_map('{"iffr":"festival","criterion":"criterion"}')
    assert mapping == {"letterboxd": "angelika", "iffr": "festival", "criterion": "criterion"}


def test_environment_configuration(monkeypatch):
    monkeypatch.setenv("SOURCE_COLLECTIONS_JSON", '{"iffr":"international-arthouse"}')
    assert collection_for_source("iffr") == "international-arthouse"


@pytest.mark.parametrize(
    "invalid",
    [
        "[]",
        '{"iffr":null}',
        '{"bad source":"festival"}',
        '{"iffr":"Bad Slug"}',
        "{broken",
    ],
)
def test_invalid_configuration_is_rejected(invalid):
    with pytest.raises((ValueError, TypeError)):
        source_collection_map(invalid)


def test_unknown_source_fails_closed():
    with pytest.raises(ValueError, match="No collection mapping"):
        collection_for_source("unknown", source_collection_map(""))


def test_iffr_collection_slug_distinguishes_edition_and_section():
    assert iffr_collection_slug(2025, "tiger-competition") == "iffr-2025-tiger-competition"
