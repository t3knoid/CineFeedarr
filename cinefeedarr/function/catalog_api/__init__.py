"""Azure Function entry point: every /api/* request goes to the shared handler.

`build` copies this folder, the cinefeedarr package, the read-only database and settings.json into
dist/api/, and installs the Function's packages into dist/api/python_packages/. `preview` runs the
same handler locally.
"""

from __future__ import annotations

import sys
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

API_DIR = Path(__file__).resolve().parent.parent
# Static Web Apps doesn't install requirements.txt for a prebuilt Function, so the packages ship in
# the bundle. Appended, so modules the Functions host already provides (azure.functions) win.
_PACKAGES = str(API_DIR / "python_packages")
if _PACKAGES not in sys.path:
    sys.path.append(_PACKAGES)

import azure.functions as func  # noqa: E402

from cinefeedarr.handler import Runtime  # noqa: E402

_runtime: Runtime | None = None


def main(req: func.HttpRequest) -> func.HttpResponse:
    global _runtime
    if _runtime is None:
        _runtime = Runtime.from_dir(API_DIR)
    path = "/api/" + (req.route_params.get("path") or "")
    query = parse_qsl(urlsplit(req.url).query, keep_blank_values=True)
    resp = _runtime.handle(req.method.upper(), path, query, dict(req.headers))
    body = b"" if req.method.upper() == "HEAD" else resp.body
    return func.HttpResponse(body=body, status_code=resp.status, headers=resp.headers)
