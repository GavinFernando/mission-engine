"""Command line: mission configure | run | runs | review | trend"""
from __future__ import annotations

import json
from pathlib import Path

import typer
from dotenv import load_dotenv

load_dotenv()
app = typer.Typer(no_args_is_help=True, add_completion=False, help="Configurable research engine")


@app.command()
def configure(prose_file: Path, out: Path = typer.Option(None, "--out", "-o", help="Where to write the JSON config")):
    """Turn a prose mission (.md/.txt) into a validated JSON config using the LLM."""
    from .configure import configure_mission
    from .llm import LLM

    cfg = configure_mission(prose_file.read_text(encoding="utf-8"), LLM())
    out = out or prose_file.with_suffix(".json")
    out.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(f"Wrote {out}. Review and edit it before running.")


@app.command()
def run(config_file: Path, db: str = typer.Option(None, help="SQLite file (default: $MISSION_DB)")):
    """Run a mission end to end. Results are staged as 'pending' for human review."""
    from .config import load_config
    from .discover import default_searcher
    from .fetch import Fetcher
    from .llm import LLM
    from .pipeline import run_mission
    from .store import Store

    cfg = load_config(config_file)
    run_id, stats = run_mission(cfg, LLM(), default_searcher(), Fetcher(cfg.limits.request_delay_seconds), Store(db))
    typer.echo(json.dumps(stats, indent=2))
    typer.echo(f"Next: mission review {run_id}")


@app.command()
def runs(db: str = typer.Option(None)):
    """List runs with review status."""
    from .store import Store

    for r in Store(db).list_runs():
        typer.echo(f"#{r['id']:<3} {r['started_at']}  {r['mission']:<28} records={r['n_records']} "
                   f"accepted={r['n_accepted']} pending={r['n_pending']}")


def _show(rec: dict) -> None:
    p = rec["payload"]
    typer.echo("\n" + "=" * 70)
    typer.echo(f"{p['display_name']}   (verified {p['verified_ratio']:.0%}, complete {p['completeness']:.0%})")
    for name, c in p["fields"].items():
        if c["value"] is None:
            typer.echo(f"  {name:<24} -")
            continue
        mark = "OK " if c["verified"] else "?? "
        typer.echo(f"  {mark}{name:<21} {c['value']}")
        if c["evidence"]:
            typer.echo(f"        evidence: \"{c['evidence'][:110]}\"  <{c['source_url']}>")
        for a in c["alternatives"]:
            typer.echo(f"        conflict: {a['value']}  <{a['source_url']}>")
    if p["flags"]:
        typer.echo(f"  flags: {', '.join(p['flags'])}")


@app.command()
def review(run_id: int, db: str = typer.Option(None)):
    """Accept / reject pending records one by one (a = accept, r = reject, s = skip, q = quit)."""
    from .store import Store

    store = Store(db)
    for rec in store.get_records(run_id, "pending"):
        _show(rec)
        choice = typer.prompt("[a]ccept / [r]eject / [s]kip / [q]uit", default="s").lower()
        if choice == "q":
            break
        if choice in ("a", "r"):
            store.set_status(rec["id"], "accepted" if choice == "a" else "rejected")


@app.command("accept-all")
def accept_all(run_id: int, db: str = typer.Option(None)):
    """DEMO/TESTING ONLY: accept every pending record of a run (skips human review)."""
    from .store import Store

    typer.echo(f"Accepted {Store(db).accept_all(run_id)} records")


@app.command()
def trend(mission: str, field: str, entity: str = typer.Option(None), db: str = typer.Option(None)):
    """Show accepted values of a field across runs."""
    from .store import Store

    for p in Store(db).trend(mission, field, entity):
        typer.echo(f"{p['started_at']}  run#{p['run_id']:<3} {p['name']:<30} {field}={p['value']}")


@app.command("eval")
def eval_cmd(
    run_id: int, ground_truth: Path,
    status: str = typer.Option("all", help="all | accepted - which records to score"),
    tolerance: float = typer.Option(0.05, help="relative tolerance for numeric fields"),
    manual_minutes: float = typer.Option(None, help="your manual time for the same entities (minutes)"),
    out: Path = typer.Option(None, "--out", help="also write the full report as JSON"),
    db: str = typer.Option(None),
):
    """Score a run against a hand-made ground-truth CSV (accuracy, coverage, evidence, cost)."""
    from datetime import datetime

    from .config import MissionConfig
    from .evaluate import evaluate, format_report, load_ground_truth
    from .store import Store

    store = Store(db)
    run_row = store.get_run(run_id)
    cfg = MissionConfig.model_validate_json(run_row["config_json"])
    records = store.get_records(run_id, None if status == "all" else status)
    rep = evaluate(cfg, load_ground_truth(ground_truth), records, tolerance)
    stats = json.loads(run_row["stats_json"] or "{}")
    dur = None
    if run_row["finished_at"]:
        dur = (datetime.fromisoformat(run_row["finished_at"]) - datetime.fromisoformat(run_row["started_at"])).total_seconds()
    typer.echo(format_report(rep, stats, dur, manual_minutes))
    if out:
        out.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    app()
