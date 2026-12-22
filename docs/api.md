# API reference

CineFeedarr publishes its lists as Radarr feeds, static JSON files rebuilt daily, and one live endpoint for filtered queries. Nothing needs an account or key. Every JSON response allows cross-origin `GET` requests.

- [Data policy](#data-policy)
- [Radarr feeds](#radarr-feeds)
- [Static JSON files](#static-json-files)
- [Function endpoints](#function-endpoints)
- [Filter parameters](#filter-parameters)
- [Film object](#film-object)
- [Errors](#errors)
- [Versioning](#versioning)

Examples use `https://cinefeedarr.app`. A local `preview` answers the same paths at `http://localhost:8000`.

## Data policy

Feeds and JSON carry facts and ids only:

- the film's title and year as the source list gives them;
- the engagement date: when the film played in its collection;
- CineFeedarr's own foreign and independent labels;
- the lists (presets) the film is in;
- TMDB, IMDb and Letterboxd ids.

Ratings, vote counts, genres, overviews and posters come from TMDB, whose terms don't allow passing that data on. CineFeedarr uses it to filter and rank, and shows it only on its own pages. To get those details, look the film up with [TMDB's API](https://developer.themoviedb.org/) using `tmdb_id`. Every JSON file includes an `attribution` object with TMDB's notice and the source of each collection.

## Radarr feeds

| Path | For | Served by |
| --- | --- | --- |
| `/feeds/<preset>.rss` | Radarr **RSS List** | Static file |
| `/feeds/<preset>.json` | Radarr **StevenLu Custom** | Static file |
| `/feeds/<collection>.rss` | Collection-scoped RSS List | Static file |
| `/feeds/<collection>.json` | Collection-scoped StevenLu Custom | Static file |
| `/feeds/custom.rss?<filters>` | RSS List, any filter | Function |
| `/feeds/custom.json?<filters>` | StevenLu Custom, any filter | Function |

The presets are `angelika-top-100`, `angelika-90s-2000s`, `angelika-last-5-years` and `angelika-foreign-indie`; `/data/v1/presets.json` lists them with their definitions. Custom feeds take any [filter parameter](#filter-parameters), plus `preset=<slug>` to filter inside a list and `download=1` to get the file as an attachment named `cinefeedarr-custom-<date>.rss` or `.json`. Custom feeds hold at most 1,000 films. Feeds are cached for an hour.

Collection feeds are generated from source membership. In addition to `international-arthouse`, IFFR edition/section feeds use names such as `iffr-2025-tiger-competition` and `iffr-2025-harbour`. A movie may appear in the aggregate collection and one or more programme-section collections.

**RSS item:**

```xml
<item>
<title>Pulp Fiction (1994)</title>
<link>https://cinefeedarr.app/movies/680/</link>
<guid isPermaLink="false">tmdb-680</guid>
<tmdb:id>680</tmdb:id>
<tmdb:imdb_id>tt0110912</tmdb:imdb_id>
<description>Engagement date: 1994-10-14</description>
<pubDate>Fri, 14 Oct 1994 12:00:00 GMT</pubDate>
</item>
```

Radarr reads `Title (Year)` from `<title>`.

**StevenLu JSON:**

```json
[
  {"title": "Pulp Fiction", "imdb_id": "tt0110912"},
  {"title": "Life Is Beautiful", "imdb_id": "tt0118799"}
]
```

Radarr matches StevenLu entries by `imdb_id` and fetches the rest from TMDB itself. Films without an IMDb id are left out of the JSON feed but stay in the RSS feed.

## Static JSON files

Rebuilt with the site, under `/data/v1/`:

| File | Contents |
| --- | --- |
| `movies.json` | `generated_at`, `catalog_version`, `count`, and `movies`: every listed [film](#film-object), sorted by title |
| `presets.json` | `collections` (id, name, source), and `presets`: slug, collection, name, description, `filters`, `count`, `page_url`, `feeds` (`rss`, `json`) and `data_url` |
| `presets/<slug>.json` | One preset's fields as in `presets.json`, plus `movies` in list order |
| `genres.json` | `genres`: the genre names you can use in `genres` and `exclude_genres` |
| `status.json` | `version`, `catalog_version` (last sync), `built_at`, `movies_listed`, `movies_tracked`, and `sync_runs`: the last 10 syncs with `mode`, `status`, times, counts and `error` |

```bash
curl https://cinefeedarr.app/data/v1/presets/angelika-top-100.json
```

## Function endpoints

### `GET /api/v1/movies`

Filtered, sorted and paged films. Takes every [filter parameter](#filter-parameters) and `preset=<slug>` to filter inside a list. Unlike feeds, it returns all films by default; add `acclaimed=true` for the acclaim thresholds.

```bash
curl "https://cinefeedarr.app/api/v1/movies?genres=drama&language=fr&sort=-weighted_rating&limit=2"
```

```json
{
  "total": 29,
  "limit": 2,
  "offset": 0,
  "preset": null,
  "filters": {"genres": ["drama"], "language": ["fr"], "limit": 2},
  "catalog_version": "2026-12-18T08:41:46",
  "movies": [
    {"title": "The Intouchables", "year": 2011, "engagement_date": "2012-05-25", "is_foreign": true,
     "is_independent": true, "presets": ["angelika-top-100", "angelika-foreign-indie"],
     "tmdb_id": 77338, "imdb_id": "tt1675434", "letterboxd_slug": "the-intouchables",
     "page_url": "https://cinefeedarr.app/movies/77338/"}
  ],
  "attribution": {"tmdb": "This website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.", "...": "..."}
}
```

`limit` defaults to 50 and is capped at 200. Page with `offset`. A preset with a fixed size, such as `angelika-top-100`, caps `total` at its size.

### `GET /api/explore`

Used by the Explore page: returns the matching films as an HTML fragment, not data. It takes the same filters plus `page`. Use `/api/v1/movies` for data.

### `GET /api/internal/catalog-db`

For the next build only. Returns the gzipped database when the request's `X-Build-Token` header matches the Function's `BUILD_TOKEN`, compared in constant time. Every other request gets the same 404 as an unknown path.

## Filter parameters

The same parameters work on custom feeds, `/api/v1/movies` and Explore. With `preset`, they're layered over the preset's own definition.

| Parameter | Type | Example | Meaning |
| --- | --- | --- | --- |
| `date_from`, `date_to` | ISO date | `1990-01-01` | Engagement date range (see note below) |
| `last_years` | int 1–50 | `5` | Engagement date within the last N years (overrides `date_from`) |
| `year_from`, `year_to` | int | `1995` | Release year range |
| `min_rating`, `max_rating` | float 0–10 | `7.5` | TMDB vote average |
| `min_votes` | int | `1000` | TMDB vote count |
| `acclaimed` | bool | `false` | Apply the acclaim thresholds (default rating ≥ 7.0, votes ≥ 500) when `min_rating` or `min_votes` isn't given. Default: `true` on feeds and Explore, `false` on `/api/v1/movies`. |
| `genres` | comma-separated names or TMDB ids | `drama,thriller` | Films with any of these genres |
| `genre_mode` | `any` or `all` | `all` | Require all listed genres |
| `exclude_genres` | comma-separated | `horror` | Leave out films with these genres |
| `language` | ISO 639-1, comma-separated | `fr,ko` | Original language |
| `exclude_language` | ISO 639-1, comma-separated | `en` | Leave out these original languages |
| `country` | ISO 3166-1, comma-separated | `FR,JP` | Origin country |
| `foreign` | bool | `true` | Not English-language, or no US/UK origin country |
| `independent` | bool | `true` | Independent (see [development.md](development.md#5-classify-and-date)) |
| `foreign_or_independent` | bool | `true` | Either of the two |
| `q` | string ≤ 200 | `linklater` | Search title and original title |
| `sort` | field, `-` for descending | `-tmdb_votes` | `weighted_rating` (default, descending), `tmdb_rating`, `tmdb_votes`, `date`, `year`, `title`, `popularity` |
| `limit` | int | `100` | Page size: up to 200 on `/api/v1/movies`, 1,000 on custom feeds |
| `offset` | int | `100` | Items to skip |

**Engagement date:** when a film played in its collection, such as its run at the Angelika. The Angelika's source list doesn't record when a film played, so this is its US limited or theatrical release date, falling back to the primary release date.

Booleans accept `true`/`false`, `1`/`0` and `yes`/`no`. Genre names are case-insensitive; `/data/v1/genres.json` lists them. Filters and sorting use TMDB data even though results don't include it.

## Film object

| Field | Type | Meaning |
| --- | --- | --- |
| `title` | string | Title as the source list gives it |
| `year` | int or null | Year as the source list gives it |
| `engagement_date` | ISO date or null | See the note above |
| `is_foreign`, `is_independent` | bool | CineFeedarr's labels |
| `presets` | list of slugs | The lists the film is in |
| `tmdb_id` | int | TMDB movie id |
| `imdb_id` | string or null | IMDb id |
| `letterboxd_slug` | string or null | `https://letterboxd.com/film/<slug>/` |
| `page_url` | URL | The film's CineFeedarr page |

## Errors

The Function answers errors with [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457) problem details and `Content-Type: application/problem+json`:

```json
{"type": "about:blank", "title": "Invalid filter", "status": 422,
 "detail": "unknown parameter(s): min_ratign. Valid: acclaimed, country, date_from, ..."}
```

| Status | When |
| --- | --- |
| 404 | Unknown endpoint or preset |
| 405 | A method other than `GET` or `HEAD` |
| 422 | Unknown or invalid filter parameter |

Static files that don't exist return the site's 404 page.

## Versioning

Paths carry a version (`/data/v1/`, `/api/v1/`). New fields may be added within a version; anything that would break a client goes into `v2` paths, with `v1` kept alongside it.
