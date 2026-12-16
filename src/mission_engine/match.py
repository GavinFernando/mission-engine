"""Step 3b - MATCH: decide which records describe the same entity, then merge them.

Identity key: website domain if available, else normalised name; names are fuzzy-matched so
"ORBIS SE" and "Orbis" end up in one cluster. Conflicting verified values are kept visible.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

import tldextract
from rapidfuzz import fuzz

from .config import MissionConfig
from .extract import RawRecord

_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)  # offline: bundled suffix list
_LEGAL = re.compile(r"\b(gmbh|ag|se|kg|kgaa|ug|mbh|inc|ltd|llc|plc|corp|co|sa|bv|nv|oy|ab|group|holding)\b\.?", re.I)


def norm_name(name: str) -> str:
    n = _LEGAL.sub(" ", str(name).lower())
    return " ".join(re.sub(r"[^a-z0-9äöüß ]+", " ", n).split())


def domain_of(url: str) -> str:
    ext = _extract(str(url))
    return ext.top_domain_under_public_suffix or ""


def _identity(rec: RawRecord, config: MissionConfig) -> tuple[str, str]:
    m = config.matching
    name = rec.fields.get(m.name_field, {}).get("value")
    url = rec.fields.get(m.url_field, {}).get("value") if m.url_field else None
    return (norm_name(name) if name else ""), (domain_of(url) if url else "")


def cluster(records: list[RawRecord], config: MissionConfig) -> list[list[RawRecord]]:
    clusters: list[dict[str, Any]] = []
    for rec in records:
        name, dom = _identity(rec, config)
        if not name and not dom:
            continue  # cannot identify the entity -> drop (counted by the caller)
        target = None
        for c in clusters:
            if dom and dom == c["domain"]:
                target = c
            elif name and c["name"] and fuzz.token_sort_ratio(name, c["name"]) >= config.matching.fuzzy_threshold:
                target = c
            if target:
                break
        if target is None:
            clusters.append({"name": name, "domain": dom, "recs": [rec]})
        else:
            target["recs"].append(rec)
            target["name"] = target["name"] or name
            target["domain"] = target["domain"] or dom
    return [c["recs"] for c in clusters]


def _vkey(v: Any) -> str:
    return str(sorted(v) if isinstance(v, list) else v).strip().lower()


def merge_cluster(recs: list[RawRecord], config: MissionConfig) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    flags: list[str] = []
    for spec in config.result_schema:
        cands = [
            {"value": r.fields[spec.name]["value"], "evidence": r.fields[spec.name]["evidence"],
             "source_url": r.source_url, "verified": r.fields[spec.name]["verified"]}
            for r in recs if r.fields[spec.name]["value"] is not None
        ]
        verified = [c for c in cands if c["verified"]]
        pool = verified or cands
        if not pool:
            fields[spec.name] = {"value": None, "evidence": "", "source_url": "", "verified": False, "alternatives": []}
            if spec.required:
                flags.append(f"missing_required:{spec.name}")
            continue
        votes = Counter(_vkey(c["value"]) for c in pool)
        best_key = votes.most_common(1)[0][0]
        best = next(c for c in pool if _vkey(c["value"]) == best_key)
        alts = [c for c in pool if _vkey(c["value"]) != best_key]
        fields[spec.name] = {**best, "alternatives": alts}
        if alts:
            flags.append(f"conflict:{spec.name}")
        if not best["verified"]:
            flags.append(f"unverified:{spec.name}")
    filled = [f for f in config.result_schema if fields[f.name]["value"] is not None]
    verified_n = sum(1 for f in filled if fields[f.name]["verified"])
    name_val = fields[config.matching.name_field]["value"] or "?"
    url_field = config.matching.url_field
    dom = domain_of(fields[url_field]["value"]) if url_field and fields[url_field]["value"] else ""
    return {
        "entity_key": dom or norm_name(name_val),
        "display_name": name_val,
        "fields": fields,
        "sources": sorted({r.source_url for r in recs}),
        "completeness": round(len(filled) / len(config.result_schema), 2),
        "verified_ratio": round(verified_n / len(filled), 2) if filled else 0.0,
        "flags": flags,
    }


def merge_records(records: list[RawRecord], config: MissionConfig) -> list[dict[str, Any]]:
    return [merge_cluster(c, config) for c in cluster(records, config)]
