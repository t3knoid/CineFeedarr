# Usage

How to get the credentials CineFeedarr needs, configure it, build and view the site on your own machine, publish it to Azure Static Web Apps, and connect Radarr. To publish somewhere other than Azure, see [hosting.md](hosting.md).

- [1. Get credentials](#1-get-credentials)
  - [TMDB API key](#tmdb-api-key)
  - [Build token](#build-token)
  - [Static Web Apps deployment token](#static-web-apps-deployment-token)
- [2. Build and view the site locally](#2-build-and-view-the-site-locally)
- [3. Commands](#3-commands)
- [4. Configuration reference](#4-configuration-reference)
  - [Core and build](#core-and-build)
  - [Sources and TMDB](#sources-and-tmdb)
  - [Selecting sources](#selecting-sources)
  - [Lists and ranking](#lists-and-ranking)
- [5. Publish to Azure Static Web Apps](#5-publish-to-azure-static-web-apps)
  - [Create the Static Web App](#create-the-static-web-app)
  - [Add the GitHub secrets](#add-the-github-secrets)
  - [First deploy](#first-deploy)
  - [Bind cinefeedarr.app](#bind-cinefeedarrapp)
  - [TMDB logo](#tmdb-logo)
- [6. Add a list to Radarr](#6-add-a-list-to-radarr)
- [7. Day-to-day maintenance](#7-day-to-day-maintenance)
  - [Fixing a film](#fixing-a-film)
  - [Checking build health](#checking-build-health)
  - [Recovering the database](#recovering-the-database)

## 1. Get credentials

Only the TMDB key is needed to build the site locally. The other two are for the live site.

| Credential | Needed for | Where it goes |
| --- | --- | --- |
| TMDB API key or read access token | Ratings, votes, genres, posters (required) | `TMDB_API_KEY` in `.env`; GitHub secret `TMDB_API_KEY` |
| Build token | Downloading the live database (`fetch-db`) | `BUILD_TOKEN` in `.env`; GitHub secret `BUILD_TOKEN`; Static Web Apps app setting `BUILD_TOKEN` |
| Static Web Apps deployment token | Publishing (`deploy`) | GitHub secret `SWA_DEPLOYMENT_TOKEN`; `.env` only if you deploy by hand |

### TMDB API key

TMDB's API is free for non-commercial use, with attribution. The site already shows the required attribution on every page and in its JSON.

1. Create a free account at [themoviedb.org](https://www.themoviedb.org/signup) and confirm your email.
2. On a desktop browser, open **Settings → API** ([themoviedb.org/settings/api](https://www.themoviedb.org/settings/api)). TMDB notes that the registration pages aren't built for mobile.
3. Request a key and accept the [terms of use](https://www.themoviedb.org/api-terms-of-use).
4. The API page then shows two credentials. Either works; paste one into `TMDB_API_KEY`:
   - **API Key**: a short hex string, sent as the `api_key` query parameter.
   - **API Read Access Token**: a long token starting with `eyJ`, sent as an `Authorization: Bearer` header. TMDB recommends this one.

   CineFeedarr detects which one you gave it from the `eyJ` prefix. Both give the same access.

References: [TMDB getting started](https://developer.themoviedb.org/docs/getting-started), [authentication](https://developer.themoviedb.org/docs/authentication-application), [FAQ](https://developer.themoviedb.org/docs/faq).

### Build token

A long random value you make yourself. The live Function only hands its database to requests that send it:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set the same value in all three places listed above. Anyone with it can download the database, so share it only with people who build the site.

### Static Web Apps deployment token

In the Azure portal, open the Static Web App and choose **Manage deployment token** on its Overview page. Copy the token into the GitHub secret `SWA_DEPLOYMENT_TOKEN`. **Reset** there invalidates the old one.

## 2. Build and view the site locally

You need Python 3.11 or newer and a TMDB key. Nothing else is required: `preview` answers the Function's routes itself, so you don't need Azure tools or Node.js.

1. Install Python 3.11 or newer, then create and activate a virtual environment:

   ```bash
   python -m venv .venv
   .venv\Scripts\activate          # Windows
   source .venv/bin/activate       # macOS and Linux
   ```

2. Install the dependencies:

   ```bash
   pip install -r requirements-dev.txt
   ```

3. Copy `.env.example` to `.env` and set `TMDB_API_KEY`.

4. Get the database. If you have the build token, set `BUILD_TOKEN` in `.env` and download the live one:

   ```bash
   python -m cinefeedarr fetch-db
   ```

   Otherwise skip this step: the next one then builds the database from scratch, which takes about an hour.

5. Update the database:

   ```bash
   python -m cinefeedarr sync          # legacy Letterboxd-only sync
   python -m cinefeedarr sync --full   # re-read every page of the Letterboxd list
   ```

   From scratch, the default `sync` reads one Letterboxd page per film (about 2,000) at one request
   per second and fetches each film from TMDB. After that it only reads pages for new films. The
   default remains Letterboxd-only for backward compatibility.

6. Build the site into `dist/`:

   ```bash
   python -m cinefeedarr build
   ```

7. View it:

   ```bash
   python -m cinefeedarr preview
   ```

   Then open `http://localhost:8000`. Explore, custom feeds and `/api/v1/movies` work too. Press Ctrl+C to stop.

Feed URLs and links in a local build start with `PUBLIC_BASE_URL` (`http://localhost:8000` by default), so Radarr on the same machine can use them while `preview` runs. To reach `preview` from other machines, run it with `--host 0.0.0.0` and build with `PUBLIC_BASE_URL` set to an address they can reach.

## 3. Commands

Every command is `python -m cinefeedarr <command>`. The build workflow only calls these, so anything it does you can repeat locally.

| Command | What it does |
| --- | --- |
| `fetch-db` | Downloads the live database from `SITE_URL/api/internal/catalog-db` with `BUILD_TOKEN`, checks it's valid SQLite and passes an integrity check, then replaces the local database (keeping the old one as `.bak`). If the token is missing or the download fails, it says why, leaves the local database alone and exits successfully, so `sync` carries on. Add `--strict` to fail instead. |
| `sync` | Incremental sync: source records, TMDB matching and enrichment, a refresh of the 300 stalest films, classification and overrides. With no source option it retains the legacy Letterboxd-only behavior. `--full` re-reads every source page; `--refresh` only refreshes TMDB data and applies overrides. `--source letterboxd` or `--source iffr` runs one explicitly selected source. `--all-sources` runs Letterboxd and IFFR independently. One source failing does not prevent the other source from completing, but the command exits with a failure if any source failed. |
| `build` | Renders the site into `dist/site/` and bundles the Function with a read-only copy of the database into `dist/api/`. It installs the Function's packages into `dist/api/python_packages/` with pip, which needs network access; `--no-packages` skips that for a quick local build to `preview`, but `deploy` refuses such a build. Refuses to build an empty catalog unless you add `--allow-empty`. A failed build leaves the previous `dist/` as it was. |
| `preview` | Serves `dist/` at `http://localhost:8000` the way Static Web Apps does, including the Function's routes. `--port` and `--host` change the address. |
| `deploy` | Uploads `dist/site` and `dist/api` to Azure Static Web Apps with the Static Web Apps CLI (run through `npx`, so it needs Node.js 18 or newer) and `SWA_DEPLOYMENT_TOKEN`. `--dry-run` prints the command instead. |
| `init-db` | Creates or migrates the database and adds the default presets. Every other command that opens the database does this itself. |

## 4. Configuration reference

All configuration comes from environment variables. Locally, the commands also read a `.env` file; [.env.example](../.env.example) lists the common variables. Names are case-insensitive.

### Core and build

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./data/cinefeedarr.db` | The working SQLite database. |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Base URL written into pages, feeds and JSON. The scheduled build sets `https://cinefeedarr.app`. |
| `DIST_DIR` | `dist` | Where `build` writes and `preview` and `deploy` read. |
| `SITE_URL` | `https://cinefeedarr.app` | The live site `fetch-db` downloads from. |
| `BUILD_TOKEN` | empty | Shared secret for the database download. |
| `SWA_DEPLOYMENT_TOKEN` | empty | Static Web Apps deployment token for `deploy`. |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |

### Sources and TMDB

| Variable | Default | Description |
| --- | --- | --- |
| `TMDB_API_KEY` | empty | v3 API key or read access token. Without it, films are matched but not enriched, and only enriched films are listed. |
| `TMDB_REQUEST_DELAY` | `0.05` | Seconds between TMDB calls (20/s at most; TMDB's limit is around 40/s). |
| `TMDB_REFRESH_BATCH` | `300` | Films whose TMDB data is refreshed per sync, oldest first. |
| `LETTERBOXD_LIST_URL` | the rundmc Angelika list | Source list. Any public Letterboxd list in the same format works. |
| `LETTERBOXD_REQUEST_DELAY` | `1.0` | Seconds between Letterboxd requests. |
| `IFFR_FIXTURE_PATHS` | empty | Comma-separated saved IFFR HTML files. When set, IFFR uses those files instead of live retrieval. |
| `IFFR_FESTIVAL_YEAR` | `2025` | IFFR festival year to parse. |
| `IFFR_FESTIVAL_SECTION` | `tiger-competition` | IFFR section slug. |
| `IFFR_MIN_RUNTIME` | `70` | Minimum runtime for IFFR film cards. |
| `IFFR_LISTING_URL` | IFFR 2025 Tiger Competition URL | Live IFFR listing root. Used only when `IFFR_FIXTURE_PATHS` is empty. |
| `IFFR_REQUEST_DELAY_SECONDS` | `2.0` | Delay between live IFFR listing pages. |
| `IFFR_TIMEOUT_SECONDS` | `20.0` | Timeout for each live IFFR request. |
| `IFFR_MAX_PAGES` | `10` | Maximum live IFFR listing pages. |
| `SOURCE_COLLECTIONS_JSON` | `{}` | Optional JSON object mapping source names to collection slugs. Defaults map `letterboxd` to `angelika` and `iffr` to `international-arthouse`. |
| `USER_AGENT` | `CineFeedarr/0.1 (...)` | Identifies the scraper. |

### Lists and ranking

| Variable | Default | Description |
| --- | --- | --- |
| `ACCLAIM_MIN_RATING` | `7.0` | TMDB rating that counts as acclaimed. |
| `ACCLAIM_MIN_VOTES` | `500` | Minimum TMDB votes that counts as acclaimed. |
| `WEIGHTED_RATING_PRIOR_VOTES` | `1000` | Vote prior *m* in the weighted rating; see [development.md](development.md#8-filter-rank-and-render-build-and-function). |
| `INDIE_DISTRIBUTORS` | empty | Comma-separated companies to count as independent or specialty labels. |
| `MAJOR_STUDIOS` | empty | Comma-separated companies to count as major studios. |
| `INDIE_LISTS_MODE` | `extend` | `extend` adds the two lists above to the built-in ones; `replace` uses only yours. |
| `API_PAGE_DEFAULT`, `API_PAGE_MAX` | `50`, `200` | Default and largest page size of `/api/v1/movies`. |
| `FEED_MAX` | `1000` | Most items in one custom feed. |
| `SEED_OVERRIDES_PATH` | `data/overrides.yaml` | Manual corrections file. |

Indie list changes apply on the next sync. The thresholds, page sizes and base URL apply on the next build; `build` writes them into `dist/api/settings.json` so the Function uses the same values.

### Selecting sources

The default `sync` remains Letterboxd-only. Use the explicit source options when you want the
multi-source pipeline:

```bash
python -m cinefeedarr sync --source letterboxd
python -m cinefeedarr sync --source iffr
python -m cinefeedarr sync --all-sources
```

`--source` and `--all-sources` are mutually exclusive. `--all-sources` runs the registered
Letterboxd and IFFR adapters independently. IFFR is opt-in: set valid saved HTML paths in
`IFFR_FIXTURE_PATHS` to use fixtures, otherwise the selected IFFR source uses the bounded live
provider. A source failure is reported separately and does not stop another source from completing.

IFFR source records are normalized before storage. Their canonical IFFR URL is the stable
`external_id`; director, country, runtime, festival and premiere metadata are preserved. Heuristic
TMDB candidates remain pending manual review and do not enter the catalog automatically.

## 5. Publish to Azure Static Web Apps

The Free plan covers everything CineFeedarr needs: static hosting, one managed Function, two custom domains with free certificates, 100 GB of bandwidth a month and 250 MB per deployment. A build of the full Angelika catalog is about 40 MB, most of it the Function's Python packages.

### Create the Static Web App

There are two ways to create it: deploy the Bicep template in [azure/](../azure/), which also sets `BUILD_TOKEN` and keeps the custom domains bound; or use the portal or the Azure CLI. Use one of them, not both, so the app's settings have a single source.

#### With Bicep

[azure/main.bicep](../azure/main.bicep) describes the Static Web App (Free plan), its `BUILD_TOKEN` app setting and the two custom domains. [azure/main.bicepparam](../azure/main.bicepparam) holds the non-secret values: name, region and domain. The build token isn't stored in the repository. The parameters file reads it from the `BUILD_TOKEN` environment variable when you deploy.

You need the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli), which installs Bicep on first use.

```bash
az login
az group create -n cinefeedarr -l eastus2        # once; skip if the resource group exists

export BUILD_TOKEN=<your build token>            # PowerShell: $env:BUILD_TOKEN = "<your build token>"

# Preview what would change, then deploy.
az deployment group what-if -g cinefeedarr -f azure/main.bicep -p azure/main.bicepparam
az deployment group create  -g cinefeedarr -f azure/main.bicep -p azure/main.bicepparam

# The deployment token for the SWA_DEPLOYMENT_TOKEN GitHub secret.
az staticwebapp secrets list -n CineFeedarr -g cinefeedarr --query "properties.apiKey" -o tsv
```

The template doesn't output the deployment token. Deployment outputs stay in the resource group's deployment history, where anyone who can read the group would see it.

On a **new** Static Web App, add `-p bindDomains=false` to both commands. Azure waits for a custom domain to validate, so binding the domains before their DNS records exist stalls the deployment. Bind them as described in [Bind cinefeedarr.app](#bind-cinefeedarrapp), then deploy again without the override so the template keeps them bound.

Things to know:

- **App settings are replaced on every deployment.** The template sets exactly the settings it lists, currently only `BUILD_TOKEN`. A setting added in the portal disappears at the next deployment unless it's also added to `appSettings` in `main.bicep`.
- **Deployments are incremental.** Removing a resource from the template doesn't delete it from Azure.
- **DNS records stay with your DNS provider.** The template binds the domains in Azure but can't create the Cloudflare records.
- Run `what-if` first after editing the template, to see exactly what would change.

#### With the portal

1. In the [Azure portal](https://portal.azure.com), choose **Create a resource → Static Web App**.
2. Pick a resource group, name it (for example `cinefeedarr`), choose the **Free** plan and a region.
3. Under **Deployment details**, choose **Other**. The repository's own workflow deploys with a token, so Azure doesn't need to create one.
4. Create it. Open the application overview and select **Manage deployment token** and copy the token. Use this as the value for SWA_DEPLOYMENT_TOKEN.
5. Under **Settings → Environment variables** (production), add `BUILD_TOKEN` with your build token. The Function reads it to protect the database download.

#### With the Azure CLI

```bash
az staticwebapp create -n cinefeedarr -g cinefeedarr --location eastus2 --sku Free
az staticwebapp secrets list -n cinefeedarr -g cinefeedarr --query "properties.apiKey" -o tsv
az staticwebapp appsettings set -n cinefeedarr -g cinefeedarr --setting-names BUILD_TOKEN=<token>
```

### Add the GitHub secrets

In the repository's **Settings → Secrets and variables → Actions**, add these repository secrets:

| Secret | Value |
| --- | --- |
| `TMDB_API_KEY` | Your TMDB credential |
| `BUILD_TOKEN` | The build token (the same value as the app setting) |
| `SWA_DEPLOYMENT_TOKEN` | The deployment token |

### First deploy

Run the **Build and deploy** workflow from the Actions tab and tick **Re-scan every page of the source list**. On the first run `fetch-db` finds no live database, so `sync` builds one from scratch (about an hour), then `build` and `deploy` publish the site. After that the workflow runs daily at 06:00 UTC and does a full re-scan on Sundays at 07:00 UTC.

### Bind cinefeedarr.app

1. In the Static Web App, open **Custom domains → Add → Custom domain on other DNS**.
2. For the apex `cinefeedarr.app`, choose **TXT** validation. Add the TXT record it shows at your DNS provider, then an `ALIAS`, `ANAME` or flattened `CNAME` record pointing at the app's `*.azurestaticapps.net` host name. If your DNS provider has none of those, use an A record to the address the portal shows.
3. Optionally add `www.cinefeedarr.app` as a `CNAME` to the same host name.
4. Azure issues and renews the certificates for free once validation passes.

With Cloudflare as the DNS provider, keep both records **DNS only** (grey cloud) until both domains show **Ready**. A proxied CNAME hides the `*.azurestaticapps.net` target, so `www` never validates. Proxying can be turned on afterwards; see [hosting.md](hosting.md#rate-limiting-the-function).

If you created the app with Bicep and `bindDomains=false`, deploy the template again without the override once both domains are Ready. For domains that are already validated, this changes nothing; it records them in the template.

The workflow already builds with `PUBLIC_BASE_URL=https://cinefeedarr.app` and `SITE_URL=https://cinefeedarr.app`. Until the domain is bound, set both to the `*.azurestaticapps.net` address in [build.yml](../.github/workflows/build.yml).

### TMDB logo

The footer shows TMDB's "Alt short (blue)" logo next to the attribution notice (TMDB-2). It's bundled as `cinefeedarr/static/tmdb-logo.svg`, taken from TMDB's [logos and attribution page](https://www.themoviedb.org/about/logos-attribution?language=en-US); see [development.md](development.md#design-notes) before changing it.

## 6. Add a list to Radarr

1. In Radarr, open **Settings → Lists** and click **+**.
2. Choose a list type and paste the URL. The home page and each list's page have copy buttons.
   - **StevenLu Custom**: `https://cinefeedarr.app/feeds/angelika-top-100.json`. Matches by IMDb id, so it's the more reliable choice.
   - **RSS List**: `https://cinefeedarr.app/feeds/angelika-top-100.rss`. Radarr reads `Title (Year)` from each item.
3. Choose a root folder and quality profile, set **Monitor** and **Search on Add** as you like, and save.

The other lists are `angelika-90s-2000s`, `angelika-last-5-years` and `angelika-foreign-indie`. For your own filter, build it on the **Explore** page and copy the feed URL it shows, or write one by hand, for example `/feeds/custom.json?min_rating=7.5&genres=drama&year_from=1990`. Add `preset=angelika-top-100` to filter inside a list. All parameters are in [api.md](api.md#filter-parameters).

Every list also has **Download** buttons that save it as `cinefeedarr-<list>-<date>.rss` or `.json`, for importing by file.

The build also writes collection-scoped feeds for `angelika` and `international-arthouse`:

- `https://cinefeedarr.app/feeds/angelika.json`
- `https://cinefeedarr.app/feeds/angelika.rss`
- `https://cinefeedarr.app/feeds/international-arthouse.json`
- `https://cinefeedarr.app/feeds/international-arthouse.rss`

These collection feeds are separate from the existing Angelika preset URLs. A collection may contain
movies from multiple sources, and one verified movie may belong to more than one collection.

## 7. Day-to-day maintenance

### Fixing a film

When a film is matched wrong, missing or shouldn't be listed, add an override to [data/overrides.yaml](../data/overrides.yaml) in a pull request. Overrides are applied after every sync, so the next scheduled build picks it up; run the workflow by hand to apply it sooner.

```yaml
- action: force_match        # use this TMDB film for a Letterboxd slug
  external_id: another-world-2025-2
  tmdb_id: 123456
- action: exclude            # hide a film everywhere
  tmdb_id: 123456
- action: set_field          # change one field
  tmdb_id: 76
  field: engagement_date     # or title, imdb_id, year, original_language, tmdb_rating,
  value: 1995-01-27          #    tmdb_votes, is_foreign, is_independent
- action: add                # a film missing from the source
  tmdb_id: 76
```

### Checking build health

The workflow's logs show each command's output. The About page and `/data/v1/status.json` list the last 10 sync runs with their counts and errors. A failed sync or build stops the workflow before `deploy`, so the live site keeps its last good version. A multi-source `sync` reports each source separately: a failed source does not invalidate successful source updates.

Letterboxd records that couldn't be matched stay in `source_records` with `status = 'unmatched'`
and are retried; fix persistent ones with a `force_match` override. Non-Letterboxd heuristic
candidates are stored in `match_candidates` and remain pending until a source-scoped manual
approval links them to a verified TMDB id.

### Recovering the database

If the live database is ever lost or damaged, `fetch-db` reports it and leaves the runner without a database, so the next `sync` rebuilds it from scratch. Run the workflow with **Re-scan every page of the source list** to do that on purpose.
