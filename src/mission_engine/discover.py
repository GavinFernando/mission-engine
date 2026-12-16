"""Step 2 - DISCOVER: find candidate URLs within the mission's scope."""
from __future__ import annotations

import os
from typing import Callable
from urllib.parse import urlparse

import httpx

from .config import MissionConfig
from .models import SearchHit

Searcher = Callable[[str, int, str | None], list[SearchHit]]


def tavily_search(query: str, n: int, region: str | None = None) -> list[SearchHit]:
    r = httpx.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {os.environ['TAVILY_API_KEY']}"},
        json={"query": query, "max_results": n},
        timeout=30,
    )
    r.raise_for_status()
    return [SearchHit(x["url"], x.get("title", ""), x.get("content", "")) for x in r.json().get("results", [])]


def ddg_search(query: str, n: int, region: str | None = None) -> list[SearchHit]:
    try:
        from ddgs import DDGS
    except ImportError:  # older package name
        from duckduckgo_search import DDGS  # type: ignore
    kwargs = {"region": region} if region else {}
    hits = DDGS().text(query, max_results=n, **kwargs)
    return [SearchHit(h.get("href", ""), h.get("title", ""), h.get("body", "")) for h in hits if h.get("href")]


def default_searcher() -> Searcher:
    return tavily_search if os.getenv("TAVILY_API_KEY") else ddg_search


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def in_scope(url: str, config: MissionConfig) -> bool:
    host = _host(url)
    if not host or urlparse(url).scheme not in ("http", "https"):
        return False
    if any(host == d or host.endswith("." + d) for d in config.scope.blocked_domains):
        return False
    allowed = config.scope.allowed_domains
    return not allowed or any(host == d or host.endswith("." + d) for d in allowed)


def discover_urls(config: MissionConfig, search: Searcher, log: Callable[[str], None] = print) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()

    def add(u: str):
        key = u.split("#")[0].rstrip("/")
        if key not in seen and in_scope(u, config):
            seen.add(key)
            urls.append(u)

    for u in config.discovery.seed_urls:
        add(u)
    for q in config.discovery.search_queries:
        try:
            for hit in search(q, config.discovery.results_per_query, config.scope.search_region):
                add(hit.url)
        except Exception as e:  # noqa: BLE001 - one failing query must not kill the run
            log(f"  search failed for '{q}': {e}")
    return urls
