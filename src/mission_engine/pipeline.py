"""The whole engine in one function: Configure (done earlier) -> Discover -> Extract & match -> Assess -> stage for Decide."""
from __future__ import annotations

from typing import Callable

from .assess import assess_record
from .config import MissionConfig
from .discover import Searcher, discover_urls
from .extract import RawRecord, extract_records
from .match import merge_records
from .models import Page
from .store import Store

PageFetcher = Callable[[str], "Page | None"]


def run_mission(
    config: MissionConfig, llm, search: Searcher, fetch: PageFetcher, store: Store,
    log: Callable[[str], None] = print, started_at: str | None = None,
) -> tuple[int, dict]:
    run_id = store.start_run(config, started_at)
    stats = {"urls_found": 0, "pages_fetched": 0, "pages_failed": 0, "extract_errors": 0,
             "raw_records": 0, "merged_records": 0, "stopped_by_limit": False}

    urls = discover_urls(config, search, log)
    stats["urls_found"] = len(urls)
    log(f"[discover] {len(urls)} candidate URLs (limit {config.limits.max_pages} pages)")

    raw: list[RawRecord] = []
    for url in urls[: config.limits.max_pages]:
        if llm.calls >= config.limits.max_llm_calls:
            stats["stopped_by_limit"] = True
            log("[limit] max_llm_calls reached, stopping")
            break
        try:
            page = fetch(url)
        except Exception as e:  # noqa: BLE001
            log(f"  fetch failed {url}: {e}")
            page = None
        if page is None:
            stats["pages_failed"] += 1
            continue
        stats["pages_fetched"] += 1
        try:
            recs = extract_records(config, page, llm)
        except Exception as e:  # noqa: BLE001
            log(f"  extraction failed {url}: {e}")
            stats["extract_errors"] += 1
            continue
        raw.extend(assess_record(r) for r in recs)
        log(f"[extract] {url} -> {len(recs)} record(s)")

    merged = merge_records(raw, config)
    stats.update(raw_records=len(raw), merged_records=len(merged), **llm.stats())
    store.save_records(run_id, merged)
    store.finish_run(run_id, stats)
    log(f"[done] run {run_id}: {len(raw)} raw -> {len(merged)} entities, awaiting review")
    return run_id, stats
