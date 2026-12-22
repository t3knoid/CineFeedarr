# Requirements

What CineFeedarr must do, as agreed in review in December 2026: a static site built by scripts that run the same in GitHub Actions and on a developer's machine.

**Status values:** Done (implemented) · To build (required, not yet implemented) · Deferred (not in the first release).

## Goals and scope

**CineFeedarr** — *Discover Great Films. Build a Better Radarr Library.*

CineFeedarr lets people explore carefully curated collections of critically acclaimed, independent and international films, then browse, discover and import those lists directly into Radarr. It enriches each film with TMDB data, filters for critically acclaimed titles, and publishes every list in three forms:

- Radarr import feeds;
- downloadable files;
- public JSON data for other apps.

The first collection is every film that played at the Angelika Film Center, 18 W Houston St, New York, since September 1989. The architecture also supports source-provenance-aware membership and collection feeds for International & Arthouse. Future collections include Criterion Collection selections, Cannes Film Festival favorites, Sundance discoveries and classic cinema (see [Collections](#collections)).

### Goals

- Organize the catalog into curated collections, starting with the Angelika NYC collection, and allow new collections without reworking the app.
- Track historical and current films for each collection, kept in sync with its sources by a scheduled build.
- Filter by date, TMDB rating, vote count and genre, and offer predefined lists for each collection (four for Angelika NYC).
- Serve every list as a Radarr-compatible feed URL and as a downloadable file.
- Publish the catalog as documented JSON for other apps.
- Host for free on Azure Static Web Apps at `cinefeedarr.app`.
- Let anyone build and view the whole site on their own machine with the same scripts the scheduled build uses.

## Architecture

The site is a set of static files rebuilt on a schedule. One small Azure Function answers the requests that need live filtering: custom feeds, the filterable movie list and Explore results.

```mermaid
flowchart LR
    subgraph build ["Build: GitHub Actions on a schedule, or a developer's machine"]
        fetch["fetch-db: download the<br/>previous database"] --> sync["sync: source adapters<br/>+ shared TMDB matching"]
        sync --> render["build: render pages, feeds<br/>and JSON into dist/"]
    end
    live[("Function: /api/internal/catalog-db<br/>(build token required)")] --> fetch
    render --> deploy["deploy"]
    render --> preview["preview: local server<br/>at localhost:8000"]
    deploy --> swa["Azure Static Web Apps (Free)<br/>static files + one Function"]
    swa --> live
    swa --> radarr["Radarr"]
    swa --> people["Browsers and apps"]
```

| Part | Role |
| --- | --- |
| Build commands | `python -m cinefeedarr fetch-db`, `sync`, `build`, `preview` and `deploy`. Workflows only call these commands, so every step runs the same locally. |
| Database | SQLite. It ships with the Function, never with the public files. Each build downloads the previous one through a token-protected Function endpoint, updates it, and deploys the new one. |
| Static site | HTML pages, feed files and JSON data, written to `dist/site/`. The database is bundled with the Function in `dist/api/`, never with these files. |
| Function | A Python 3.11 Azure Function bundled with the site (managed Functions are included in the Free plan; 3.11 is the newest Python runtime they offer). It reads the database shipped in the same deploy and serves custom feeds, the filterable movie list and Explore results. |
| Hosting | Azure Static Web Apps, Free plan, with `cinefeedarr.app` bound as a custom domain and a free certificate. |

## Decisions from review

| Topic | Decision |
| --- | --- |
| Name and branding | The product is **CineFeedarr**, always capitalized exactly that way. Tagline: "Discover Great Films. Build a Better Radarr Library." |
| Architecture | Static site built by scripts; no long-running server. |
| Hosting | Azure Static Web Apps, Free plan, the one supported platform. |
| Domain | `cinefeedarr.app`, bound to the Static Web App with a free managed certificate. |
| Build runner | GitHub Actions on a schedule, calling the same commands a developer runs locally. A test run confirmed GitHub-hosted runners can read the Letterboxd list and film pages. |
| Database between builds | Deployed with the Function and downloaded by the next build through a token-protected Function endpoint. It is never publicly downloadable. A full sync rebuilds it when the download is missing or invalid. |
| Preset slugs | Prefixed with the collection from launch (`angelika-top-100`), so feed URLs never change when collections are added. |
| Multi-source ingestion | Source identity, collection identity and verified movie identity are separate. One source pipeline may synchronize at a time, or several registered sources may run independently in one execution. |
| Match verification | Exact trusted source ids may resolve directly. Strong, uniquely separated heuristic matches are accepted automatically; ambiguous candidates remain available for review and require a source-scoped approval. |
| TMDB terms | Non-commercial use with TMDB attribution; cached TMDB data is refreshed within 6 months. TMDB data (ratings, votes, genres, posters, overviews) appears only on CineFeedarr's own pages; feeds and open JSON carry facts and ids only; the database is never published. |
| Public data | Open JSON files and one open Function endpoint; no API keys, accounts or bot checks. |
| Acclaim threshold | TMDB rating ≥ 7.0 with ≥ 500 votes, both configurable |
| Engagement date | When a film played in its collection. For the Angelika, the US release date stands in, because the source has no engagement dates |
| Angelika website as a source | Optional; Letterboxd is enough for the first release |
| Independent films | Keyword-and-studio rule, plus environment variables that extend or replace the distributor and studio lists |
| Preset B | Selected by film release year (1990–2009) |
| Preset C | No lower vote threshold for recent films |

## Functional requirements

### Branding

| ID | Requirement | Status |
| --- | --- | --- |
| BR-1 | Use the name CineFeedarr, capitalized exactly that way, in the site, JSON data, feeds, file names (`cinefeedarr-…`), the package and the commands (`python -m cinefeedarr`). | Done |
| BR-2 | Show the tagline "Discover Great Films. Build a Better Radarr Library." and the line "Explore carefully curated collections of critically acclaimed, independent, and international films. Browse, discover, and import movie lists directly into Radarr." on the home page. | Done |
| BR-3 | Serve the public site at `https://cinefeedarr.app`. | Done |
| BR-4 | Credit each collection's sources and TMDB, and state that CineFeedarr isn't affiliated with Radarr, Letterboxd or any cinema, festival or label it lists. | Done |

### Collections

A collection is a curated set of films from one or more sources, with its own predefined lists. Angelika Film Center, NYC remains the primary collection. International & Arthouse has source membership and collection feed support, while collection-scoped preset/filter behavior remains incomplete.

| ID | Requirement | Status |
| --- | --- | --- |
| COL-1 | Provide the Angelika Film Center, NYC collection: films that played there since 1989, with presets A–D below. | Done |
| COL-2 | Show collections as sections of the home page, each with its own presets and feeds. | Done (Angelika presets and IFFR collection feed cards) |
| COL-3 | Scope presets, filters and feeds to a collection, so films added for one collection don't appear in another's lists. Each film is stored once and can belong to several collections. | Partial: source-aware membership and collection feeds exist; preset/filter scoping remains |
| COL-4 | Prefix every preset slug with its collection from launch: `angelika-top-100`, `angelika-90s-2000s`, `angelika-last-5-years`, `angelika-foreign-indie`. Feed URLs, page URLs and file names use these slugs. | Done |
| COL-5 | Add a collection by writing a source adapter and preset definitions, with no change to the rest of the app. | Partial: source adapters, membership and collection feed components exist; preset/filter scoping remains |

Additional collection support:

| Collection | Possible source |
| --- | --- |
| Criterion Collection selections | Criterion's published catalog or a curated list |
| Cannes Film Festival favorites | Competition and award winners by year |
| Sundance discoveries | Festival selections and award winners |
| Classic cinema collections | Curated lists of classic films |
| International and arthouse films | IFFR source, source membership and collection feeds; preset/filter scoping remains |

Each planned source will need its terms of use checked before it is scraped or imported.

### Sources

| ID | Requirement | Status |
| --- | --- | --- |
| SRC-1 | Scrape every page of the Letterboxd list "Angelika Film Center NY openings" and capture each film's slug, title, year and Letterboxd id. | Done |
| SRC-2 | Match each film to TMDB: first through the TMDB id on its Letterboxd film page, then by IMDb id, then by title-and-year search. Record how it was matched. | Done |
| SRC-3 | Use the US theatrical or limited release date as the engagement date, falling back to the primary release date, and record which was used. Allow a manual override. | Done |
| SRC-4 | Rate-limit scraping (default 1 request/second), send an identifying User-Agent, and fetch each film page only once. | Done |
| SRC-5 | Keep each source behind an adapter interface, so a new source needs no schema change. | Done |
| SRC-6 | Credit the list curator and TMDB on the site and in the JSON data. | Done (see BR-4) |
| SRC-7 | Scrape Angelika's own "now playing" page for current films. | Deferred: the site renders its listings with JavaScript |
| SRC-8 | Normalize every adapter's `SourceEntry` before storage, with consistent required and optional metadata fields, `None` for missing values, and preservation of source-specific keys. | Done |
| SRC-9 | Synchronize multiple registered source adapters in one execution while keeping source identity and source state independent. | Done |
| SRC-10 | Isolate source failures so one source's failed sync does not invalidate another source's successful updates. | Done |
| SRC-11 | Preserve existing Letterboxd identifiers, mappings, engagements and feeds when Letterboxd is synchronized alone or alongside other sources. | Done |
| SRC-12 | Support IFFR listings through saved fixtures or a persistent Playwright browser provider, with stable canonical film URLs and festival metadata. | Done |
| SRC-13 | Support multiple IFFR festival editions and programme sections in one source adapter, deduplicating films while preserving section memberships. | Done |
| SRC-14 | Preserve IFFR source provenance, festival edition and programme name in normalized source records and collection memberships. | Done |
| SRC-15 | Generate collection-specific IFFR Radarr feeds without changing existing Angelika preset feed URLs. | Done |

The list's sorted views are behind a Cloudflare challenge for automated clients. Incremental sync therefore reads the default list order from the end; it doesn't use the "sorted by date added" view. The scraper never tries to get past a challenge.

### Data

| ID | Requirement | Status |
| --- | --- | --- |
| DB-1 | A sync never deletes a film; a film that leaves the source keeps its data. | Done |
| DB-2 | Refresh TMDB rating and vote counts on every scheduled build. | Done (300 films per sync, oldest first) |
| DB-3 | Apply manual overrides from `data/overrides.yaml` after every sync so they always win. Changes to overrides are made by pull request. | Done |
| DB-4 | Manage schema changes with migrations, applied when the build opens the database. | Done (Alembic) |
| DB-5 | `fetch-db` downloads the previous database from the Function's `/api/internal/catalog-db` endpoint, sending `BUILD_TOKEN`. It checks the file is valid SQLite and passes an integrity check, and falls back to a full sync when the download is missing, refused or invalid. | Done |
| DB-6 | `build` bundles the updated database, after an integrity check, with the Function only. It is not part of the public static files. | Done |
| DB-7 | The Function serves `/api/internal/catalog-db` only to requests carrying the build token (a Static Web Apps app setting and a GitHub secret), compares it in constant time, and answers everything else with 404. | Done |
| DB-8 | Preserve existing source records, TMDB mappings, manual overrides and engagements while adding multi-source tables and indexes. Schema changes are additive and non-destructive. | Done |
| DB-9 | Link multiple source records to one verified TMDB movie without duplicate movie rows, and preserve source records awaiting TMDB verification. | Done |
| DB-10 | Persist source-scoped TMDB approvals and heuristic candidates separately; strong unique candidates can match automatically, while ambiguous candidates require manual approval. | Done |

### TMDB terms

TMDB's [API terms](https://www.themoviedb.org/api-terms-of-use) allow free use for non-commercial projects that credit TMDB, limit how long TMDB data may be cached, and don't allow passing TMDB data on to others. So TMDB data is shown only on CineFeedarr's own pages, and everything machine-readable carries facts and ids.

| ID | Requirement | Status |
| --- | --- | --- |
| TMDB-1 | Refresh every film's TMDB data at least once every 6 months, the terms' caching limit. The rotation in DB-2 covers the catalog in about a week. A film that can't be refreshed for 6 months has its TMDB fields cleared. | Done |
| TMDB-2 | Show the TMDB logo (an approved version, less prominent than CineFeedarr's own branding) and the notice "This website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB." prominently on every page, and include the notice in the JSON data. | Done ("Alt short (blue)" logo from TMDB's [logos and attribution page](https://www.themoviedb.org/about/logos-attribution?language=en-US)) |
| TMDB-3 | Keep the site non-commercial: no advertising, fees or paid access. Any commercial use needs a separate agreement with TMDB first. | Done (policy; stated on the About page) |
| TMDB-4 | Never publish the database or another bulk copy of TMDB data for download (DB-6, DB-7). | Done |
| TMDB-5 | Feeds and open JSON carry no TMDB data. They contain titles and years from the source list, engagement dates, CineFeedarr's own foreign and independent labels, preset membership, and TMDB and IMDb ids. Ratings, vote counts, genres, overviews and poster URLs appear only on CineFeedarr's pages, with TMDB attribution. Filtering and ranking still use TMDB data internally. | Done |
| TMDB-6 | Use shared source-aware matching orchestration. Exact trusted TMDB or IMDb ids may resolve directly; non-Letterboxd title searches use metadata-aware candidate scoring for title, original title, year, director, runtime and production country. | Done |
| TMDB-7 | Automatically accept strong, uniquely separated heuristic matches; keep ambiguous matches available for manual review and prevent them from creating catalog records until a source-scoped approval is recorded. | Done |

### Build and scheduling

| ID | Requirement | Status |
| --- | --- | --- |
| BLD-1 | Provide the commands `fetch-db`, `sync` (incremental by default; `--full` re-scans every registered source page), `build`, `preview` and `deploy` under `python -m cinefeedarr`. They run on Windows, macOS and Linux. | Done |
| BLD-2 | GitHub Actions workflows only call those commands: a daily incremental build and a weekly full re-scan, each followed by a deploy. | Done |
| BLD-3 | Only one scheduled build runs at a time (a workflow concurrency group). | Done |
| BLD-4 | When a source fails or answers with a bot challenge, the build fails loudly and the live site keeps its last good version. | Done |
| BLD-5 | The build records each sync run (start, mode, counts, errors) in the database and shows recent runs on the About page and in `status.json`. | Done |
| BLD-6 | `sync` processes every registered source by default; `--source` limits a run to one source and `--all-sources` explicitly selects all registered sources. | Done |

### Local build and preview

Anyone can build and view the full site locally, with nothing installed beyond Python 3.11 or newer and a free TMDB API key.

| ID | Requirement | Status |
| --- | --- | --- |
| LOC-1 | `preview` serves `dist/` at `http://localhost:8000` and answers the Function's routes in-process with the same code, so custom feeds and the movie list work locally without Azure tools. | Done |
| LOC-2 | With the build token in `.env`, a local build can start from the live database (`fetch-db`), so it takes minutes instead of the hour a full sync needs. Without it, `sync --full` builds the database from scratch; the default sync processes every registered source, and IFFR browser verification requires a visible first run. | Done |
| LOC-3 | The usage guide documents the local steps below, including where to put the TMDB key and how to build from scratch with `sync --full`. | Done |

The local steps, as the [usage guide](usage.md#2-build-and-view-the-site-locally) documents them:

1. Install Python 3.11 or newer, then create and activate a virtual environment: `python -m venv .venv`, then `.venv\Scripts\activate` on Windows or `source .venv/bin/activate` on macOS and Linux.
2. Install the dependencies: `pip install -r requirements-dev.txt`.
3. Copy `.env.example` to `.env` and set `TMDB_API_KEY`.
4. Get the database: if you have the build token, set `BUILD_TOKEN` in `.env` and run `python -m cinefeedarr fetch-db` to download the live one. Otherwise skip this step and use `sync --full` in the next one (about an hour).
5. Update it: `python -m cinefeedarr sync`.
6. Build the site: `python -m cinefeedarr build`, which writes it to `dist/`.
7. View it: `python -m cinefeedarr preview`, then open `http://localhost:8000`.

### Filtering and presets

| ID | Requirement | Status |
| --- | --- | --- |
| FLT-1 | Filter by engagement date, release year, TMDB rating, vote count, genre (any or all, or excluded), language, country, foreign, independent and title. | Done |
| FLT-2 | Rank by a Bayesian weighted rating, so films with few votes don't outrank widely rated ones. | Done |
| FLT-3 | Reject unknown filter parameters with 422. | Done |
| FLT-4 | Store presets as data, and allow extra filters on top of a preset in custom feeds. | Done |
| FLT-5 | Make independent-film detection configurable through environment variables (extend or replace). | Done |
| FLT-6 | The Explore page sends its filters to the Function, which returns the matching films as rendered HTML for the page (not as data), and shows the matching custom feed URL. | Done |

| Preset | Definition |
| --- | --- |
| A. `angelika-top-100` | The 100 best critically acclaimed films ever shown: rating ≥ 7.0, votes ≥ 1,000, top 100 by weighted rating |
| B. `angelika-90s-2000s` | Critically acclaimed films from the 1990s and 2000s: released 1990–2009, rating ≥ 7.0, votes ≥ 500 |
| C. `angelika-last-5-years` | Critically acclaimed films shown in the last 5 years: engagement date in the last 5 years, rating ≥ 7.0, votes ≥ 500, newest first |
| D. `angelika-foreign-indie` | The best foreign and independent films: foreign or independent, rating ≥ 7.0, votes ≥ 300, top 100 |

### Radarr feeds and downloads

| ID | Requirement | Status |
| --- | --- | --- |
| FEED-1 | Publish each preset as static RSS for Radarr's RSS List, `/feeds/<preset>.rss`, and as JSON for Radarr's StevenLu Custom, `/feeds/<preset>.json`. Following TMDB-5, RSS items carry the source list's title and year, a link to the film's page and its engagement date; StevenLu entries carry `title` and `imdb_id` only, with no `poster_url`. Radarr fetches film details from TMDB itself. | Done |
| FEED-2 | Feeds need no authentication, are served with the right content types and an hour of `Cache-Control`, set in the Static Web Apps configuration. | Done |
| FEED-3 | Offer every feed as a file download named `cinefeedarr-<preset>-<date>.rss` or `.json`. | Done |
| FEED-4 | Serve custom feeds with any filter at `/feeds/custom.rss` and `/feeds/custom.json`, rewritten to the Function. | Done |
| FEED-5 | Show copyable feed URLs and Radarr setup steps on the site. | Done |
| FEED-6 | Test end to end against a real Radarr instance in CI. | Deferred |
| FEED-7 | Generate collection-scoped RSS and JSON feeds from source-provenance-aware membership without changing existing preset feed URLs. | Done |

### Public data

| ID | Requirement | Status |
| --- | --- | --- |
| PUBLIC-1 | Publish static JSON under `/data/v1/`: `movies.json` (every listed film), `presets.json`, `presets/<preset>.json`, `genres.json` (the genre names usable as filters) and `status.json`. Film entries follow TMDB-5: facts and ids only. | Done |
| PUBLIC-2 | The Function serves `/api/v1/movies` with every filter, paging (up to 200 per page) and sorting. Filters and sorting may use TMDB data; results follow TMDB-5. | Done |
| PUBLIC-3 | Open CORS for GET on all JSON; use RFC 9457 problem+json errors from the Function; put breaking changes in `v2` paths. | Done |
| PUBLIC-4 | Document every file and endpoint, with examples, in the API guide. | Done |

### Web UI

| ID | Requirement | Status |
| --- | --- | --- |
| UI-1 | Static pages: home (collections and preset cards), one page per preset, Explore (filter builder with a live feed URL), one page per film, data (how to use the JSON and feeds), About (attribution, last build and recent sync runs). | Done |
| UI-2 | Pages work without JavaScript, except Explore, which needs it for live filtering. | Done |

### Hosting

| ID | Requirement | Status |
| --- | --- | --- |
| HOST-1 | Configure the build through environment variables; secrets (`TMDB_API_KEY`, `BUILD_TOKEN`, the Static Web Apps deploy token) live in `.env` locally and in GitHub secrets for workflows. | Done |
| HOST-2 | Ship a `staticwebapp.config.json` with routes, rewrites, content types, cache headers and a 404 page. | Done |
| HOST-3 | `deploy` uploads `dist/` and the Function to Azure Static Web Apps. | Done |
| HOST-4 | Document setting up the Static Web App, binding `cinefeedarr.app`, and the GitHub secrets the workflows need. | Done |
| HOST-5 | Stay within the Free plan's limits: 250 MB per deployment and 100 GB of bandwidth a month. Posters load from TMDB's image servers, not from the site. | Done (a full build is about 40 MB, most of it the Function's Python packages) |
| HOST-6 | Document what another host needs: static file hosting, plus somewhere to run the Function for custom feeds and the movie list. | Done |
| HOST-7 | The Function runs on Python 3.11 (`"apiRuntime": "python:3.11"` in `staticwebapp.config.json`). The package supports Python 3.11 and newer, and CI tests on 3.11 so the shared code always runs in the Function. | Done |

## Non-functional requirements

These are targets; none have been measured on a deployed site yet.

| Area | Requirement |
| --- | --- |
| Performance | Static pages and feeds are served from Azure's edge; Function responses under 1 second when warm, with cold starts of a few seconds accepted |
| Reliability | A failed build never replaces the live site; builds are idempotent; a missing or broken database recovers through a full sync |
| Freshness | Lists are at most a day old |
| Security | No server-side state or user input is stored; secrets only in `.env` and GitHub secrets; the Function is read-only with validated inputs and parameterized queries; Cloudflare limits Function requests per IP ([hosting guide](hosting.md#rate-limiting-the-function)) |
| Compliance | TMDB's API terms (see [TMDB terms](#tmdb-terms)); polite, identified scraping that never bypasses bot protection |
| Observability | Workflow logs; sync history in the database, on the About page and in `status.json` |
| Quality | Python 3.11 and newer (CI on 3.11 and 3.12), ruff, pytest with no live network calls; CI on every push |

## Open questions

- **StevenLu without posters (FEED-1):** confirm Radarr's StevenLu Custom import accepts entries with no `poster_url`.
- **TMDB confirmation (TMDB-5):** optionally ask TMDB to confirm the facts-and-ids rule before launch.

## References

- [Radarr supported lists: RSS List and StevenLu Custom](https://wiki.servarr.com/radarr/supported#rssimport)
- [Letterboxd: Angelika Film Center NY openings](https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/)
- [TMDB developer FAQ](https://developer.themoviedb.org/docs/faq)
- [TMDB getting started](https://developer.themoviedb.org/docs/getting-started)
- [TMDB API terms of use](https://www.themoviedb.org/api-terms-of-use)
- [Azure Static Web Apps hosting plans](https://learn.microsoft.com/en-us/azure/static-web-apps/plans)
- [Azure Static Web Apps quotas](https://learn.microsoft.com/en-us/azure/static-web-apps/quotas)
- [Azure Static Web Apps supported languages and runtimes](https://learn.microsoft.com/en-us/azure/static-web-apps/languages-runtimes)
