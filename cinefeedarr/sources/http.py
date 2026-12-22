"""Polite HTTP fetching: fixed delay between requests, retries with backoff on 429/5xx."""

from __future__ import annotations

import logging
import time

import httpx

log = logging.getLogger(__name__)


class PoliteClient:
    def __init__(
        self,
        user_agent: str,
        delay: float,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
        sleep=time.sleep,
    ):
        self.delay = delay
        self._last = 0.0
        self.sleep = sleep
        self.client = client or httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Language": "en-US,en;q=0.8"},
            timeout=timeout,
            follow_redirects=True,
        )

    def get(self, url: str, *, retries: int = 3, **kwargs) -> httpx.Response:
        attempt = 0
        while True:
            wait = self.delay - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = time.monotonic()
            try:
                resp = self.client.get(url, **kwargs)
            except httpx.TransportError as exc:
                if attempt >= retries:
                    raise
                log.warning("GET %s failed (%s); retrying", url, exc)
            else:
                if resp.status_code not in (429, 500, 502, 503, 504) or attempt >= retries:
                    return resp
                log.warning("GET %s returned %s; retrying", url, resp.status_code)
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    self.sleep(min(int(retry_after), 60))
            attempt += 1
            self.sleep(min(2**attempt, 30))

    def close(self) -> None:
        self.client.close()
