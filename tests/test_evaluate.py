from pathlib import Path

from mission_engine.config import load_config
from mission_engine.evaluate import evaluate, format_report, load_ground_truth, values_match
from mission_engine.pipeline import run_mission
from mission_engine.store import Store
from test_engine import FakeLLM, fake_fetch, fake_search

ROOT = Path(__file__).parent.parent


def test_values_match_rules():
    assert values_match("1200", 1250, "integer", 0.05)          # within 5%
    assert not values_match("1200", 2000, "integer", 0.05)
    assert values_match("Köln", "Köln, Germany", "string", 0.05)
    assert values_match("ERP Beratung;Cloud Migration", ["ERP Beratung"], "list", 0.05)  # half found
    assert values_match("https://www.beispiel.de", "https://beispiel.de/x", "url", 0.05)
    assert not values_match("180", None, "number", 0.05)


def test_evaluation_on_dummy_run(tmp_path):
    cfg = load_config(ROOT / "missions" / "competitor_intelligence.json")
    store = Store(str(tmp_path / "e.db"))
    run_id, _ = run_mission(cfg, FakeLLM(), fake_search, fake_fetch, store, log=lambda *_: None)
    truth = load_ground_truth(ROOT / "eval" / "ground_truth_competitors_EXAMPLE.csv")
    rep = evaluate(cfg, truth, store.get_records(run_id))

    assert rep["entities_expected"] == 2 and rep["entities_found"] == 1 and rep["entity_recall"] == 0.5
    fields = rep["entities"][0]["fields"]
    assert fields["employee_count"]["result"] == "correct"          # 1200 vs engine's 1200
    assert fields["annual_revenue_eur_million"]["result"] == "correct"
    assert fields["headquarters"]["result"] == "missing"            # engine never found it
    assert rep["entities"][1]["found"] is False                     # Muster AG is not returned
    assert rep["field_accuracy_of_returned"] == 1.0 and rep["field_coverage"] < 1.0
    assert "Entities found" in format_report(rep)


def test_wrong_value_is_counted(tmp_path):
    cfg = load_config(ROOT / "missions" / "competitor_intelligence.json")
    store = Store(str(tmp_path / "e.db"))
    run_id, _ = run_mission(cfg, FakeLLM(), fake_search, fake_fetch, store, log=lambda *_: None)
    truth = [{"name": "Beispiel GmbH", "website": "beispiel.de", "employee_count": "5000"}]
    rep = evaluate(cfg, truth, store.get_records(run_id))
    assert rep["field_accuracy_of_returned"] == 0.0
    assert rep["wrong_but_evidence_verified"] == 1   # quote is real, value is wrong -> flagged for inspection
