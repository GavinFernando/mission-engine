"""Fetch a page politely (robots.txt, delay, size cap, disk cache) and extract readable text."""
from __future__ import annotations

import hashlib
import json
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urlparse

import httpx
import trafilatura 
"""Trafilatura strips menus, footers and ads, keeping the main text and tables. It also grabs the page title."""

from .models import Page

USER_AGENT = "MissionEngineBot/0.1 (university case-study prototype; public pages only)"
MAX_BYTES = 3_000_000


class Fetcher:
    def __init__(self, delay: float = 1.0, cache_dir: str | Path = ".cache/pages"):
        self.delay = delay
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._last = 0.0

    def _allowed(self, url: str) -> bool:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = httpx.get(base + "/robots.txt", headers={"User-Agent": USER_AGENT}, timeout=10)
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
                self._robots[base] = rp
            except Exception:  # noqa: BLE001 - robots unreachable: treat as allowed
                self._robots[base] = None
        rp = self._robots[base]
        return True if rp is None else rp.can_fetch(USER_AGENT, url)

    def __call__(self, url: str) -> Page | None:
        key = self.cache / (hashlib.sha1(url.encode()).hexdigest() + ".json")
        if key.exists():
            d = json.loads(key.read_text(encoding="utf-8"))
            return Page(**d)
        if not self._allowed(url):
            return None
        wait = self.delay - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        r = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=20, follow_redirects=True)
        if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
            return None
        html = r.text[:MAX_BYTES]
        text = trafilatura.extract(html, include_comments=False, include_tables=True) or ""
        meta = trafilatura.extract_metadata(html)
        page = Page(url=str(r.url), title=(meta.title if meta and meta.title else ""), text=text)
        if len(text) < 200:  # too thin to be useful
            return None
        key.write_text(json.dumps(page.__dict__), encoding="utf-8")
        return page
