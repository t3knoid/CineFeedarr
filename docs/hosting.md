# Hosting

What infrastructure CineFeedarr needs, so you can choose where to publish it. Azure Static Web Apps (Free plan) is the supported platform, and its setup is in [usage.md](usage.md#5-publish-to-azure-static-web-apps). Another host works if it can serve static files and run the one Function described below, but only Azure is tested.

- [What runs where](#what-runs-where)
- [Infrastructure requirements](#infrastructure-requirements)
- [The Function](#the-function)
- [Limits on the Free plan](#limits-on-the-free-plan)
- [Publishing somewhere else](#publishing-somewhere-else)

## What runs where

```mermaid
flowchart LR
    subgraph runner["GitHub Actions runner (or your machine)"]
        fetch["fetch-db"] --> sync["sync"] --> build["build"] --> deploy["deploy"]
    end
    sync -->|scrape| lb["letterboxd.com"]
    sync -->|API| tmdb["api.themoviedb.org"]
    deploy -->|"dist/site + dist/api"| swa
    subgraph swa["Azure Static Web Apps (Free)"]
        static["Static files<br/>pages, feeds, /data/v1"]
        fn["Function (Python 3.11)<br/>/api/*, read-only SQLite"]
    end
    fn -->|"/api/internal/catalog-db<br/>(build token)"| fetch
    users["Browsers, Radarr,<br/>apps"] -->|HTTPS| static
    users -->|"custom feeds, movie list,<br/>Explore"| fn
    users -.->|posters| img["image.tmdb.org"]
```

Nothing runs between builds except the Function, which answers requests from the database shipped in the same deploy. There's no database server, cache, queue or long-running process.

## Infrastructure requirements

| Area | Requirement |
| --- | --- |
| Build runner | Python 3.11 or newer, with outbound HTTPS to `letterboxd.com`, `api.themoviedb.org` and the live site. A first build from scratch takes about an hour; later ones a few minutes. `deploy` also needs Node.js 18 or newer for the Static Web Apps CLI. |
| Static hosting | Serves `dist/site/` over HTTPS with the behaviour in `staticwebapp.config.json`: `/feeds/custom.rss` and `/feeds/custom.json` rewritten to the Function, `application/rss+xml` for `.rss`, an hour of `Cache-Control` and open CORS on `/feeds/*` and `/data/v1/*`, `/404.html` for missing pages, and a redirect from `/movies/680` to `/movies/680/`. |
| Function | Runs `dist/api/` on Python 3.11 for every `/api/*` route. See [The Function](#the-function). |
| Storage | None between builds. The database ships inside each deploy, read-only. |
| Secrets | `TMDB_API_KEY` and `BUILD_TOKEN` for the build; `BUILD_TOKEN` also as a setting on the Function; a deployment credential for the host. |
| Scheduling | Something that runs the five commands daily, and with `sync --full` weekly. [build.yml](../.github/workflows/build.yml) does this in GitHub Actions, one run at a time. |
| Outbound from browsers | Posters load from `image.tmdb.org`, so they don't count against the site's bandwidth. |

## The Function

`build` assembles a complete Python Function app in `dist/api/`:

| File | Purpose |
| --- | --- |
| `host.json` | Functions host settings |
| `requirements.txt` | The Function's packages: `azure-functions`, SQLAlchemy, pydantic-settings and Jinja2 |
| `python_packages/` | Those packages, installed by `build` as Linux wheels for Python 3.11 (about 30 MB). The entry point adds this folder to `sys.path`. |
| `catalog_api/function.json`, `catalog_api/__init__.py` | One HTTP trigger with the catch-all route `{*path}` under `/api` |
| `cinefeedarr/` | The package, without the scraper, migrations or static files |
| `catalog.db` | The database, opened read-only and immutable |
| `catalog.db.gz` | The same database, compressed, served only to the next build |
| `settings.json` | The base URL, acclaim thresholds and page limits the build used |

It reads one environment variable, `BUILD_TOKEN`. Without it, `/api/internal/catalog-db` answers 404 to everyone, and the next build starts from scratch. The other routes are listed in [api.md](api.md#function-endpoints).

Static Web Apps runs the Function on its managed Python 3.11 runtime (`"apiRuntime": "python:3.11"` in `staticwebapp.config.json`). That's why the package supports Python 3.11 and CI tests on it.

`deploy` uploads `dist/api/` as a finished app, and Static Web Apps doesn't build it or install `requirements.txt`. So `build` bundles the packages itself: it runs pip with `--platform manylinux2014_x86_64 --python-version 3.11 --only-binary=:all:`, which fetches the right Linux wheels from any build machine, Windows and macOS included. Without them, every `/api/*` route fails with a 500 because the Function can't import its dependencies. `deploy` refuses a bundle that has no `python_packages/`.

## Limits on the Free plan

| Limit | Free plan | CineFeedarr |
| --- | --- | --- |
| Size of one deployment | 250 MB | About 15 MB for the full Angelika catalog (about 2,000 film pages, feeds, JSON and the database) |
| Bandwidth | 100 GB a month | Pages and feeds are small; posters come from TMDB |
| Custom domains | 2, with free certificates | `cinefeedarr.app`, and optionally `www` |
| Managed Functions | Included | One |

See [Static Web Apps quotas](https://learn.microsoft.com/azure/static-web-apps/quotas) and [plans](https://learn.microsoft.com/azure/static-web-apps/plans) for the current figures.

## Publishing somewhere else

The static half works on any static host: upload `dist/site/` and recreate the rules in `staticwebapp.config.json` in that host's own configuration.

The dynamic half needs somewhere to run `cinefeedarr.handler.Runtime`. It's plain Python with no Azure dependency: build a `Runtime` with `Runtime.from_dir("dist/api")` and pass it each request's method, path, query pairs and headers. `preview.py` is a working example over Python's `http.server`. Wrap it in your platform's function or container format, route `/api/*` and the two custom feed paths to it, and set `BUILD_TOKEN`.

If you skip the dynamic half, the preset pages, feeds and `/data/v1` files still work. Explore, custom feeds, `/api/v1/movies` and `fetch-db` don't; without `fetch-db`, every build becomes a full sync.

To point `fetch-db` at another host, set `SITE_URL`. Replace the `deploy` step in the workflow with your host's upload command.
