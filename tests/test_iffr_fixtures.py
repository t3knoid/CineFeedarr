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


def test_iffr_source_merges_multiple_collection_memberships():
    from cinefeedarr.iffr_listing_providers import ListingPage

    html = (
        '<ul data-component="list-films"><li data-component="teaser-film">'
        '<h3><a href="/en/iffr/2025/films/example">Example</a></h3>'
        '<p class="text-md font-bold">Director | 90\u2019 | Netherlands | World premiere</p>'
        "</li></ul>"
    )

    class Provider:
        def load(self, **kwargs):
            return [ListingPage("https://iffr.com/example", html)]

    from cinefeedarr.sources.iffr import IFFRSource

    adapter = IFFRSource(
        festival_years=[2025],
        festival_sections=["tiger-competition", "harbour"],
        providers={
            (2025, "tiger-competition"): Provider(),
            (2025, "harbour"): Provider(),
        },
    )
    entries = list(adapter.iter_entries("full", set()))
    assert len(entries) == 1
    assert entries[0].payload["festival_sections"] == [
        "tiger-competition",
        "harbour",
    ]
    assert entries[0].payload["source_collections"] == [
        "Tiger Competition",
        "Harbour",
    ]


def test_iffr_source_accepts_runtime_filtered_page():
    from cinefeedarr.iffr_listing_providers import ListingPage
    from cinefeedarr.sources.iffr import IFFRSource

    class Provider:
        def load(self, **kwargs):
            return [
                ListingPage(
                    "https://iffr.com/en/iffr/2025/cinema-regained/page/5",
                    (
                        '<ul data-component="list-films"><li data-component="teaser-film">'
                        '<h3><a href="/en/iffr/2025/films/short">Short</a></h3>'
                        '<p class="text-md font-bold">Director | 65\' | Serbia</p>'
                        "</li></ul>"
                    ),
                )
            ]

    adapter = IFFRSource(
        festival_year=2025,
        festival_section="cinema-regained",
        min_runtime=70,
        provider=Provider(),
    )
    assert list(adapter.iter_entries("full", set())) == []
