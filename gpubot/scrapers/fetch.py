"""Pobieranie stron: robots.txt, odstępy na host, uczciwy UA, backoff na 429. Bez omijania blokad."""
from __future__ import annotations

import re
import time
from urllib.parse import urlsplit

import requests

from ..robots import Robots

CHALLENGE = re.compile(r"just a moment|cf-chl|captcha|access denied|attention required|verify you are human", re.I)


class FetchError(Exception):
    pass


class Blocked(FetchError):
    """403/429 (po ponowieniu) lub strona z wyzwaniem: kończymy ten sklep, niczego nie obchodzimy."""


class RobotsDisallowed(FetchError):
    pass


class Fetcher:
    def __init__(self, user_agent: str, delays: dict[str, float] | None = None, default_delay: float = 4.0,
                 backoff_429: float = 60.0, session: requests.Session | None = None,
                 sleep=time.sleep, clock=time.monotonic):
        self.headers = {"User-Agent": user_agent, "Accept-Language": "pl-PL,pl;q=0.9", "Accept": "text/html,application/xhtml+xml"}
        self.delays = delays or {}
        self.default_delay = default_delay
        self.backoff_429 = backoff_429
        self.session = session or requests.Session()
        self._sleep, self._clock = sleep, clock
        self._robots: dict[str, Robots | None] = {}
        self._last: dict[str, float] = {}
        self.requests_made = 0

    @staticmethod
    def host(url: str) -> str:
        return urlsplit(url).netloc

    def _robots_for(self, url: str) -> Robots | None:
        u = urlsplit(url)
        key = f"{u.scheme}://{u.netloc}"
        if key not in self._robots:
            try:
                r = self.session.get(f"{key}/robots.txt", headers=self.headers, timeout=20)
                self._robots[key] = Robots(r.text) if r.status_code == 200 and "user-agent" in r.text.lower() else None
            except requests.RequestException:
                self._robots[key] = None
        return self._robots[key]

    def allowed(self, url: str) -> bool:
        rb = self._robots_for(url)
        return rb is None or rb.allowed(url)

    def _wait(self, host: str) -> None:
        delay = self.delays.get(host, self.default_delay)
        wait = delay - (self._clock() - self._last.get(host, -1e9))
        if wait > 0:
            self._sleep(wait)

    def get(self, url: str) -> str:
        if not self.allowed(url):
            raise RobotsDisallowed(url)
        host = self.host(url)
        for attempt in (1, 2):
            self._wait(host)
            try:
                r = self.session.get(url, headers=self.headers, timeout=30)
            except requests.RequestException as e:
                raise FetchError(f"{type(e).__name__}: {e}") from e
            finally:
                self._last[host] = self._clock()
                self.requests_made += 1
            html = r.content.decode("utf-8", errors="replace")
            if r.status_code in (429, 503) and attempt == 1:
                self._sleep(self.backoff_429)
                continue
            if r.status_code in (403, 429, 503) or (r.status_code == 200 and CHALLENGE.search(html[:6000])):
                raise Blocked(f"HTTP {r.status_code} {url}")
            if r.status_code != 200:
                raise FetchError(f"HTTP {r.status_code} {url}")
            return html
        raise Blocked(url)
