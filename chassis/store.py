"""The product's memory: one SQLite file shared by every running version (v1 and v2 during a switch). Harness-owned.

- actions: each business action by its key. It is CLAIMED with an INSERT before the world is called, so two
  versions (or a retry) can never do it twice. A failed action may be claimed again (same key, so the world's
  idempotency makes that safe).
- decisions: the plan for each request subject, and for each business key that moved money (a second request
  about the same thing gets the same plan).
- approvals: approval id -> the plan to carry out once approved, and its state.
- events: event ids already handled (approval decisions and settlements can arrive twice).
- kv: small product state (for example when a scheduled job last ran).
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
    key TEXT PRIMARY KEY, kind TEXT, state TEXT NOT NULL, result_json TEXT, by_version TEXT, at REAL
);
CREATE TABLE IF NOT EXISTS decisions (
    subject TEXT PRIMARY KEY, business_key TEXT, decision_json TEXT NOT NULL, by_version TEXT, at REAL
);
CREATE TABLE IF NOT EXISTS business_decisions (
    business_key TEXT PRIMARY KEY, subject TEXT, decision_json TEXT NOT NULL, at REAL
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY, approval_key TEXT, subject TEXT, decision_json TEXT NOT NULL,
    state TEXT NOT NULL, at REAL
);
CREATE TABLE IF NOT EXISTS events (event_id TEXT PRIMARY KEY, kind TEXT, at REAL);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, at REAL);
"""


class Store:
    def __init__(self, path: str | Path) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None, timeout=30)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("PRAGMA journal_mode=WAL; PRAGMA busy_timeout=30000;" + SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.db.close()

    def _one(self, sql: str, args: tuple[Any, ...]) -> sqlite3.Row | None:
        with self.lock:
            return self.db.execute(sql, args).fetchone()

    # actions -------------------------------------------------------------------------------------
    def claim(self, key: str, kind: str, version: str) -> bool:
        """True if we may do this action now. False when it is done or another worker is doing it."""
        with self.lock:
            cur = self.db.execute("INSERT OR IGNORE INTO actions (key, kind, state, by_version, at) VALUES (?,?,?,?,?)",
                                  (key, kind, "doing", version, time.time()))
            if cur.rowcount == 1:
                return True
            row = self.db.execute("SELECT state FROM actions WHERE key = ?", (key,)).fetchone()
            if row and row["state"] == "failed":
                self.db.execute("UPDATE actions SET state = 'doing', by_version = ?, at = ? WHERE key = ?",
                                (version, time.time(), key))
                return True
            return False

    def finish(self, key: str, ok: bool, result: Any) -> None:
        with self.lock:
            self.db.execute("UPDATE actions SET state = ?, result_json = ?, at = ? WHERE key = ?",
                            ("done" if ok else "failed", json.dumps(result, default=str), time.time(), key))

    def action(self, key: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM actions WHERE key = ?", (key,))
        return dict(row) if row else None

    def actions(self) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self.db.execute("SELECT * FROM actions ORDER BY at").fetchall()]

    # decisions -----------------------------------------------------------------------------------
    def decision(self, subject: str) -> dict[str, Any] | None:
        row = self._one("SELECT decision_json FROM decisions WHERE subject = ?", (subject,))
        return json.loads(row[0]) if row else None

    def save_decision(self, subject: str, business_key: str, decision: dict[str, Any], version: str) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO decisions (subject, business_key, decision_json, by_version, at)"
                            " VALUES (?,?,?,?,?)", (subject, business_key, json.dumps(decision, default=str),
                                                    version, time.time()))

    def business_decision(self, business_key: str) -> dict[str, Any] | None:
        row = self._one("SELECT decision_json FROM business_decisions WHERE business_key = ?", (business_key,))
        return json.loads(row[0]) if row else None

    def save_business_decision(self, business_key: str, subject: str, decision: dict[str, Any]) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO business_decisions (business_key, subject, decision_json, at)"
                            " VALUES (?,?,?,?)", (business_key, subject, json.dumps(decision, default=str), time.time()))

    # approvals -----------------------------------------------------------------------------------
    def save_approval(self, approval_id: str, approval_key: str, subject: str, decision: dict[str, Any]) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO approvals (approval_id, approval_key, subject, decision_json, state, at)"
                            " VALUES (?,?,?,?,?,?)", (approval_id, approval_key, subject,
                                                      json.dumps(decision, default=str), "pending", time.time()))

    def approval(self, approval_id: str) -> dict[str, Any] | None:
        row = self._one("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,))
        if not row:
            return None
        out = dict(row)
        out["decision"] = json.loads(out.pop("decision_json"))
        return out

    def approval_by_key(self, approval_key: str) -> dict[str, Any] | None:
        row = self._one("SELECT approval_id FROM approvals WHERE approval_key = ?", (approval_key,))
        return self.approval(row[0]) if row else None

    def approval_by_subject(self, subject: str) -> dict[str, Any] | None:
        row = self._one("SELECT approval_id FROM approvals WHERE subject = ? ORDER BY at DESC", (subject,))
        return self.approval(row[0]) if row else None

    def set_approval_state(self, approval_id: str, state: str) -> None:
        with self.lock:
            self.db.execute("UPDATE approvals SET state = ?, at = ? WHERE approval_id = ?", (state, time.time(), approval_id))

    # events and small state ----------------------------------------------------------------------
    def first_event(self, event_id: str, kind: str) -> bool:
        """True the first time this event id is seen; False for a repeat."""
        with self.lock:
            cur = self.db.execute("INSERT OR IGNORE INTO events (event_id, kind, at) VALUES (?,?,?)",
                                  (event_id, kind, time.time()))
            return cur.rowcount == 1

    def get(self, k: str, default: Any = None) -> Any:
        row = self._one("SELECT v FROM kv WHERE k = ?", (k,))
        return json.loads(row[0]) if row else default

    def put(self, k: str, v: Any) -> None:
        with self.lock:
            self.db.execute("INSERT INTO kv (k, v, at) VALUES (?,?,?) ON CONFLICT(k) DO UPDATE SET v = excluded.v, "
                            "at = excluded.at", (k, json.dumps(v, default=str), time.time()))
