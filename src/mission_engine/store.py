"""SQLite store. Records land as 'pending'; only human-accepted records count for trends."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any

from .config import MissionConfig

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, mission TEXT NOT NULL, started_at TEXT NOT NULL,
  finished_at TEXT, config_json TEXT NOT NULL, stats_json TEXT);
CREATE TABLE IF NOT EXISTS records(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER NOT NULL REFERENCES runs(id),
  entity_key TEXT NOT NULL, payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', decided_at TEXT);
CREATE INDEX IF NOT EXISTS idx_records_run ON records(run_id);
CREATE INDEX IF NOT EXISTS idx_records_entity ON records(entity_key);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: str | None = None):
        self.path = path or os.getenv("MISSION_DB", "mission_engine.db")
        self.db = sqlite3.connect(self.path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def start_run(self, config: MissionConfig, started_at: str | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO runs(mission, started_at, config_json) VALUES(?,?,?)",
            (config.name, started_at or now(), config.model_dump_json()),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def finish_run(self, run_id: int, stats: dict) -> None:
        self.db.execute("UPDATE runs SET finished_at=?, stats_json=? WHERE id=?", (now(), json.dumps(stats), run_id))
        self.db.commit()

    def save_records(self, run_id: int, records: list[dict[str, Any]]) -> None:
        self.db.executemany(
            "INSERT INTO records(run_id, entity_key, payload_json) VALUES(?,?,?)",
            [(run_id, r["entity_key"], json.dumps(r, ensure_ascii=False)) for r in records],
        )
        self.db.commit()

    def get_run(self, run_id: int) -> dict:
        row = self.db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(f"no run #{run_id}")
        return dict(row)

    def list_runs(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT r.*, (SELECT COUNT(*) FROM records x WHERE x.run_id=r.id) AS n_records,"
            " (SELECT COUNT(*) FROM records x WHERE x.run_id=r.id AND x.status='accepted') AS n_accepted,"
            " (SELECT COUNT(*) FROM records x WHERE x.run_id=r.id AND x.status='pending') AS n_pending"
            " FROM runs r ORDER BY r.id DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def get_records(self, run_id: int, status: str | None = None) -> list[dict]:
        q, args = "SELECT * FROM records WHERE run_id=?", [run_id]
        if status:
            q, args = q + " AND status=?", args + [status]
        out = []
        for r in self.db.execute(q + " ORDER BY id", args).fetchall():
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json"))
            out.append(d)
        return out

    def set_status(self, record_id: int, status: str) -> None:
        assert status in ("accepted", "rejected", "pending")
        self.db.execute("UPDATE records SET status=?, decided_at=? WHERE id=?", (status, now(), record_id))
        self.db.commit()

    def accept_all(self, run_id: int) -> int:
        cur = self.db.execute(
            "UPDATE records SET status='accepted', decided_at=? WHERE run_id=? AND status='pending'", (now(), run_id)
        )
        self.db.commit()
        return cur.rowcount

    def trend(self, mission: str, field: str, entity_key: str | None = None) -> list[dict]:
        """Accepted values of one field over runs (one point per run per entity)."""
        q = ("SELECT r.id AS run_id, r.started_at, x.entity_key, x.payload_json FROM records x "
             "JOIN runs r ON r.id=x.run_id WHERE r.mission=? AND x.status='accepted'")
        args: list[Any] = [mission]
        if entity_key:
            q, args = q + " AND x.entity_key=?", args + [entity_key]
        out = []
        for r in self.db.execute(q + " ORDER BY r.started_at, r.id", args).fetchall():
            p = json.loads(r["payload_json"])
            cell = p["fields"].get(field)
            if cell and cell["value"] is not None:
                out.append({"run_id": r["run_id"], "started_at": r["started_at"], "entity_key": r["entity_key"],
                            "name": p["display_name"], "value": cell["value"]})
        return out
