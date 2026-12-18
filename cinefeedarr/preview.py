"""`preview`: serve dist/ locally the way Azure Static Web Apps would (LOC-1).

Static files come from dist/site/ with the routes, rewrites, headers, content types and 404 page in
staticwebapp.config.json. /api/* goes to the same handler the Function runs, reading dist/api/.
"""

from __future__ import annotations

import json
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, unquote, urlsplit

from .handler import Response, Runtime


class SwaRoutes:
    """The subset of staticwebapp.config.json the site uses: exact or trailing-* routes, first match wins."""

    def __init__(self, config: dict[str, Any]):
        self.routes = config.get("routes", [])
        self.mime = config.get("mimeTypes", {})
        self.global_headers = config.get("globalHeaders", {})
        self.not_found = (config.get("responseOverrides", {}).get("404") or {}).get("rewrite")

    def match(self, path: str) -> dict[str, Any]:
        for route in self.routes:
            pattern = route["route"]
            if (pattern.endswith("*") and path.startswith(pattern[:-1])) or path == pattern:
                return route
        return {}

    def content_type(self, path: Path) -> str:
        if path.suffix in self.mime:
            ctype = self.mime[path.suffix]
        else:
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in (
            "application/json",
            "application/rss+xml",
            "application/javascript",
        ):
            ctype += "; charset=utf-8"
        return ctype


def make_server(
    dist: str | Path, host: str = "127.0.0.1", port: int = 8000, *, build_token: str = ""
) -> ThreadingHTTPServer:
    dist = Path(dist).resolve()
    site, api = dist / "site", dist / "api"
    if not (site / "index.html").exists():
        raise FileNotFoundError(f"{site} has no index.html; run `python -m cinefeedarr build` first")
    routes = SwaRoutes(json.loads((site / "staticwebapp.config.json").read_text(encoding="utf-8")))
    runtime = Runtime.from_dir(api, build_token=build_token)

    class Handler(BaseHTTPRequestHandler):
        server_version = "CineFeedarrPreview"

        def log_message(self, fmt: str, *args: Any) -> None:  # quieter than the default
            print(f"{self.command} {self.path} -> {args[1] if len(args) > 1 else ''}")

        def do_HEAD(self) -> None:
            self.do_GET(head=True)

        def do_GET(self, head: bool = False) -> None:
            url = urlsplit(self.path)
            path = unquote(url.path)
            route = routes.match(path)
            path = route.get("rewrite", path)
            if path.startswith("/api/"):
                query = parse_qsl(url.query, keep_blank_values=True)
                resp = runtime.handle("GET", path, query, dict(self.headers.items()))
                self._send(resp, head)
                return
            self._static(path, url.query, route, head)

        def _static(self, path: str, query: str, route: dict[str, Any], head: bool) -> None:
            target = (site / path.lstrip("/")).resolve()
            if site not in target.parents and target != site:
                return self._not_found(head)
            if target.is_dir():
                if not path.endswith("/"):  # trailingSlash: auto
                    location = path + "/" + (f"?{query}" if query else "")
                    return self._send(Response(301, b"", {"Location": location}), head)
                target = target / "index.html"
            if not target.is_file():
                return self._not_found(head)
            headers = {"Content-Type": routes.content_type(target), **route.get("headers", {})}
            self._send(Response(200, target.read_bytes(), headers), head)

        def _not_found(self, head: bool) -> None:
            page = site / (routes.not_found or "/404.html").lstrip("/")
            body = page.read_bytes() if page.is_file() else b"Not found"
            self._send(Response(404, body, {"Content-Type": "text/html; charset=utf-8"}), head)

        def _send(self, resp: Response, head: bool) -> None:
            self.send_response(resp.status)
            for k, v in {**routes.global_headers, **resp.headers}.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(resp.body)))
            self.end_headers()
            if not head:
                self.wfile.write(resp.body)

    return ThreadingHTTPServer((host, port), Handler)
