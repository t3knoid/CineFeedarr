# IFFR source research tools

Research utilities supporting [CineFeedarr issue #13](https://github.com/t3knoid/CineFeedarr/issues/13), the proposed International & Arthouse collection. These are **proof-of-concept tools**, not the production source adapter. They do not update CineFeedarr's SQLite catalog or publish feeds.

## Layout

Run commands from the **repository root** (`CineFeedarr/`):

```text
cinefeedarr/research/iffr/
  iffr_poc.py           # Parse saved IFFR listing HTML into JSON and CSV
  iffr_tmdb_match.py    # Search TMDB and rank title-based candidates
  iffr_tmdb_enrich.py   # Enrich candidates with TMDB details and credits
  README.md             # This document

tests/fixtures/iffr/
  tiger-2025.html
  tiger-2025-page-2.html
```

Saved HTML fixtures are sufficient for parsing. Edge's companion `_files` directories (CSS, JS, images) are not required. Before committing third-party HTML to a public repository, check reuse/redistribution permissions; consider minimal, sanitized fixtures.

## Setup (PowerShell)

Activate CineFeedarr's virtual environment and install dependencies if missing:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install beautifulsoup4 requests python-dotenv
```

The TMDB scripts use the repository-root `.env` and the existing `TMDB_API_KEY` value, which can contain a TMDB v3 API key or a v4 read access token. Do not commit `.env`, tokens, or API keys.

**Important after moving the scripts:** `iffr_tmdb_match.py` originally computed the repository root with `Path(__file__).resolve().parents[2]`. Under `cinefeedarr/research/iffr/`, change this to `parents[3]` (or use `Path.cwd() / ".env"` when always running from the repository root). `iffr_tmdb_enrich.py` currently loads `.env` from the current working directory.

Always run these tools with `python -m` from the repository root. CineFeedarr has `cinefeedarr/sources/http.py`; executing scripts by filename from within a package directory can shadow Python's standard-library `http` package and break imports.

## Workflow

### 1. Prepare saved listing pages

Save the relevant IFFR competition listing pages as HTML in `tests/fixtures/iffr/`. The 2025 Tiger Competition uses two pages. The parser **does not fetch pages**; it only reports a next-page link. Save all pages separately.

Confirm the page actually contains film cards, not an access-denied page or an incomplete dynamically rendered response. Do not automate retrieval without confirming that the site's terms permit it.

### 2. Extract IFFR candidate films

```powershell
python -m cinefeedarr.research.iffr.iffr_poc `
    --input-dir .\tests\fixtures\iffr `
    --glob "tiger-2025*.html" `
    --year 2025 `
    --section tiger-competition `
    --min-runtime 70 `
    --output .\iffr_candidates.json
```

You may alternatively pass individual files with `--input file1.html file2.html`. Supported section values in the current proof of concept are `tiger-competition` and `big-screen-competition`.

Outputs:

- `iffr_candidates.json`
- `iffr_candidates.csv`

Each record includes title, director (possibly empty), country, runtime, festival year/section, premiere, and IFFR source URL. `tmdb_id` and `release_year` are initially null. Festival year must **not** be assumed to equal release year.

The parser deduplicates records by canonicalized source URL across supplied pages, filters by runtime, and reports unparseable cards. If cards are skipped, inspect the fixture and selectors rather than assuming those films are ineligible.

### 3. Find TMDB candidates

```powershell
python -m cinefeedarr.research.iffr.iffr_tmdb_match `
    --input .\iffr_candidates.json `
    --output .\iffr_tmdb_review.json
```

This script searches TMDB by title, compares original/translated titles, and uses festival-year proximity only as a soft signal. It produces candidate IDs and a title-based review status:

- `candidate_review`: strong title-based candidate, **not yet verified**
- `ambiguous`: competing or insufficiently separated candidates
- `not_found`: no candidates returned
- `error`: lookup failed

Optional flags include `--threshold`, `--margin`, and `--delay`. The scores are heuristics, **not calibrated probabilities**. The script does not commit IDs to the catalog.

### 4. Enrich candidates with metadata

```powershell
python -m cinefeedarr.research.iffr.iffr_tmdb_enrich `
    --input .\iffr_tmdb_review.json `
    --output .\iffr_tmdb_enriched.json
```

For each candidate, the enrichment script requests TMDB movie details and credits, comparing:

- Titles and original titles
- Director names (when supplied by IFFR)
- Runtime differences
- Production-country codes
- Release-year proximity

It produces `enriched_candidates`, `enrichment_status`, and `enriched_proposed_tmdb_id`, with per-candidate scores and conflict flags. `strong_candidate_review` means the heuristic found a strong leading candidate; it **does not mean human verification is complete**. The original `tmdb_id` remains unchanged.

Optional flags: `--delay` and `--max-candidates`.

### 5. Review before importing

Inspect `iffr_tmdb_enriched.json` and verify proposed IDs against the IFFR source and TMDB film details. Pay particular attention to generic titles, missing directors, runtime discrepancies, and absent production-country metadata. Record approved mappings in a future persistent override mechanism rather than editing generated files by hand.

No script in this folder imports records into CineFeedarr's database or generates a collection or Radarr feed.

## Baseline validation (2025 Tiger Competition)

The initial local-fixture proof of concept produced:

| Stage | Observed result |
| --- | --- |
| Saved pages parsed | 2 |
| Film cards | 14 |
| Extracted unique films | 14 |
| Unparseable cards after optional-director fix | 0 |
| Initial title-based strong candidates | 11 |
| Initially ambiguous titles | 3: Bad Girl, Blind Love, Perla |
| Strong candidates after TMDB enrichment | 14 |
| Automatically committed TMDB IDs | 0 |

One listing, *Wondrous Is the Silence of My Master*, omitted its director; the parser now preserves it. The enrichment script found strong candidate IDs for all 14, but they remain proposed mappings until reviewed.

These counts are a regression baseline for these saved pages, **not** a guarantee for other festival editions or future page revisions.

## Troubleshooting

- **`No module named 'http.client'; 'http' is not a package`**: use `python -m cinefeedarr.research.iffr.<module>` from the repository root instead of executing the `.py` file directly. The local `sources/http.py` can shadow the standard library when placed on `sys.path`.
- **`requests` or `dotenv` not found**: run `python -m pip show requests python-dotenv` and confirm the active virtual environment.
- **Missing `TMDB_API_KEY`**: verify the repository-root `.env` and the script's `.env` lookup path after moving files.
- **Zero films parsed**: check that saved HTML includes `data-component="teaser-film"` cards and that selectors still match the site.
- **Unparseable cards**: inspect card metadata. The parser tolerates missing director fields, but other formats may need additional handling.
- **Missing page(s)**: the parser reports pagination links but does not download them. Supply all saved pages using `--input` or `--input-dir`.
- **Unexpected TMDB match**: inspect the enriched director, runtime, country, and competing candidate records; do not automatically accept a title match.

## Production integration checklist

- [ ] Review the actual `cinefeedarr/sources/base.py` interface and existing TMDB client.
- [ ] Refactor parsing into `cinefeedarr/sources/iffr.py` rather than importing research scripts into production sync.
- [ ] Add deterministic parser regression tests using fixtures; mock TMDB HTTP responses for matching tests.
- [ ] Confirm authorized automated access before enabling live IFFR retrieval.
- [ ] Implement controlled pagination, timeouts, retries, and respectful request rates if authorized.
- [ ] Preserve source provenance (festival year, section, source URL) and approved TMDB mappings.
- [ ] Make synchronization idempotent; never delete existing membership solely because a source request fails.
- [ ] Add collection-specific eligibility rules: IFFR films have low TMDB vote counts and may not meet the global 500-vote threshold.
- [ ] Validate Big Screen Competition and historical editions separately.
- [ ] Integrate collection memberships, presets, feeds, and scheduled build only after tests pass.

## References

- [CineFeedarr issue #13](https://github.com/t3knoid/CineFeedarr/issues/13)
- [IFFR archive](https://iffr.com/en/archive)
- [2025 Tiger Competition](https://iffr.com/en/iffr/2025/tiger-competition)
- [2025 Tiger Competition page 2](https://iffr.com/en/iffr/2025/tiger-competition/page/2)
- [TMDB Search Movies API](https://developer.themoviedb.org/reference/search-movie)
- [TMDB Movie Details API](https://developer.themoviedb.org/reference/movie-details)
- [TMDB Movie Credits API](https://developer.themoviedb.org/reference/movie-credits)
