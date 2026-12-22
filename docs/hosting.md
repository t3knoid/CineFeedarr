# Hosting

What infrastructure CineFeedarr needs, so you can choose where to publish it. Azure Static Web Apps (Free plan) is the supported platform, and its setup is in [usage.md](usage.md#5-publish-to-azure-static-web-apps). Another host works if it can serve static files and run the one Function described below, but only Azure is tested.

- [What runs where](#what-runs-where)
- [Infrastructure requirements](#infrastructure-requirements)
- [The Function](#the-function)
- [Limits on the Free plan](#limits-on-the-free-plan)
- [Rate limiting the Function](#rate-limiting-the-function)
  - [Turn on the Cloudflare proxy](#turn-on-the-cloudflare-proxy)
  - [Add the rule](#add-the-rule)
  - [Things to watch](#things-to-watch)
- [Publishing somewhere else](#publishing-somewhere-else)

## What runs where

```mermaid
flowchart LR
    subgraph runner["GitHub Actions runner (or your machine)"]
        fetch["fetch-db"] --> sync["sync"] --> build["build"] --> deploy["deploy"]
    end
    sync -->|source adapter| lb["letterboxd.com"]
    sync -->|browser / HTTP / fixture| iffr["iffr.com"]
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
| Build runner | Python 3.11 or newer, with outbound HTTPS to `letterboxd.com`, `api.themoviedb.org` and the live site. IFFR browser syncs also need `iffr.com`, Playwright Chromium and a persistent verified profile. A first build from scratch takes about an hour; later ones a few minutes. `deploy` also needs Node.js 18 or newer for the Static Web Apps CLI. |
| Static hosting | Serves `dist/site/` over HTTPS with the behaviour in `staticwebapp.config.json`: `/feeds/custom.rss` and `/feeds/custom.json` rewritten to the Function, `application/rss+xml` for `.rss`, an hour of `Cache-Control` and open CORS on `/feeds/*` and `/data/v1/*`, `/404.html` for missing pages, and a redirect from `/movies/680` to `/movies/680/`. |
| Function | Runs `dist/api/` on Python 3.11 for every `/api/*` route. See [The Function](#the-function). |
| Storage | None between builds. The database ships inside each deploy, read-only. |
| Secrets | `TMDB_API_KEY` and `BUILD_TOKEN` for the build; `BUILD_TOKEN` also as a setting on the Function; a deployment credential for the host. |
| Scheduling | Something that runs the five commands daily, and with `sync --all-sources --full` weekly. [build.yml](../.github/workflows/build.yml) does this in GitHub Actions, one run at a time. The workflow uses IFFR fixture snapshots; live IFFR browser sync remains a local, verified-profile operation. |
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
| Size of one deployment | 250 MB | About 40 MB for the full Angelika catalog: about 8 MB of site (about 1,700 pages, feeds and JSON) and 32 MB of Function, mostly its Python packages |
| Bandwidth | 100 GB a month | Pages and feeds are small; posters come from TMDB |
| Custom domains | 2, with free certificates | `cinefeedarr.app`, and optionally `www` |
| Managed Functions | Included | One |

See [Static Web Apps quotas](https://learn.microsoft.com/azure/static-web-apps/quotas) and [plans](https://learn.microsoft.com/azure/static-web-apps/plans) for the current figures.

## Rate limiting the Function

The Function is the only part of the site that costs work per request. Cloudflare limits how often one IP address can call it. Static pages, the preset feeds and `/data/v1` files aren't limited; they're served from Azure's edge.

This is a rate limit, not a bot check: Radarr and other apps can still use every feed and endpoint without keys or challenges (see [requirements](requirements.md#decisions-from-review)).

### Turn on the Cloudflare proxy

Rate limiting only works on traffic that passes through Cloudflare. Do this only after both custom domains show **Ready** in the Static Web App's **Custom domains** page. While they're proxied, Azure can't see the `www` CNAME to validate it.

1. **SSL/TLS → Overview:** set the encryption mode to **Full (strict)**. Never use Flexible: Cloudflare would call Azure over HTTP, Azure redirects to HTTPS, and the browser loops.
2. **DNS → Records:** set the `cinefeedarr.app` and `www` CNAME records to **Proxied** (orange cloud). Leave the TXT record alone.
3. Check that `https://cinefeedarr.app/` and `https://cinefeedarr.app/feeds/angelika-top-100.rss` still load.

### Add the rule

**Security → WAF → Rate limiting rules → Create rule** (one rule is included in the Free plan):

| Setting | Value |
| --- | --- |
| Rule name | `Function rate limit` |
| If incoming requests match | URI Path *starts with* `/api/`, **or** URI Path *equals* `/feeds/custom.rss`, **or** URI Path *equals* `/feeds/custom.json` |
| Expression (Edit expression) | `(starts_with(http.request.uri.path, "/api/")) or (http.request.uri.path in {"/feeds/custom.rss" "/feeds/custom.json"})` |
| With the same characteristics | IP |
| When rate exceeds | 40 requests per 10 seconds |
| Then take action | Block |
| For duration | 10 seconds |

If the plan doesn't allow `starts_with` or the `in` set, match **URI Path** *contains* `/api/` or *contains* `/feeds/custom.`, which covers the same requests.

Why 40 per 10 seconds: Explore waits 300 ms after each change before it asks the Function (`hx-trigger="change delay:300ms"`), so even fast clicking stays near 3 requests a second; Radarr reads each custom feed once every few hours; and an app paging through `/api/v1/movies` 200 films at a time needs fewer than 10 requests for the whole catalog. `fetch-db` makes one request per build.

To check it: **Security → Events** lists blocked requests. A blocked client gets HTTP 429 for 10 seconds.

### Things to watch

- **Certificate renewal:** Azure renews the free certificates itself. If a renewal fails while the records are proxied, Full (strict) mode makes Cloudflare refuse the expired certificate, and the site shows a 526 error. If that happens, set the records back to DNS only until the certificate is renewed.
- **Turning the proxy off again** removes the rate limit, but nothing else breaks.

## Publishing somewhere else

The static half works on any static host: upload `dist/site/` and recreate the rules in `staticwebapp.config.json` in that host's own configuration.

The dynamic half needs somewhere to run `cinefeedarr.handler.Runtime`. It's plain Python with no Azure dependency: build a `Runtime` with `Runtime.from_dir("dist/api")` and pass it each request's method, path, query pairs and headers. `preview.py` is a working example over Python's `http.server`. Wrap it in your platform's function or container format, route `/api/*` and the two custom feed paths to it, and set `BUILD_TOKEN`.

If you skip the dynamic half, the preset pages, feeds and `/data/v1` files still work. Explore, custom feeds, `/api/v1/movies` and `fetch-db` don't; without `fetch-db`, every build becomes a full sync.

To point `fetch-db` at another host, set `SITE_URL`. Replace the `deploy` step in the workflow with your host's upload command.
