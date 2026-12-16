"""Offline tests: fake LLM / search / fetch, so no API keys or internet are needed."""
import json
from pathlib import Path

import pytest

from mission_engine.assess import evidence_in_text
from mission_engine.config import load_config
from mission_engine.extract import coerce
from mission_engine.config import FieldSpec
from mission_engine.llm import parse_json
from mission_engine.match import norm_name, domain_of
from mission_engine.models import Page, SearchHit
from mission_engine.pipeline import run_mission
from mission_engine.store import Store

MISSIONS = Path(__file__).parent.parent / "missions"


@pytest.mark.parametrize("f", ["competitor_intelligence.json", "product_intelligence.json"])
def test_both_missions_validate_against_same_schema(f):
    cfg = load_config(MISSIONS / f)
    assert cfg.result_schema and cfg.discovery.search_queries


def test_bad_config_is_rejected():
    from mission_engine.config import MissionConfig
    d = json.loads((MISSIONS / "competitor_intelligence.json").read_text())
    d["matching"]["name_field"] = "does_not_exist"
    with pytest.raises(ValueError):
        MissionConfig.model_validate(d)


def test_parse_json_handles_fences_and_prose():
    assert parse_json('Sure!\n```json\n{"a": 1}\n```') == {"a": 1}


def test_coerce_numbers_en_and_de():
    n = FieldSpec(name="x", type="number")
    assert coerce("1,234.5 million", n) == 1234.5
    assert coerce("1.234,5", n) == 1234.5
    assert coerce("45,2", n) == 45.2
    assert coerce("1,200", FieldSpec(name="x", type="integer")) == 1200
    assert coerce("1.200", FieldSpec(name="x", type="integer")) == 1200
    assert coerce("1.200.000", FieldSpec(name="x", type="integer")) == 1200000
    assert coerce("3.5", n) == 3.5
    assert coerce(None, n) is None


def test_evidence_check_catches_invented_quotes():
    text = "Die Beispiel GmbH beschäftigt rund 1.200 Mitarbeiter an 8 Standorten."
    assert evidence_in_text("beschäftigt rund 1.200 Mitarbeiter", text)
    assert not evidence_in_text("employs 5,000 people worldwide", text)
    assert not evidence_in_text("", text)


def test_name_and_domain_normalisation():
    assert norm_name("Beispiel GmbH") == norm_name("BEISPIEL")
    assert domain_of("https://www.beispiel.de/karriere") == "beispiel.de"


# ---- end-to-end with fakes --------------------------------------------------------
PAGES = {
    "https://a.example/ueber-uns": "Die Beispiel GmbH ist ein IT-Beratungshaus in Köln. Wir beschäftigen 1.200 Mitarbeiter. " * 5,
    "https://news.example/beispiel": "Beispiel AG (Webseite beispiel.de) meldete 2025 einen Umsatz von 180 Mio. EUR. Das Unternehmen hat 1.250 Mitarbeiter. " * 5,
    "https://blocked.example/x": "irrelevant " * 50,
}


class FakeLLM:
    calls = 0

    def stats(self):
        return {"llm_calls": self.calls, "input_tokens": 0, "output_tokens": 0}

    def complete_json(self, system, user, validate=None, retries=1):
        self.calls += 1
        if "Page URL: https://a.example" in user:
            rec = {"name": ("Beispiel GmbH", "Die Beispiel GmbH ist ein IT-Beratungshaus"),
                   "website": ("https://www.beispiel.de", "Webseite beispiel.de"),  # evidence NOT on this page -> unverified
                   "employee_count": ("1.200", "Wir beschäftigen 1.200 Mitarbeiter")}
        elif "Page URL: https://news.example" in user:
            rec = {"name": ("Beispiel AG", "Beispiel AG (Webseite beispiel.de)"),
                   "website": ("https://beispiel.de", "Webseite beispiel.de"),
                   "annual_revenue_eur_million": ("180", "Umsatz von 180 Mio. EUR"),
                   "employee_count": ("1.250", "Das Unternehmen hat 1.250 Mitarbeiter")}
        else:
            return {"records": []}
        return {"records": [{"fields": {k: {"value": v, "evidence": e} for k, (v, e) in rec.items()}}]}


def fake_search(q, n, region):
    return [SearchHit("https://a.example/ueber-uns"), SearchHit("https://news.example/beispiel"),
            SearchHit("https://www.linkedin.com/company/beispiel")]  # blocked by scope


def fake_fetch(url):
    return Page(url, "t", PAGES[url]) if url in PAGES else None


def test_end_to_end_two_runs_and_trend(tmp_path):
    cfg = load_config(MISSIONS / "competitor_intelligence.json")
    store = Store(str(tmp_path / "t.db"))
    run1, stats = run_mission(cfg, FakeLLM(), fake_search, fake_fetch, store, log=lambda *_: None,
                              started_at="2026-12-01T00:00:00+00:00")
    assert stats["pages_fetched"] == 2 and stats["merged_records"] == 1  # GmbH + AG merged into one entity
    rec = store.get_records(run1)[0]
    p = rec["payload"]
    assert p["entity_key"] == "beispiel.de"
    assert p["fields"]["annual_revenue_eur_million"]["verified"] is True
    assert p["fields"]["employee_count"]["alternatives"], "1200 vs 1250 must be visible as a conflict"
    assert "conflict:employee_count" in p["flags"]
    assert rec["status"] == "pending"                      # nothing counts until a human decides
    assert store.trend("competitor_intelligence", "employee_count") == []

    store.accept_all(run1)
    run_mission(cfg, FakeLLM(), fake_search, fake_fetch, store, log=lambda *_: None,
                started_at="2026-12-08T00:00:00+00:00")
    store.accept_all(store.list_runs()[0]["id"])
    t = store.trend("competitor_intelligence", "annual_revenue_eur_million")
    assert [x["run_id"] for x in t] == [run1, run1 + 1] and t[0]["value"] == 180.0


def test_llm_call_limit_stops_run(tmp_path):
    cfg = load_config(MISSIONS / "competitor_intelligence.json")
    cfg.limits.max_llm_calls = 1
    _, stats = run_mission(cfg, FakeLLM(), fake_search, fake_fetch, Store(str(tmp_path / "t.db")), log=lambda *_: None)
    assert stats["stopped_by_limit"] is True and stats["pages_fetched"] == 1
