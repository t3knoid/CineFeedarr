"""`fetch-db` and `deploy`: the two commands that talk to the live site."""

from __future__ import annotations

import gzip
import logging
import os
import shutil
import subprocess
import tempfile
import zlib
from pathlib import Path

import httpx

from .build import FUNCTION_PACKAGES_DIR, BuildError, check_sqlite, sqlite_path
from .config import Settings
from .handler import BUILD_TOKEN_HEADER

log = logging.getLogger(__name__)

SWA_CLI = "@azure/static-web-apps-cli@2"


class FetchError(RuntimeError):
    pass


def fetch_db(settings: Settings, *, client: httpx.Client | None = None) -> Path:
    """Download the live database (DB-5) and put it at DATABASE_URL, keeping the old file as .bak.

    Raises FetchError when the token is missing, the download is refused or the file is invalid; the
    local database is then left as it was.
    """
    if not settings.build_token:
        raise FetchError("BUILD_TOKEN is not set")
    target = sqlite_path(settings.database_url)
    url = settings.site_url.rstrip("/") + "/api/internal/catalog-db"
    own_client = client is None
    client = client or httpx.Client(timeout=300, headers={"User-Agent": settings.user_agent})
    try:
        resp = client.get(url, headers={BUILD_TOKEN_HEADER: settings.build_token})
    except httpx.HTTPError as exc:
        raise FetchError(f"download failed: {exc}") from exc
    finally:
        if own_client:
            client.close()
    if resp.status_code != 200:
        raise FetchError(f"download refused: HTTP {resp.status_code} from {url}")
    try:
        data = gzip.decompress(resp.content)
    except (OSError, EOFError, zlib.error) as exc:
        raise FetchError(f"download is not a gzipped database: {exc}") from exc

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="catalog-", suffix=".db", dir=target.parent)
    tmp = Path(tmp_name)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    try:
        check_sqlite(tmp)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise FetchError(f"downloaded database is invalid: {exc}") from exc

    for suffix in ("-wal", "-shm"):
        Path(f"{target}{suffix}").unlink(missing_ok=True)
    if target.exists():
        shutil.copy2(target, target.with_name(target.name + ".bak"))
    os.replace(tmp, target)
    return target


def deploy(settings: Settings, *, dry_run: bool = False) -> int:
    """Upload dist/site and dist/api to Azure Static Web Apps with the SWA CLI (HOST-3)."""
    dist = Path(settings.dist_dir)
    site, api = dist / "site", dist / "api"
    if not (site / "index.html").exists() or not (api / "catalog.db").exists():
        raise BuildError(f"{dist} is incomplete; run `python -m cinefeedarr build` first")
    if not (api / FUNCTION_PACKAGES_DIR).is_dir():
        raise BuildError(
            f"{api} has no {FUNCTION_PACKAGES_DIR}/; run `python -m cinefeedarr build` without --no-packages"
        )
    if not settings.swa_deployment_token and not dry_run:
        raise BuildError("SWA_DEPLOYMENT_TOKEN is not set")
    npx = shutil.which("npx")
    if npx is None and not dry_run:
        raise BuildError("npx not found: install Node.js 18 or newer")
    cmd = [
        npx or "npx",
        "--yes",
        SWA_CLI,
        "deploy",
        str(site),
        "--api-location",
        str(api),
        "--api-language",
        "python",
        "--api-version",
        "3.11",
        "--env",
        "production",
    ]
    if dry_run:
        print(" ".join(cmd))
        return 0
    # The CLI reads the token from the environment, which keeps it out of the process list.
    env = {**os.environ, "SWA_CLI_DEPLOYMENT_TOKEN": settings.swa_deployment_token}
    return subprocess.run(cmd, env=env, check=False).returncode
