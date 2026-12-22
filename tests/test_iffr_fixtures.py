def test_real_iffr_fixtures():
    from pathlib import Path
    from cinefeedarr.sources.iffr import IFFRSource

    fixtures = Path(__file__).parent / "fixtures" / "iffr"

    adapter = IFFRSource(
        pages=[
            fixtures / "tiger-2025.html",
            fixtures / "tiger-2025-page-2.html",
        ],
        festival_year=2025,
        festival_section="tiger-competition",
        min_runtime=70,
    )

    entries = list(adapter.iter_entries("full", set()))

    assert len(entries) == 14

    urls = [entry.external_id for entry in entries]
    assert len(urls) == len(set(urls))

    for entry in entries:
        assert entry.title
        assert entry.source == "iffr"
        assert entry.payload["festival_year"] == 2025
        assert entry.payload["festival_section"] == "tiger-competition"