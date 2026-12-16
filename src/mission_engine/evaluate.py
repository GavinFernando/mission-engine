"""Reproducible evaluation: compare a run's records against a hand-made ground truth CSV.

Ground truth CSV: one row per real entity, columns = the mission's result_schema field names.
Leave a cell empty to skip that field. The name and website columns identify the entity and are not scored. List fields use ';' as separator.
Optional extra column 'source_url' (where YOU found the truth) is kept in the report.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

from .config import MissionConfig
from .match import domain_of, norm_name


def load_ground_truth(path: str | Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(f)]


def _to_num(s: Any) -> float | None:
    try:
        return float(str(s).replace(",", ".")) if str(s).count(",") == 1 and "." not in str(s) else float(str(s).replace(",", ""))
    except ValueError:
        return None


def values_match(truth: str, got: Any, ftype: str, tolerance: float) -> bool:
    if got is None:
        return False
    if ftype in ("number", "integer"):
        t, g = _to_num(truth), _to_num(got)
        if t is None or g is None:
            return False
        return abs(t - g) <= tolerance * abs(t) if t else g == 0
    if ftype == "list":
        want = {norm_name(x) for x in truth.split(";") if x.strip()}
        have = {norm_name(x) for x in (got if isinstance(got, list) else [got])}
        hit = sum(1 for w in want if any(fuzz.token_set_ratio(w, h) >= 85 for h in have))
        return bool(want) and hit / len(want) >= 0.5  # at least half of the true items found
    if ftype == "url":
        return domain_of(truth) == domain_of(str(got)) != ""
    return fuzz.token_set_ratio(norm_name(truth), norm_name(str(got))) >= 85


def _find_record(row: dict[str, str], records: list[dict], config: MissionConfig) -> dict | None:
    m = config.matching
    t_name = norm_name(row.get(m.name_field, ""))
    t_dom = domain_of(row[m.url_field]) if m.url_field and row.get(m.url_field) else ""
    for r in records:
        if t_dom and r["entity_key"] == t_dom:
            return r
    for r in records:
        if t_name and fuzz.token_sort_ratio(t_name, norm_name(r["display_name"])) >= m.fuzzy_threshold:
            return r
    return None


def evaluate(config: MissionConfig, truth: list[dict[str, str]], records: list[dict], tolerance: float = 0.05) -> dict:
    payloads = [r["payload"] if "payload" in r else r for r in records]
    per_field: dict[str, dict[str, int]] = {}
    entities, matched_keys = [], set()
    totals = dict(scored=0, returned=0, correct=0, wrong_verified=0, wrong_unverified=0)

    for row in truth:
        rec = _find_record(row, payloads, config)
        e = {"entity": row.get(config.matching.name_field, "?"), "found": rec is not None, "fields": {}}
        if rec:
            matched_keys.add(rec["entity_key"])
        for spec in config.result_schema:
            want = row.get(spec.name, "")
            if not want or spec.name in (config.matching.name_field, config.matching.url_field):
                continue  # identity fields only link truth to records; scoring them would inflate accuracy
            totals["scored"] += 1
            pf = per_field.setdefault(spec.name, dict(scored=0, returned=0, correct=0))
            pf["scored"] += 1
            cell = rec["fields"].get(spec.name) if rec else None
            got = cell["value"] if cell else None
            if got is None:
                e["fields"][spec.name] = {"truth": want, "got": None, "result": "missing"}
                continue
            totals["returned"] += 1
            pf["returned"] += 1
            ok = values_match(want, got, spec.type, tolerance)
            if ok:
                totals["correct"] += 1
                pf["correct"] += 1
            else:
                totals["wrong_verified" if cell["verified"] else "wrong_unverified"] += 1
            e["fields"][spec.name] = {"truth": want, "got": got, "verified": cell["verified"],
                                      "result": "correct" if ok else "wrong", "evidence": cell["evidence"],
                                      "source_url": cell["source_url"]}
        entities.append(e)

    found = sum(e["found"] for e in entities)
    r = lambda a, b: round(a / b, 3) if b else None  # noqa: E731
    filled = [c for p in payloads for c in p["fields"].values() if c["value"] is not None]
    return {
        "mission": config.name,
        "entities_expected": len(truth), "entities_found": found, "entity_recall": r(found, len(truth)),
        "entities_returned": len(payloads),
        "extra_entities_to_check_manually": sorted({p["display_name"] for p in payloads if p["entity_key"] not in matched_keys}),
        "fields_scored": totals["scored"],
        "field_coverage": r(totals["returned"], totals["scored"]),          # asked for AND returned
        "field_accuracy_of_returned": r(totals["correct"], totals["returned"]),
        "field_accuracy_overall": r(totals["correct"], totals["scored"]),   # missing counts as wrong
        "wrong_but_evidence_verified": totals["wrong_verified"],            # dangerous: quote exists, value wrong
        "wrong_and_flagged_unverified": totals["wrong_unverified"],         # caught by the evidence gate
        "evidence_verified_share_all_fields": r(sum(1 for c in filled if c["verified"]), len(filled)),
        "per_field": {k: {**v, "accuracy_of_returned": r(v["correct"], v["returned"])} for k, v in per_field.items()},
        "entities": entities,
    }


def format_report(rep: dict, stats: dict | None = None, duration_s: float | None = None, manual_minutes: float | None = None) -> str:
    pct = lambda x: "n/a" if x is None else f"{x:.0%}"  # noqa: E731
    L = [f"Evaluation: {rep['mission']}", "-" * 60,
         f"Entities found        {rep['entities_found']}/{rep['entities_expected']}  (recall {pct(rep['entity_recall'])})",
         f"Field coverage        {pct(rep['field_coverage'])}   (ground-truth fields the engine filled)",
         f"Field accuracy        {pct(rep['field_accuracy_of_returned'])}  of returned, {pct(rep['field_accuracy_overall'])} overall",
         f"Evidence verified     {pct(rep['evidence_verified_share_all_fields'])} of all filled fields",
         f"Wrong + verified      {rep['wrong_but_evidence_verified']}   <- quote exists but value is wrong (inspect these)",
         f"Wrong + flagged       {rep['wrong_and_flagged_unverified']}   <- caught by the evidence gate", "", "Per field:"]
    for k, v in rep["per_field"].items():
        L.append(f"  {k:<28} {v['correct']}/{v['returned']} correct, {v['returned']}/{v['scored']} returned")
    L += ["", "Per entity:"]
    for e in rep["entities"]:
        bad = [f"{k}: truth={d['truth']!r} got={d['got']!r}" for k, d in e["fields"].items() if d["result"] != "correct"]
        L.append(f"  {'FOUND  ' if e['found'] else 'MISSING'} {e['entity']}" + ("" if not bad else "\n      " + "\n      ".join(bad)))
    if rep["extra_entities_to_check_manually"]:
        L += ["", "Returned but not in ground truth (new competitors, or false positives?):",
              "  " + ", ".join(rep["extra_entities_to_check_manually"])]
    if stats:
        L += ["", f"Run cost: {stats.get('llm_calls', 0)} LLM calls, {stats.get('input_tokens', 0)} in / {stats.get('output_tokens', 0)} out tokens, "
              f"{stats.get('pages_fetched', 0)} pages fetched" + (f", {duration_s:.0f}s" if duration_s else "")]
    if manual_minutes is not None and duration_s:
        L.append(f"Manual baseline: {manual_minutes:.0f} min vs engine {duration_s / 60:.1f} min (+ review time)")
    return "\n".join(L)
