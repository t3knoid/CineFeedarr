from cinefeedarr.classify import is_foreign, is_independent
from cinefeedarr.config import DEFAULT_INDIE_DISTRIBUTORS, DEFAULT_MAJOR_STUDIOS, Settings
from cinefeedarr.sources.letterboxd import parse_film_page, parse_list_page, split_title_year
from cinefeedarr.tmdb import parse_movie, us_theatrical_date

LIST_HTML = """
<html><body><ul>
<li class="posteritem"><div class="react-component" data-component-class="LazyPoster"
  data-item-name="12 O&#039;Clock Boys (2013)" data-item-slug="12-oclock-boys" data-item-link="/film/12-oclock-boys/"
  data-item-full-display-name="12 O&#039;Clock Boys (2013)"
  data-postered-identifier='{&quot;lid&quot;:&quot;x&quot;,&quot;uid&quot;:&quot;film:125004&quot;,&quot;type&quot;:&quot;film&quot;}'></div></li>
<li class="posteritem"><div class="react-component" data-component-class="LazyPoster"
  data-item-name="Argentina, 1985 (2022)" data-item-slug="argentina-1985" data-item-link="/film/argentina-1985/"></div></li>
<li class="posteritem"><div class="react-component" data-item-name="No Year Film" data-item-slug="no-year-film"></div></li>
</ul>
<div class="pagination"><a class="next" href="/rundmc/list/angelika-film-center-ny-openings/page/2/">Older</a></div>
</body></html>
"""

FILM_HTML = """
<html><head><meta name="twitter:data2" content="4.29 out of 5"></head>
<body class="film backdropped" data-type="film" data-tmdb-type="movie" data-tmdb-id="76">
<a href="http://www.imdb.com/title/tt0112471/maindetails" data-track-action="IMDb">IMDb</a>
</body></html>
"""


def test_split_title_year():
    assert split_title_year("Argentina, 1985 (2022)") == ("Argentina, 1985", 2022)
    assert split_title_year("No Year") == ("No Year", None)


def test_parse_list_page():
    page = parse_list_page(LIST_HTML, "https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/")
    assert [e.external_id for e in page.entries] == ["12-oclock-boys", "argentina-1985", "no-year-film"]
    first = page.entries[0]
    assert (first.title, first.year) == ("12 O'Clock Boys", 2013)
    assert first.payload["letterboxd_id"] == 125004
    assert first.payload["url"] == "https://letterboxd.com/film/12-oclock-boys/"
    assert page.entries[2].year is None
    assert page.next_url == "https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/page/2/"


def test_parse_film_page():
    hint = parse_film_page(FILM_HTML)
    assert (hint.tmdb_id, hint.imdb_id, hint.rating) == (76, "tt0112471", 4.29)


def test_parse_film_page_tv_is_ignored():
    hint = parse_film_page('<body data-tmdb-type="tv" data-tmdb-id="5"></body>')
    assert hint.tmdb_id is None


def test_us_theatrical_date_prefers_earliest_limited_or_theatrical():
    rd = {
        "results": [
            {"iso_3166_1": "FR", "release_dates": [{"type": 3, "release_date": "1994-01-01T00:00:00.000Z"}]},
            {
                "iso_3166_1": "US",
                "release_dates": [
                    {"type": 1, "release_date": "1994-09-01T00:00:00.000Z"},  # premiere: ignored
                    {"type": 3, "release_date": "1995-02-10T00:00:00.000Z"},
                    {"type": 2, "release_date": "1995-01-27T00:00:00.000Z"},
                ],
            },
        ]
    }
    assert us_theatrical_date(rd).isoformat() == "1995-01-27"


def test_parse_movie():
    m = parse_movie(
        {
            "id": 76,
            "imdb_id": "tt0112471",
            "title": "Before Sunrise",
            "original_title": "Before Sunrise",
            "release_date": "1995-01-27",
            "original_language": "en",
            "origin_country": ["US"],
            "production_companies": [{"name": "Castle Rock Entertainment"}],
            "genres": [{"id": 10749, "name": "Romance"}, {"id": 18, "name": "Drama"}],
            "vote_average": 7.9,
            "vote_count": 5000,
            "keywords": {"keywords": [{"name": "vienna"}]},
            "release_dates": {"results": []},
        }
    )
    assert m.year == 1995 and m.genres == [(10749, "Romance"), (18, "Drama")]
    assert m.keywords == ["vienna"] and m.us_release_date is None


def test_is_foreign():
    assert is_foreign("fr", ["FR"])
    assert is_foreign("en", ["IE"])  # English-language Irish film: no US/UK origin
    assert not is_foreign("en", ["US", "FR"])
    assert not is_foreign("en", [])


def test_is_independent():
    indie, majors = DEFAULT_INDIE_DISTRIBUTORS, DEFAULT_MAJOR_STUDIOS
    assert is_independent(["independent film"], ["Warner Bros. Pictures"], indie, majors)
    assert is_independent([], ["Sony Pictures Classics"], indie, majors)  # beats the "Sony Pictures" major
    assert not is_independent([], ["Columbia Pictures", "Sony Pictures"], indie, majors)
    assert is_independent([], ["Castle Rock Entertainment"], indie, majors)
    assert not is_independent([], [], indie, majors)


def test_indie_lists_env_extend_and_replace():
    s = Settings(indie_distributors="Tiny Films, Other Co", indie_lists_mode="extend")
    assert "A24" in s.indie_distributor_list and "Tiny Films" in s.indie_distributor_list
    s = Settings(indie_distributors="Tiny Films", indie_lists_mode="replace")
    assert s.indie_distributor_list == ["Tiny Films"]
    s = Settings(major_studios="Mega Corp", indie_lists_mode="replace")
    assert s.major_studio_list == ["Mega Corp"]


def _page(slugs, next_page=None, last=3):
    items = "".join(f'<li><div data-item-name="{s} (2000)" data-item-slug="{s}"></div></li>' for s in slugs)
    pages = "".join(f'<li class="paginate-page"><a href="/l/page/{n}/">{n}</a></li>' for n in range(1, last + 1))
    nxt = f'<a class="next" href="/l/page/{next_page}/">Next</a>' if next_page else ""
    return f"<html><body><ul>{items}</ul><div>{pages}{nxt}</div></body></html>"


class _FakeResp:
    def __init__(self, text):
        self.text, self.status_code = text, 200

    def raise_for_status(self):
        pass


class _FakeClient:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url, **kw):
        self.calls.append(url)
        return _FakeResp(self.pages[url])


def test_letterboxd_full_and_incremental_walks():
    from cinefeedarr.sources.letterboxd import LetterboxdListSource

    base = "https://letterboxd.com/l/"
    pages = {
        base: _page(["a", "b"], next_page=2),
        base + "page/2/": _page(["c", "d"], next_page=3),
        base + "page/3/": _page(["e", "new"]),
    }
    client = _FakeClient(pages)
    src = LetterboxdListSource(base, client)
    assert [e.external_id for e in src.iter_entries("full", set())] == ["a", "b", "c", "d", "e", "new"]
    client.calls.clear()
    # incremental: newest films are appended at the end; walk back until a page has nothing new
    got = [e.external_id for e in src.iter_entries("incremental", {"a", "b", "c", "d", "e"})]
    assert got == ["e", "new", "c", "d"]
    assert client.calls == [base, base + "page/3/", base + "page/2/"]
