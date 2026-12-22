"""Deterministic Issue #23 CLI/source-registry tests; no network or DB writes."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from cinefeedarr import __main__ as cli
from cinefeedarr.source_registry import selected_sources


def settings(**kw):
    defaults = dict(
        iffr_fixture_paths="",
        iffr_festival_year=2025,
        iffr_festival_section="tiger-competition",
        iffr_min_runtime=70,
        letterboxd_list_url="https://example.invalid/list",
        user_agent="test",
        letterboxd_request_delay=0,
    )
    return SimpleNamespace(**(defaults | kw))


def test_iffr_is_opt_in_and_requires_fixtures():
    assert list(selected_sources(settings(), ["letterboxd"])) == ["letterboxd"]
    # Production IFFR no longer requires fixture paths.
    from cinefeedarr.iffr_listing_providers import BrowserProvider

    configured = settings(
        iffr_listing_url="https://iffr.com/en/iffr/2025/tiger-competition",
        iffr_request_delay_seconds=0,
        iffr_timeout_seconds=5,
        iffr_max_pages=2,
    )
    assert isinstance(selected_sources(configured, ["iffr"])["iffr"].provider, BrowserProvider)


def test_missing_fixture_fails_closed(tmp_path):
    with pytest.raises(ValueError, match="missing"):
        selected_sources(settings(iffr_fixture_paths=str(tmp_path / "missing.html")), ["iffr"])


def test_fixture_constructor_uses_config(tmp_path):
    one, two = tmp_path / "one.html", tmp_path / "two.html"
    one.write_text("<html></html>")
    two.write_text("<html></html>")
    adapter = selected_sources(
        settings(iffr_fixture_paths=f"{one},{two}", iffr_festival_year=2024, iffr_min_runtime=80), ["iffr"]
    )["iffr"]
    assert adapter.pages == [one, two]
    assert adapter.festival_year == 2024
    assert adapter.festival_section == "tiger-competition"
    assert adapter.min_runtime == 80


def test_multiple_iffr_editions_and_sections_use_section_providers(tmp_path):
    tiger = tmp_path / "tiger.html"
    harbour = tmp_path / "harbour.html"
    tiger.write_text("<html></html>")
    harbour.write_text("<html></html>")
    adapter = selected_sources(
        settings(
            iffr_festival_years="2025,2026",
            iffr_festival_sections="tiger-competition,harbour",
            iffr_fixture_paths_json=json.dumps(
                {
                    "tiger-competition": str(tiger),
                    "harbour": str(harbour),
                }
            ),
        ),
        ["iffr"],
    )["iffr"]
    assert adapter.festival_years == [2025, 2026]
    assert adapter.festival_sections == ["tiger-competition", "harbour"]
    assert set(adapter.providers) == {
        (2025, "tiger-competition"),
        (2025, "harbour"),
        (2026, "tiger-competition"),
        (2026, "harbour"),
    }


def test_invalid_source_rejected():
    with pytest.raises(ValueError, match="Unknown"):
        selected_sources(settings(), ["unregistered"])


def test_refresh_uses_original_source_free_pipeline(monkeypatch):
    monkeypatch.setattr(cli, "_setup", lambda: None)
    from cinefeedarr import db, sync

    monkeypatch.setattr(db, "get_engine", lambda: Mock())
    legacy = Mock()
    legacy.run.return_value = SimpleNamespace(status="ok", added=1, updated=0, failed=0, error=None)
    build = Mock(return_value=legacy)
    monkeypatch.setattr(sync, "build_pipeline", build)
    assert cli.main(["sync", "--refresh"]) == 0
    assert build.call_args.kwargs == {"with_source": False}


def test_default_sync_uses_all_registered_sources(monkeypatch):
    from cinefeedarr import db, source_registry, sync

    monkeypatch.setattr(cli, "_setup", lambda: None)
    monkeypatch.setattr(db, "get_engine", lambda: Mock())
    adapters = {"letterboxd": object(), "iffr": object()}
    selected = Mock(return_value=adapters)
    monkeypatch.setattr(source_registry, "selected_sources", selected)
    runner = Mock()
    runner.run.return_value = [
        SimpleNamespace(
            source="letterboxd",
            status="ok",
            run=SimpleNamespace(added=1, updated=0, failed=0, error=None),
            error=None,
        ),
        SimpleNamespace(
            source="iffr",
            status="ok",
            run=SimpleNamespace(added=1, updated=0, failed=0, error=None),
            error=None,
        ),
    ]
    build = Mock(return_value=runner)
    monkeypatch.setattr(sync, "build_pipeline", build)

    assert cli.main(["sync"]) == 0
    selected.assert_called_once()
    assert selected.call_args.args[1] == ["letterboxd", "iffr"]
    assert build.call_args.kwargs == {"sources": adapters}
    runner.run.assert_called_once_with("incremental")


def test_explicit_iffr_uses_registry_and_runner(monkeypatch, tmp_path):
    from cinefeedarr import db, source_registry, sync

    monkeypatch.setattr(cli, "_setup", lambda: None)
    monkeypatch.setattr(db, "get_engine", lambda: Mock())
    fake = object()
    monkeypatch.setattr(source_registry, "selected_sources", lambda s, names: {"iffr": fake})
    runner = Mock()
    runner.run.return_value = [
        SimpleNamespace(
            source="iffr", status="ok", run=SimpleNamespace(added=0, updated=0, failed=0), error=None
        )
    ]
    build = Mock(return_value=runner)
    monkeypatch.setattr(sync, "build_pipeline", build)
    assert cli.main(["sync", "--source", "iffr"]) == 0
    assert build.call_args.kwargs == {"sources": {"iffr": fake}}
    runner.run.assert_called_once_with("incremental")


def test_all_sources_requires_iffr_config(monkeypatch):
    from cinefeedarr import db

    monkeypatch.setattr(cli, "_setup", lambda: None)
    monkeypatch.setattr(db, "get_engine", lambda: Mock())
    # Default config has no IFFR paths; explicitly requesting all fails closed.
    monkeypatch.setenv("IFFR_FIXTURE_PATHS", "missing-iffr-fixture.html")
    from cinefeedarr.config import get_settings

    get_settings.cache_clear()
    try:
        assert cli.main(["sync", "--all-sources"]) == 2
    finally:
        get_settings.cache_clear()


def test_workflow_syncs_all_sources_from_iffr_snapshots():
    import yaml

    workflow = yaml.safe_load(
        (Path(__file__).parents[1] / ".github/workflows/build.yml").read_text(encoding="utf-8")
    )
    env = workflow["jobs"]["build"]["env"]
    sync_step = next(step for step in workflow["jobs"]["build"]["steps"] if step.get("name") == "Sync")
    assert "sync --all-sources --full" in sync_step["run"]
    assert "sync --all-sources" in sync_step["run"]
    sections = env["IFFR_FESTIVAL_SECTIONS"].split(",")
    assert sections == [
        "tiger-competition",
        "big-screen-competition",
        "bright-future",
        "harbour",
        "cinema-regained",
        "limelight",
        "tiger-short-competition",
        "short-mid-length",
    ]
    mapping = json.loads(env["IFFR_FIXTURE_PATHS_JSON"])
    assert set(mapping) == set(sections)
