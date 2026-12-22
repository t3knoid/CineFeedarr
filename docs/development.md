# Development

How the movie list is built, how the code is organized, and how to work on it.

- [Tech stack](#tech-stack)
- [How the movie list is generated](#how-the-movie-list-is-generated)
  - [1. Fetch the source list](#1-fetch-the-source-list)
  - [2. Match each new film to TMDB](#2-match-each-new-film-to-tmdb)
  - [3. Enrich from TMDB](#3-enrich-from-tmdb)
  - [4. Refresh stale TMDB data](#4-refresh-stale-tmdb-data)
  - [5. Classify and date](#5-classify-and-date)
  - [6. Apply overrides](#6-apply-overrides)
  - [7. Finish](#7-finish)
  - [8. Filter, rank and render (build and Function)](#8-filter-rank-and-render-build-and-function)
  - [9. Build, bundle and serve](#9-build-bundle-and-serve)
- [How the website is built](#how-the-website-is-built)
  - [Web page build flow](#web-page-build-flow)
  - [Web page components](#web-page-components)
  - [Adding a feed or collection to the website](#adding-a-feed-or-collection-to-the-website)
  - [Scalability assessment](#scalability-assessment)
- [Data model](#data-model)
- [Project layout](#project-layout)
- [Local setup, tests and linting](#local-setup-tests-and-linting)
- [Database migrations](#database-migrations)
- [Adding a source](#adding-a-source)
  - [Adding a collection](#adding-a-collection)
- [CI and deployment workflows](#ci-and-deployment-workflows)
- [Design notes](#design-notes)

## Tech stack

CineFeedarr is a set of Python commands that build a static site, plus one small Azure Function that answers the requests a static file can't: custom feeds, the filterable movie list and Explore results. There's no long-running server, front-end build, message queue or database server.

| Layer | Technology | Version tested | Used for |
| --- | --- | --- | --- |
| Language | Python | 3.12 (build), 3.11 (Function) | Everything; the package supports 3.11 and newer |
| Validation and settings | [Pydantic](https://docs.pydantic.dev/) and pydantic-settings | 2.14 / 2.16 | Filter parameters; configuration from environment variables |
| Database | SQLite | bundled with Python | Catalog, sync history, presets. WAL while building; a read-only, immutable copy in the Function |
| ORM | [SQLAlchemy](https://www.sqlalchemy.org/) | 2.1 | Models and query building |
| Migrations | [Alembic](https://alembic.sqlalchemy.org/) | 1.20 | Schema changes, applied whenever a command opens the database |
| HTTP client | [HTTPX](https://www.python-httpx.org/) | 0.29 | Letterboxd and HTTP-provider retrieval, TMDB API, `fetch-db` |
| Browser automation | [Playwright](https://playwright.dev/python/) | 1.66 | IFFR browser-provider retrieval through the persistent profile |
| HTML parsing | [Beautiful Soup](https://www.crummy.com/software/BeautifulSoup/) with Python's `html.parser` | 4.15 | Letterboxd and IFFR listing pages |
| Templates | [Jinja2](https://jinja.palletsprojects.com/) | 3.1 | Static pages, and Explore fragments rendered by the Function |
| Front-end interactivity | [htmx](https://htmx.org/), bundled in `cinefeedarr/static/` | 2.0.4 | Live Explore results without a JavaScript build |
| Styling | Plain CSS, light and dark mode | — | `cinefeedarr/static/style.css` |
| TMDB attribution | TMDB's "Alt short (blue)" logo from its [logos and attribution page](https://www.themoviedb.org/about/logos-attribution?language=en-US), bundled as `cinefeedarr/static/tmdb-logo.svg` | — | Footer of every page, beside TMDB's required notice (TMDB-2) |
| Config files | PyYAML | 6.0 | `data/overrides.yaml` |
| Local preview | Python's `http.server` | standard library | `preview`: static files plus the Function's routes |
| Function | [Azure Functions](https://learn.microsoft.com/azure/azure-functions/) Python v1 model (`function.json`), managed by Static Web Apps | Python 3.11 | `/api/*` |
| Deploy | [Static Web Apps CLI](https://azure.github.io/static-web-apps-cli/), run through `npx` | 2.x | `deploy` |
| Tests | [pytest](https://docs.pytest.org/) and [respx](https://lundberg.github.io/respx/) | 9.2 / 0.23 | Test suite; respx and HTTPX mock transports replace network calls |
| Lint and format | [Ruff](https://docs.astral.sh/ruff/) | 0.17 | `ruff check` and `ruff format`, configured in `pyproject.toml` |
| CI/CD | GitHub Actions | — | Tests on 3.11 and 3.12; scheduled build and deploy |
| Hosting | Azure Static Web Apps, Free plan | — | Static files, the Function and `cinefeedarr.app` |

External services:

| Service | Access | Used for |
| --- | --- | --- |
| [Letterboxd](https://letterboxd.com/) | Public HTML pages, scraped at 1 request/second | The list of films that played at the Angelika |
| [IFFR](https://iffr.com/) | Public HTML listings, saved fixtures or browser retrieval | International & Arthouse festival films |
| [TMDB API v3](https://developer.themoviedb.org/) | Free API key or read access token | Ratings, votes, genres, release dates, posters, IMDb ids |
| [Azure Static Web Apps](https://learn.microsoft.com/azure/static-web-apps/) | Deployment token | Hosting |

Minimum versions are in [requirements.txt](../requirements.txt) (build), [cinefeedarr/function/requirements.txt](../cinefeedarr/function/requirements.txt) (the Function) and [requirements-dev.txt](../requirements-dev.txt) (tests and lint). The "Version tested" column is what the test suite last passed with.

## How the movie list is generated

A list goes through two stages. A **sync** builds and maintains the catalog in the database. The **build** filters, ranks and renders it into static files, and the Function does the same for custom filters on request. Both run on a schedule; the Function runs on every custom feed poll, movie list call or Explore change.

```mermaid
flowchart LR
    subgraph sync["Sync (scheduled)"]
        direction LR
        adapters["Source adapters<br/>Letterboxd, IFFR"] --> normalize["Normalize SourceEntry"]
        normalize --> records[("source_records")]
        records --> match{"Source-aware TMDB matching"}
        exact["Trusted source ids / approvals"] -.-> match
        candidates["Metadata-aware candidates"] -.-> review[("match_candidates")]
        match --> enrich["Enrich from TMDB"]
        enrich --> movies[("movies, genres, engagements")]
        movies --> classify["Classify foreign / independent<br/>and set engagement date"]
        classify --> overrides["Apply overrides"]
        movies --> memberships[("collection_memberships")]
    end
    subgraph request["Build (presets) and Function (custom filters)"]
        direction LR
        params["Preset + filter parameters"] --> filter["SQL filter"]
        filter --> rank["Weighted-rating sort"]
        rank --> render["Pages / RSS / StevenLu / JSON"]
    end
    overrides --> catalog[("Catalog")]
    catalog --> filter
```

The sync is `SyncPipeline.run()` in [cinefeedarr/sync.py](../cinefeedarr/sync.py). Default incremental and full syncs select every registered source; `--source` selects one source, and `--all-sources` explicitly selects all. `build_pipeline(..., sources=...)` creates one independent pipeline per selected source. `MultiSourceRunner` runs those pipelines sequentially and preserves successful results when another source fails. `--refresh` is source-free and only refreshes TMDB data and overrides. The steps below run in each source pipeline and are safe to repeat.

### 1. Fetch the source list

Every source implements the `SourceAdapter` protocol and yields `SourceEntry` objects. Before a record is written, `SyncPipeline._fetch` calls [normalize_entry](../cinefeedarr/sources/source_normalization.py) to validate the required `source`, `external_id` and `title` fields, normalize optional metadata and preserve source-specific keys. Standard payload fields are `url` / `source_url`, `director`, `country`, `runtime_minutes`, `original_title`, `release_year`, `source_collection`, `festival_year`, `festival_section` and `premiere`. Missing values become `None`.

Each source is upserted into `source_records`, keyed on (`source`, `external_id`). The adapter's source name must match the entry's `source`. A record already linked to a movie keeps its association and its engagement's `last_seen_at` is bumped. Nothing is deleted by a normal sync.

The [Letterboxd adapter](../cinefeedarr/sources/letterboxd.py) scrapes the public [Angelika Film Center NY openings](https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/) list. Letterboxd has no public API, so it reads the list's HTML pages, 100 films each.

Each poster on a page is an element like this:

```html
<div class="react-component" data-component-class="LazyPoster"
     data-item-name="Before Sunrise (1995)" data-item-slug="before-sunrise"
     data-item-link="/film/before-sunrise/"
     data-postered-identifier='{"uid":"film:51974", ...}'>
```

`parse_list_page` turns each one into a `SourceEntry`:

- **slug:** the stable id within the source, such as `before-sunrise`;
- **title and year:** split from `data-item-name`;
- **Letterboxd film id:** taken from the `uid`.

It also reads the "next" link and the highest page number in the pagination.

How many pages a sync reads depends on the mode:

| Mode | Pages read | Why |
| --- | --- | --- |
| `full` | All, from page 1, following the "next" links (about 20 s at 1 request/s) | Catches films the curator inserted anywhere in the list. Runs weekly. |
| `incremental` | Page 1 for the page count, then the last page, working backwards until a page has no new slugs. Usually 2 requests. | The curator appends new films to the end of the list. Runs daily. |
| `refresh` | None | Only refreshes TMDB data and re-applies overrides. |

The list's sorted views, such as `/by/added/`, are behind a Cloudflare challenge for automated clients. The scraper only uses the default order and identifies itself with `USER_AGENT`. It never impersonates a browser or retries past a challenge.

All Letterboxd requests go through `PoliteClient` ([cinefeedarr/sources/http.py](../cinefeedarr/sources/http.py)). It keeps a fixed delay between requests (`LETTERBOXD_REQUEST_DELAY`, 1 s) and retries 429 and 5xx responses with exponential backoff, honouring `Retry-After`.

The [IFFR adapter](../cinefeedarr/sources/iffr.py) reads configured festival editions and programme sections and emits the canonical IFFR film URL as `external_id`. It preserves director, country, runtime, original title, synopsis, festival edition, programme section and premiere metadata. One film record can retain memberships in several IFFR sections.

IFFR is opt-in. Live retrieval uses a persistent Playwright profile (`IFFR_BROWSER_PROFILE`) and waits for Cloudflare verification on the first visible run. The profile can then be reused in headless mode. Saved HTML fixtures are available through `IFFR_FIXTURE_PATHS` or `IFFR_FIXTURE_PATHS_JSON`; `IFFR_PROVIDER=http` selects the bounded single-section HTTP provider. The default `sync` processes every registered source. Use `--source` to limit a run to one source.

### 2. Match each new film to TMDB

The matching path differs slightly by source. Letterboxd keeps its existing behavior: only unmatched records and records named in a `force_match` override are processed. Other sources process their source records each run so approvals and review candidates remain current.

For a source record, `_match_one` takes the first of these that yields a TMDB id:

1. **A `force_match` override:** Letterboxd only; use the given TMDB id (`match_confidence = manual`).
2. **A source-scoped manual approval:** for non-Letterboxd sources, `match_approvals` supplies an explicitly reviewed TMDB id (`match_confidence = manual`). It can create or reuse the catalog movie.
3. **A trusted source hint:** `match_hint.tmdb_id` is accepted as a source-provided exact id (`match_confidence = source`), and `match_hint.imdb_id` is resolved through TMDB (`imdb`).
4. **The Letterboxd film page** (`/film/<slug>/`): `parse_film_page` reads `<body data-tmdb-id data-tmdb-type="movie">`, the IMDb link and the Letterboxd average rating (`twitter:data2`). This covers nearly every film (`letterboxd`).
5. **TMDB find by IMDb id:** when the Letterboxd page or source hint had an IMDb link but no TMDB id; Letterboxd also falls back here when its trusted TMDB id no longer exists (`imdb`).
6. **Shared metadata-aware discovery:** for a non-Letterboxd source without an exact id, [TMDBMatchingService](../cinefeedarr/matching.py) searches by title and scores candidates using title/original title, release-year proximity, director, runtime and production country.

The first five steps resolve an id directly. Heuristic candidates from step 6 are persisted in `match_candidates`. A strong, uniquely separated candidate is accepted automatically and matches the Angelika pattern of automatic TMDB resolution. An ambiguous candidate remains `unmatched` with `pending manual TMDB approval`; a later source-scoped approval activates the selected id.

Before creating any row, matching fetches the resolved film's TMDB details unless an enriched movie already has that id. For a stale Letterboxd TMDB id, a TMDB 404 logs a warning and falls back to the IMDb id and title search. A 404 for a `force_match` id isn't second-guessed: the record stays unmatched with the error.

If Letterboxd nothing matches, the record stays `unmatched`, gets `error = "no TMDB match"`, and is retried on the next sync. A network error also leaves it unmatched. A 401 from TMDB, meaning a bad API key, stops the whole sync. When the Letterboxd id was the one TMDB doesn't know, the error says so and a `force_match` override with the right id fixes it.

A match finds or creates the `movies` row for that TMDB id and links the record to it. It records the list's title and year as `source_title` and `source_year`, and gives it an `angelika-nyc` engagement. Letterboxd matches additionally set `letterboxd_slug`, `letterboxd_id` and `letterboxd_rating`. Multiple source records can link to one verified TMDB movie. Feeds and open JSON use the source title, never TMDB's (TMDB-5).

After matching, every sync (refresh included) removes **orphan** movie rows: never enriched, no source record linked, not created by an `add` override (`match_confidence = manual`) and not named in any override. Older versions created the row before calling TMDB, so a 404 left one behind, holding the film's Letterboxd slug and failing every refresh. Orphans were never in the catalog, so this doesn't break the rule that a sync never deletes a film.

### 3. Enrich from TMDB

For every newly created movie, [cinefeedarr/tmdb.py](../cinefeedarr/tmdb.py) makes one call:

```text
GET /3/movie/{id}?append_to_response=external_ids,keywords,release_dates,credits
```

`append_to_response` folds four lookups into one request; TMDB has no endpoint that returns several movies at once. The call fills in:

- title, original title, release date, original language and origin countries;
- production companies, keywords, genres and directors;
- runtime, overview, poster, rating, vote count and popularity;
- **US release date**: the earliest US limited (type 2) or theatrical (type 3) release in `release_dates`.

Every source uses the same `apply_tmdb()` method in [cinefeedarr/sync.py](../cinefeedarr/sync.py) after a TMDB id is resolved. It writes the shared movie fields, poster path, genres, ratings, runtime, countries and `enriched_at`. The same method is used for initial matching, refreshes and override-created movies; no IFFR-specific enrichment implementation is needed.

### 4. Refresh stale TMDB data

Ratings and vote counts drift, so every sync also re-fetches TMDB data for up to `TMDB_REFRESH_BATCH` (300) movies. It picks those never enriched or last enriched more than 12 hours ago, oldest first. With about 2,000 films, the whole catalog is refreshed roughly once a week.

TMDB's terms limit how long its data may be cached, so `_expire_stale` then clears the TMDB fields of any film not refreshed for 182 days: ratings, votes, genres, overview, poster, companies, keywords and release dates. Ids and source facts stay. A cleared film drops out of the lists until a later refresh succeeds.

### 5. Classify and date

`_classify_and_date` recomputes, for every movie:

- **`is_foreign`:** the original language isn't English, or the film has origin countries and none of them is the US or UK ([cinefeedarr/classify.py](../cinefeedarr/classify.py)).
- **`is_independent`:** checked in this order:
  1. The TMDB keyword "independent film" means independent.
  2. Any company matching the indie/specialty list means independent. This check comes first so that "Sony Pictures Classics" isn't caught by the "Sony Pictures" major.
  3. Otherwise, a film with known companies is independent if none of them matches the major-studio list.

Matching is a case-insensitive substring test. The built-in lists are in [cinefeedarr/config.py](../cinefeedarr/config.py); `INDIE_DISTRIBUTORS`, `MAJOR_STUDIOS` and `INDIE_LISTS_MODE` extend or replace them.
- **Engagement date** (`engagements.engagement_date`): when a film played in its collection; for the Angelika, its run at the theater. The Letterboxd list doesn't record when a film played, so the US release date stands in for it, falling back to the primary release date. `engagement_date_source` records which one was used (`us_release`, `release` or `manual`); a manual date is never overwritten. `is_current` is true when that date is within the last 90 days.

### 6. Apply overrides

Overrides from [data/overrides.yaml](../data/overrides.yaml) are applied last, so manual fixes always win over the steps above:

- `exclude` hides a film (`is_excluded`) and marks its source record `ignored`;
- `set_field` changes one field;
- `add` creates a film and engagement for a TMDB id the source doesn't list.

### 7. Finish

The sync stores the catalog's mean TMDB rating (used by the weighted rating) and a new **catalog version** timestamp in `app_state`, then records the run in `sync_runs`. The About page and `status.json` show the last 10 runs.

A sync holds a lock row in `app_state`, so only one pipeline runs at a time; a second gets `SyncLocked`. A lock older than 3 hours counts as stale. A pipeline failure is recorded in `sync_runs` with the error and rolls back that pipeline's uncommitted changes. `MultiSourceRunner` continues with the next source, so a failed IFFR run does not invalidate a successful Letterboxd run.

### 8. Filter, rank and render (build and Function)

[cinefeedarr/catalog.py](../cinefeedarr/catalog.py) `search()` builds a list from three inputs: a preset's `filter_json` (if any), filter parameters on top (from a custom feed, the movie list or Explore), and the acclaim defaults. The build calls it once per preset with no parameters; the Function calls it per request.

1. **Parse.** `parse_filters` ([cinefeedarr/filters.py](../cinefeedarr/filters.py)) validates the parameters into a `FilterParams` model. Unknown names raise an error (HTTP 422) so a typo can't silently return everything.
2. **Filter.** `build_query` starts from visible movies: not excluded, matched and enriched. It then adds a SQL condition for each parameter. The engagement date comes from a correlated subquery for the film's earliest engagement. Genres use `EXISTS` against `movie_genres` (any or all), and countries match inside the JSON array. When `acclaimed` is on (the default for feeds and presets), `ACCLAIM_MIN_RATING` and `ACCLAIM_MIN_VOTES` apply unless the request sets `min_rating` or `min_votes` itself.
3. **Rank.** The default sort is a Bayesian weighted rating, computed in SQL:

   ```text
   WR = v / (v + m) · R  +  m / (v + m) · C
   ```

R is the film's TMDB rating, v its vote count, C the catalog mean and m = `WEIGHTED_RATING_PRIOR_VOTES` (1,000). Films with few votes are pulled toward the mean, so a 9.2 with 40 votes ranks below an 8.5 with 28,000. Nulls always sort last, and ties fall back to title.
4. **Cap.** A preset with a `limit`, such as `angelika-top-100`, is a fixed-size list: `total` is capped at the limit and paging happens inside it.
5. **Render.** [cinefeedarr/feeds.py](../cinefeedarr/feeds.py) turns the movies into either:
   - **RSS 2.0** for Radarr's RSS List, with `<title>Title (Year)</title>` from the source list, the film's CineFeedarr page in `<link>`, `<tmdb:id>`, `<tmdb:imdb_id>` and the engagement date;
   - **StevenLu JSON**, an array of `title` and `imdb_id` only, leaving out films with no IMDb id.

Open JSON entries come from `public_movie` in [cinefeedarr/public.py](../cinefeedarr/public.py). Feeds and open JSON carry facts and ids only (TMDB-5): TMDB data is used to filter and rank, and is shown only on CineFeedarr's own pages.

The four presets are rows in the `presets` table, seeded from [cinefeedarr/presets.py](../cinefeedarr/presets.py). Defaults are only inserted when missing, so edits made in the database survive later builds. Each slug starts with its collection (`angelika-`), so feed URLs won't change when collections are added.

### 9. Build, bundle and serve

`build` ([cinefeedarr/build.py](../cinefeedarr/build.py)) renders into `dist.tmp/` and swaps it into `dist/` only when everything succeeded:

```mermaid
flowchart LR
    db[("Working database")] --> render["Render pages, feeds, /data/v1 JSON"]
    render --> site["dist/site/<br/>public files"]
    db --> vacuum["VACUUM INTO, journal DELETE,<br/>integrity check, gzip"]
    vacuum --> api["dist/api/<br/>Function + catalog.db + catalog.db.gz"]
    pkg["cinefeedarr package<br/>(no static, migrations, sources)"] --> api
```

- `dist/site/` holds the pages (with trailing-slash addresses such as `/movies/680/`), `feeds/<preset>.rss` and `.json`, the `/data/v1/` files, `static/` and `staticwebapp.config.json`.
- `dist/api/` holds the Function entry point from [cinefeedarr/function/](../cinefeedarr/function/), a copy of the package, its third-party packages in `python_packages/` (Linux wheels for Python 3.11; see [hosting.md](hosting.md#the-function)), the read-only database, its gzipped copy and `settings.json` (the base URL, acclaim thresholds and page limits the build used, so the Function answers the same way).

The Function ([cinefeedarr/function/catalog_api/__init__.py](../cinefeedarr/function/catalog_api/__init__.py)) catches every `/api/*` route and passes it to `Runtime.handle` in [cinefeedarr/handler.py](../cinefeedarr/handler.py). `preview` ([cinefeedarr/preview.py](../cinefeedarr/preview.py)) serves `dist/site/` following `staticwebapp.config.json` and sends `/api/*` to the same `Runtime`, so local results match the live site. The handler opens the database with `mode=ro&immutable=1`, because the Function's file system is read-only.

## How the website is built

The website is a static Jinja2-rendered site. [cinefeedarr/build.py](../cinefeedarr/build.py) reads the working SQLite database, asks the shared catalog logic for the movies in each list, renders templates into `dist.tmp/site/`, and swaps that directory into `dist/site/` only after the build succeeds. The build also writes static Radarr feeds and open JSON data.

The build does not use a front-end framework or JavaScript build. Templates are server-rendered Python/Jinja2 pages; `htmx` is only used for live Explore requests.

### Web page build flow

```mermaid
flowchart LR
    db[("SQLite catalog")] --> render["render_site"]
    render --> presets["Preset and collection query"]
    presets --> context["Template context"]
    context --> jinja["Jinja2 templates"]
    jinja --> pages["dist/site HTML pages"]
    presets --> presetFeeds["Preset RSS / JSON"]
    presetFeeds --> files["dist/site/feeds"]
    db --> json["Open JSON files"]
    json --> data["dist/site/data/v1"]
    db --> collectionFeeds["Collection RSS / JSON"]
    collectionFeeds --> files
    pages --> swap["Atomic dist.tmp -> dist"]
    files --> swap
    data --> swap
```

The main steps are:

1. `build()` creates `dist.tmp/`, then calls `render_site()` in [cinefeedarr/build.py](../cinefeedarr/build.py).
2. `render_site()` creates a Jinja2 environment through [cinefeedarr/render.py](../cinefeedarr/render.py).
3. It loads the preset rows with `list_presets()`, asks `catalog.search()` for each preset's movies, and builds a template context containing the preset metadata, movie sample, totals and feed URLs.
4. It renders the home page, preset pages, film pages, Explore, Data, About and 404 templates.
5. It writes preset RSS/JSON files, collection RSS/JSON files (`write_collection_feeds()` into `dist.tmp/site/feeds`) and open JSON files.
6. `build()` swaps `dist.tmp/` to `dist/` only after rendering, feed writing and database bundling succeed. Any failure, including a collection feed failure, removes `dist.tmp/` and leaves the previous `dist/` untouched.

The collection-specific part of the home page is built in the same `render_site()` call. It loops
over `COLLECTION_FEEDS`, selects movies through `movies_for_collection()`, renders a
`collection.html` page for every collection (paginated above `COLLECTION_PAGE_SIZE`), and passes
grouped cards to `index.html`. `group_cards()` builds the groups from `COLLECTION_GROUPS`: each
group holds its collection cards (ordered by `position`) and the preset cards whose collection is
the group's `preset_collection`. The template loops over groups, so it has no source-specific
branches. The home
page is intentionally concise: it presents collection titles, counts, poster samples and feed
links. Long source descriptions and source attribution belong on `about.html`.

### Web page components

| Component | Responsibility |
| --- | --- |
| [cinefeedarr/build.py](../cinefeedarr/build.py) | Orchestrates the build, creates template contexts, writes pages and open JSON, and invokes collection-feed output |
| [cinefeedarr/render.py](../cinefeedarr/render.py) | Creates the Jinja2 environment, supplies shared globals and builds feed/download URLs |
| [cinefeedarr/presets.py](../cinefeedarr/presets.py) | Stores preset definitions and the `COLLECTION_FEEDS` metadata registry |
| [cinefeedarr/catalog.py](../cinefeedarr/catalog.py) | Filters and ranks preset movies for pages and the Function |
| [cinefeedarr/collection_feeds.py](../cinefeedarr/collection_feeds.py) | Selects movies by collection membership and renders collection RSS/JSON |
| [cinefeedarr/static_collection_feeds.py](../cinefeedarr/static_collection_feeds.py) | Writes collection-scoped static RSS/JSON files |
| [cinefeedarr/templates/base.html](../cinefeedarr/templates/base.html) | Shared document shell, navigation, footer, attribution and CSS |
| [cinefeedarr/templates/index.html](../cinefeedarr/templates/index.html) | Home page: hero, collection feed cards, preset cards and Radarr setup |
| [cinefeedarr/templates/about.html](../cinefeedarr/templates/about.html) | All collection/source descriptions, attribution, date rules, acclaim rules and sync status |
| [cinefeedarr/templates/preset.html](../cinefeedarr/templates/preset.html) | Full preset page with feed box, Radarr steps and poster grid |
| [cinefeedarr/templates/collection.html](../cinefeedarr/templates/collection.html) | Full collection page with description, source link, feed box and poster grid |
| [cinefeedarr/templates/_macros.html](../cinefeedarr/templates/_macros.html) | Reusable feed box, Radarr steps, movie card and pager markup |
| [cinefeedarr/templates/data.html](../cinefeedarr/templates/data.html) | Lists preset and collection feed URLs |
| [cinefeedarr/static/style.css](../cinefeedarr/static/style.css) | Layout and visual treatment for cards, grids and feed boxes |

The reusable `movie_card` macro is the common poster/title component. Both preset and collection pages call it, and the home page uses it in poster sample strips. The `feed_box` macro is the common RSS/JSON component used by preset and collection cards.

Page responsibilities are deliberately separated:

- **Home (`index.html`)** presents the hero, collection feed cards, preset cards and Radarr setup.
  It should not repeat long source descriptions; those belong on About.
- **About (`about.html`)** explains all configured collections, source attribution, TMDB attribution,
  date semantics, acclaim rules and sync status.
- **Preset (`preset.html`)** shows one Angelika preset's description, feed URLs, Radarr steps and
  complete poster grid.
- **Collection (`collection.html`)** shows one collection's description, source link, feed URLs,
  Radarr steps and complete poster grid.
- **Data (`data.html`)** lists feed URLs and open-data paths; it is not a collection description page.
- **Base (`base.html`)** supplies navigation, footer, shared attribution and CSS only.

### Adding a feed or collection to the website

For a new collection feed:

1. Add a collection metadata entry to `COLLECTION_FEEDS` in [cinefeedarr/presets.py](../cinefeedarr/presets.py): `name`, `description`, `source`, `source_url`, `group` (a `COLLECTION_GROUPS` id) and `position` (order within the group). Set `"page": False` for a feed-only collection that gets no home card or page (the `angelika` collection is shown through its presets instead). For a new source, also add its group to `COLLECTION_GROUPS` with a display `name` and a `position`; a collection whose group is unknown is shown under a fallback "More collections" group.
2. Ensure source synchronization creates `collection_memberships` rows with that collection slug.
3. Run `build`; `render_site()` will create the collection card in its group, the full page (split into `/presets/<slug>/page/<n>/` pages when the collection exceeds `COLLECTION_PAGE_SIZE`), and its RSS/JSON files through `write_collection_feeds()`. No template change is needed.
4. Update About with the source and collection description.
5. Add focused build tests that check the home card, full page, RSS/JSON files, About source text
   and poster rendering.

For a new source with several feed sections, use one source identity and one collection slug per edition/section. The IFFR pattern is `iffr-<year>-<section>`. Keep source provenance in `source_records` and collection membership in `collection_memberships`; do not encode source-specific fields in the web templates.

### Scalability assessment

The design handles seven or more collection feeds, and further sources, without template or build branches:

- `COLLECTION_FEEDS` is a registry, and the build loops over it rather than adding one branch per feed.
- Collection selection uses `movies_for_collection()`, so every collection uses the same database query.
- `collection.html`, `feed_box`, and `movie_card` are reusable templates.
- **Grouping is metadata-driven.** `COLLECTION_GROUPS` names and orders the home-page groups; each collection names its `group` and `position`, and preset cards join the group whose `preset_collection` matches theirs. A Criterion or Cannes source adds a group entry and collection entries, not a template branch.
- **Collection feeds are atomic.** `write_collection_feeds()` runs inside `render_site()` against the temporary site directory, before the `dist.tmp -> dist` swap. A collection feed failure leaves the previous `dist/` untouched.
- **Large collections are paginated.** A collection with more than `COLLECTION_PAGE_SIZE` (120) films is split into static pages: page 1 keeps the stable `/presets/<slug>/` URL and later pages are `/presets/<slug>/page/<n>/`. The home card still shows a small poster sample, and the collection's RSS/JSON feeds always contain every film.
- Collection slugs are stable, independent of the source adapter and suitable for feed URLs.

Preset pages (`preset.html`) are still rendered whole; they are outside the collection-page pagination.

## Data model

| Table | Holds |
| --- | --- |
| `movies` | One row per TMDB film: source title and year, metadata, rating and votes, Letterboxd slug and rating, `is_foreign`, `is_independent`, `is_excluded`, `match_confidence`, `enriched_at` |
| `genres`, `movie_genres` | TMDB genres, many-to-many |
| `engagements` | A film's run at a theater (`angelika-nyc`): source, date, date source, first and last seen, `is_current`. Unique per (movie, theater) |
| `source_records` | Normalized source rows: source, external id, title, year, payload, matched movie, status (`matched`, `unmatched`, `ignored`), last error |
| `match_candidates` | Non-approved TMDB candidates discovered for a source record; available for manual review |
| `match_approvals` | Persistent source-scoped manual TMDB approvals |
| `collection_memberships` | Source-provenance-aware movie membership in a collection |
| `presets` | Predefined lists: slug, name, description, `filter_json`, position |
| `sync_runs` | Sync history: mode, status, counts, error |
| `app_state` | Key/value: sync lock, catalog version, catalog mean rating |

Models are in [cinefeedarr/models.py](../cinefeedarr/models.py). The database is SQLite, accessed through SQLAlchemy 2.x. It uses WAL mode while building; the copy bundled with the Function uses the rollback journal and is opened read-only.

## Project layout

```text
cinefeedarr/
  __main__.py       command line (fetch-db, sync, build, preview, deploy, init-db)
  config.py         settings from environment variables; built-in studio lists
  db.py             engine, sessions, migrations, read-only engine for the Function
  models.py         SQLAlchemy models
  migrations/       Alembic environment and revisions
  sources/          source adapter interface, normalization, Letterboxd and IFFR adapters
  matching.py       shared metadata-aware TMDB candidate discovery and scoring
  multi_source.py   independent, sequential source pipeline orchestration
  source_registry.py explicit source adapter registration
  source_collections.py source-to-collection configuration
  collection_membership.py source-provenance-aware collection membership
  collection_feeds.py collection-scoped RSS and JSON selection/rendering
  static_collection_feeds.py collection feed writer for static builds
  iffr_listing_providers.py fixture, HTTP and persistent-browser IFFR providers
  match_approvals.py persistent source-scoped manual TMDB approvals
  tmdb.py           TMDB client
  sync.py           sync pipeline, TMDB expiry
  state.py          app_state helpers: lock, catalog version, mean rating
  classify.py       foreign / independent rules
  overrides.py      override loading and validation
  presets.py        collections and default presets
  filters.py        filter parameters, SQL building, weighted rating
  catalog.py        shared read logic for the build and the Function
  public.py         open data shapes (TMDB-5), attribution, preset membership
  feeds.py          RSS and StevenLu JSON rendering
  render.py         Jinja2 environment and feed links
  build.py          static site, staticwebapp.config.json, database bundling
  handler.py        the Function's routes, shared with preview
  preview.py        local server that mimics Static Web Apps
  remote.py         fetch-db and deploy
  function/         Function files copied into dist/api (host.json, function.json, entry point)
  templates/        Jinja2 pages and the Explore fragment
  static/           CSS and a bundled copy of htmx
data/overrides.yaml manual corrections shipped with the code
azure/              Bicep template for the Static Web App (usage.md, section 5)
tests/              pytest suite
docs/               this documentation
```

## Local setup, tests and linting

```bash
python -m venv .venv
.venv/Scripts/activate              # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
pytest -q                           # no network access
ruff check cinefeedarr tests
ruff format cinefeedarr
```

To see a change, run `python -m cinefeedarr build` and then `python -m cinefeedarr preview` (see [usage.md](usage.md#2-build-and-view-the-site-locally)). Template changes need a new `build`; handler changes need a restart of `preview`.

The tests use a temporary SQLite database per test (`tests/conftest.py`). [tests/test_build.py](../tests/test_build.py) builds the site from the `catalog` fixture and checks the output, the TMDB-5 field rules, the Function's routes, `preview` over real HTTP and `fetch-db` against a mock transport. Letterboxd and IFFR HTML are tested with small fixtures, TMDB is mocked with `respx`, and issue 23 tests cover normalization, source isolation, deduplication, approvals, candidate persistence and collection feeds. [tests/test_collection_site.py](../tests/test_collection_site.py) covers home-page grouping, collection feed generation and rollback, and collection page pagination (issue 24).

## Database migrations

Migrations run automatically in every command that opens the database (`db.init_db`), so a database downloaded by `fetch-db` is upgraded by the next `sync` or `build`. After changing [cinefeedarr/models.py](../cinefeedarr/models.py):

```bash
alembic revision --autogenerate -m "describe the change"
```

Review the generated file in `cinefeedarr/migrations/versions/`. Batch mode is on, so SQLite `ALTER TABLE` limitations are handled.

## Adding a source

A source implements the `SourceAdapter` protocol in [cinefeedarr/sources/base.py](../cinefeedarr/sources/base.py):

- `name`: stored in `source_records.source` and `engagements.source`;
- `iter_entries(mode, known_ids)`: yields `SourceEntry` objects, and may stop early in incremental mode;
- `match_hint(entry)`: returns any exact ids the source knows (TMDB, IMDb, rating), or an empty `MatchHint`.

`SyncPipeline` validates and normalizes every yielded entry before writing it. Required identity fields are `source`, `external_id` and `title`; `year` is optional. Standard optional metadata is stored in `payload`: `url` / `source_url`, `director`, `country`, `runtime_minutes`, `original_title`, `release_year`, `source_collection`, `festival_year`, `festival_section` and `premiere`. IFFR additionally preserves `synopsis`, `source_metadata`, `festival_years`, `festival_sections`, and `source_collections`. Missing scalar values are `None`; missing list values are empty lists. Unknown source-specific keys are preserved. An adapter must not claim another adapter's source identity.

Register the adapter in [cinefeedarr/source_registry.py](../cinefeedarr/source_registry.py), and map it to a collection through `SOURCE_COLLECTIONS_JSON`. Source identity, collection identity and verified movie identity remain separate. `build_pipeline(..., sources=...)` creates one independent pipeline per adapter; `python -m cinefeedarr sync --source <name>` limits a run to one adapter, while `--all-sources` explicitly selects every registered adapter. The default `sync` also selects every registered adapter.

TMDB matching is shared by every source. Trusted exact TMDB or IMDb ids from `match_hint` may resolve directly. Title searches discover metadata-aware candidates using title, year, director, runtime and production country. A strong, uniquely separated candidate is accepted automatically; ambiguous candidates are persisted in `match_candidates` and remain pending until a source-scoped `MatchApproval`. A manual approval may create or reuse one catalog movie, and multiple source records can link to that movie.

New source failures are isolated by `MultiSourceRunner`: one source's failed sync does not prevent other sources from completing. Synchronization is idempotent and source records are never deleted by a normal sync. The current `SyncPipeline` still uses the `angelika-nyc` theater constant; supporting another theater requires changing that engagement handling.

### Adding a collection

CineFeedarr separates source identity, collection identity and verified movie identity. After each source pipeline matches records, `reconcile_source_memberships` mirrors verified source links into `collection_memberships`. The source-to-collection map is configured by `SOURCE_COLLECTIONS_JSON`; the defaults map Letterboxd to `angelika` and IFFR to `international-arthouse`. Multiple sources may map to the same collection, so a collection can combine films from several sources.

`collection_feeds` selects one collection's movies and renders the existing RSS and StevenLu JSON formats. `build` writes collection-scoped feeds into the temporary build, before the swap. The static writer uses the `COLLECTION_FEEDS` registry and queries collection membership for each feed, publishing `international-arthouse` and IFFR edition/section feeds such as `iffr-2025-tiger-competition`, while legacy preset feed URLs remain unchanged. Presets are still Angelika-specific today; collection membership is separate from preset filtering.

An adapter for Angelika's own "now playing" page wasn't built: the site renders its listings with JavaScript, so a plain HTTP request returns an empty page.

## CI and deployment workflows

| Workflow | Trigger | Does |
| --- | --- | --- |
| [ci.yml](../.github/workflows/ci.yml) | push to `main`, pull requests | `ruff check`, `ruff format --check`, `pytest`, on Python 3.11 and 3.12 |
| [build.yml](../.github/workflows/build.yml) | daily 06:00 UTC, Sundays 07:00 UTC (full), manual | `fetch-db`, `sync --all-sources` (`--full` on Sundays or when asked), `build`, `deploy` |

`build.yml` runs in one concurrency group, so builds never overlap. Each step is a command you can run yourself; a failing step stops the job before `deploy`, and the live site keeps its last good version. The unattended workflow uses repository IFFR fixture snapshots for every configured programme section. Live IFFR browser sync uses a persistent profile and requires a visible, verified browser session, so run `python -m cinefeedarr sync --source iffr` locally when updating live IFFR records.

## Design notes

- **Why scrape Letterboxd?** It's the only complete record of Angelika engagements since 1989. Scraping is kept light: 1 request/second, about 2 list pages a day, and each film page fetched once in its lifetime.
- **Why the release date stands in for the engagement date:** nothing in the Angelika source records when a film actually played. The override exists for cases where it matters.
- **Why two feed formats:** Radarr's RSS List matches on title and year only. StevenLu JSON matches on IMDb id, which is unambiguous.
- **TMDB logo:** TMDB requires every app that uses its data to attribute TMDB, and its [logos and attribution page](https://www.themoviedb.org/about/logos-attribution?language=en-US) is the reference for which logos may be used. The footer uses the "Alt short (blue)" wordmark, unaltered, at 12 px high, so it stays smaller than CineFeedarr's own branding (TMDB-2). `render.make_env` shows it only when `static/tmdb-logo.svg` exists, falling back to a "TMDB" text link. To change it, download another variant from that page into the same file name; don't recolor or edit the SVG.
- **Why the database ships with the Function:** Static Web Apps has no persistent storage. Shipping the database in the deploy and downloading it through a token-protected route gives each build the previous state without publishing a copy of TMDB data.
- **Not built:** an automated test against a real Radarr instance, the Angelika site adapter (above).
