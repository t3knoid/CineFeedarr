# CineFeedarr

**Discover Great Films. Build a Better Radarr Library.**

Explore carefully curated collections of critically acclaimed, independent, and international films. Browse, discover, and import movie lists directly into Radarr. CineFeedarr enriches each film with TMDB data, filters for acclaimed titles, and publishes every list as a **Radarr import feed**, a downloadable file and open JSON. The public site is [cinefeedarr.app](https://cinefeedarr.app).

- **First collection, Angelika Film Center, NYC:** every film that played at 18 W Houston St since 1989, from the Letterboxd list [Angelika Film Center NY openings](https://letterboxd.com/rundmc/list/angelika-film-center-ny-openings/) by rundmc. That's about 2,000 films matched to TMDB.
- **International & Arthouse source:** IFFR festival editions and programme sections, including Tiger Competition, Big Screen Competition, Bright Future, Harbour, Cinema Regained and Limelight. IFFR source records retain their festival edition and programme membership.
- **Ready-made lists:** the top 100, the 1990s and 2000s, the last 5 years, and foreign and independent films. You can also build your own from date, release year, rating, votes, genre, language and country.
- **More collections planned:** Criterion Collection selections, Cannes favorites, Sundance discoveries and classic cinema (see [requirements](docs/requirements.md#collections)).
- **Radarr:** every list is a feed URL for Radarr's *StevenLu Custom* (JSON) or *RSS List* import.
- **How it's built:** a static site rebuilt daily by GitHub Actions with the same commands you run locally, plus one small Azure Function for custom feeds and filtered queries. The unattended workflow syncs all registered sources using repository IFFR fixture snapshots; live IFFR browser syncs run locally with a persistent verified profile. Hosted free on Azure Static Web Apps.

## Build and view it locally

Needs Python 3.11 or newer and a free TMDB key ([how to get one](docs/usage.md#tmdb-api-key)).

```bash
python -m venv .venv
.venv\Scripts\activate              # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
python -m playwright install chromium
cp .env.example .env                # set TMDB_API_KEY
python -m cinefeedarr sync          # all registered sources; IFFR opens a visible browser first
python -m cinefeedarr build         # writes the site to dist/
python -m cinefeedarr preview       # http://localhost:8000
```

With the build token you can start from the live database instead: set `BUILD_TOKEN` in `.env` and run `python -m cinefeedarr fetch-db` before `sync`. The full steps are in the [usage guide](docs/usage.md#2-build-and-view-the-site-locally).

## Documentation

| Document | Covers |
| --- | --- |
| [Usage](docs/usage.md) | Credentials, building and viewing the site locally, every command and setting, publishing to Azure Static Web Apps and binding the domain, Radarr setup, fixing films |
| [API reference](docs/api.md) | Feeds, the open JSON files, the Function's endpoints, filter parameters and the data policy |
| [Hosting](docs/hosting.md) | What the site needs from a host, the Function, Free plan limits, and publishing elsewhere |
| [Development](docs/development.md) | How the lists are generated, step by step; data model; project layout; tests, migrations, CI |
| [Requirements](docs/requirements.md) | Goals, decisions, and each requirement with its status |

## Credits

Film lists curated by rundmc on Letterboxd and IFFR. Metadata from TMDB: *this website uses TMDB and the TMDB APIs but is not endorsed, certified, or otherwise approved by TMDB.* CineFeedarr is non-commercial and isn't affiliated with Radarr, Letterboxd, IFFR or the Angelika Film Center. [htmx](https://htmx.org) is bundled in `cinefeedarr/static/` under its own license.
