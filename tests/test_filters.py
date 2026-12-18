import pytest

from cinefeedarr import catalog as cat
from cinefeedarr.filters import FilterError, parse_filters


def titles(page):
    return [m.title for m in page.movies]


def search(session, settings, query=None, preset=None, acclaimed=True):
    p = cat.get_preset(session, preset) if preset else None
    return cat.search(session, settings, query or {}, preset=p, default_acclaimed=acclaimed, max_limit=1000, default_limit=1000)


def test_parse_filters_rejects_unknown():
    with pytest.raises(FilterError, match="unknown parameter"):
        parse_filters({"min_ratign": "7"})


def test_parse_filters_csv_and_validation():
    f = parse_filters({"genres": "drama, thriller", "language": "FR,ko", "country": "fr"})
    assert f.genres == ["drama", "thriller"] and f.language == ["fr", "ko"] and f.country == ["FR"]
    with pytest.raises(FilterError):
        parse_filters({"sort": "bogus"})
    with pytest.raises(FilterError):
        parse_filters({"min_rating": "11"})


def test_acclaimed_default_and_override(catalog, settings_env):
    names = titles(search(catalog, settings_env))
    assert "Weak Film" not in names and "Obscure Gem" not in names and "Excluded Film" not in names
    assert "Pulp Fiction" in names
    # explicit thresholds replace the acclaim defaults
    names = titles(search(catalog, settings_env, {"min_votes": "10", "min_rating": "9"}))
    assert names == ["Obscure Gem"]
    # acclaimed=false: everything visible
    assert len(search(catalog, settings_env, {"acclaimed": "false"}).movies) == 10


def test_weighted_rating_ranks_by_votes(catalog, settings_env):
    page = search(catalog, settings_env, {"min_votes": "0", "min_rating": "0", "sort": "-weighted_rating"})
    names = titles(page)
    # 9.2 with 40 votes must not outrank 8.5 with 28,000 votes
    assert names.index("Pulp Fiction") < names.index("Obscure Gem")


def test_genre_filters(catalog, settings_env):
    assert set(titles(search(catalog, settings_env, {"genres": "romance"}))) == {"Before Sunrise", "Amélie"}
    assert titles(search(catalog, settings_env, {"genres": "comedy,romance", "genre_mode": "all"})) == ["Amélie"]
    names = titles(search(catalog, settings_env, {"exclude_genres": "Thriller"}))
    assert "Pulp Fiction" not in names and "Parasite" not in names
    assert titles(search(catalog, settings_env, {"genres": "99"})) == ["No IMDb"]  # by TMDB genre id


def test_language_country_foreign(catalog, settings_env):
    assert titles(search(catalog, settings_env, {"language": "fr"})) == ["Amélie"]
    assert titles(search(catalog, settings_env, {"country": "KR"})) == ["Parasite"]
    assert set(titles(search(catalog, settings_env, {"foreign": "true"}))) == {"Amélie", "Parasite"}


def test_date_and_year_filters(catalog, settings_env):
    names = titles(search(catalog, settings_env, {"date_from": "2015-01-01", "date_to": "2015-12-31"}))
    assert names == ["Old Classic Reissue"]
    names = titles(search(catalog, settings_env, {"year_from": "1990", "year_to": "1999", "sort": "year"}))
    assert names == ["Pulp Fiction", "Before Sunrise"]


def test_presets(catalog, settings_env):
    top = search(catalog, settings_env, preset="angelika-top-100")
    assert titles(top)[0] == "Pulp Fiction"
    assert "Recent Hit" not in titles(top)  # 900 votes < 1000
    # B: by release year 1990-2009 (Old Classic Reissue played in 2015 but is a 1960 film)
    b = titles(search(catalog, settings_env, preset="angelika-90s-2000s"))
    assert set(b) == {"Pulp Fiction", "Before Sunrise", "Amélie", "No IMDb"}
    # C: last 5 years by engagement date, 500+ votes, newest first; low-vote recent film excluded
    c = titles(search(catalog, settings_env, preset="angelika-last-5-years"))
    assert c == ["Recent Hit", "Parasite"]
    d = titles(search(catalog, settings_env, preset="angelika-foreign-indie"))
    assert "Pulp Fiction" not in d and {"Amélie", "Parasite", "Before Sunrise"} <= set(d)


def test_preset_with_extra_filters(catalog, settings_env):
    names = titles(search(catalog, settings_env, {"genres": "romance"}, preset="angelika-top-100"))
    assert set(names) == {"Before Sunrise", "Amélie"}


def test_preset_limit_caps_total(catalog, settings_env):
    from cinefeedarr.models import Preset

    p = catalog.get(Preset, "angelika-top-100")
    p.filter_json = {**p.filter_json, "limit": 2}
    catalog.commit()
    page = search(catalog, settings_env, preset="angelika-top-100")
    assert page.total == 2 and len(page.movies) == 2
    page = cat.search(catalog, settings_env, {"offset": 1}, preset=p, default_acclaimed=True, max_limit=50, default_limit=50)
    assert len(page.movies) == 1
