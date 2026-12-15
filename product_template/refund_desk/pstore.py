"""The product's own memory: one SQLite file shared by every running version (v1 and v2 during a switch).

- actions: each business action by its key (refund:<order>:<line>, ...). An action is CLAIMED with an
  INSERT before the world is called, so two versions (or a retry) can never do it twice.
- decisions: the decision for each ticket, and for each order+lines that moved money (re-sent
  requests get the same decision).
- approvals: approval id -> what to do once approved.
- events: approval/settlement event ids already handled.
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
    ticket_id TEXT PRIMARY KEY, business_key TEXT, decision_json TEXT NOT NULL, by_version TEXT, at REAL
);
CREATE TABLE IF NOT EXISTS business_decisions (
    business_key TEXT PRIMARY KEY, ticket_id TEXT, decision_json TEXT NOT NULL, at REAL
);
CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY, approval_key TEXT, ticket_id TEXT, decision_json TEXT NOT NULL,
    state TEXT NOT NULL, at REAL
);
CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY, kind TEXT, at REAL
);
"""


class ProductStore:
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

    # actions -------------------------------------------------------------------------------------
    def claim(self, key: str, kind: str, version: str) -> bool:
        """True if we may do this action now. False when it is done or another worker is doing it."""
        with self.lock:
            cur = self.db.execute("INSERT OR IGNORE INTO actions (key, kind, state, by_version, at) VALUES (?,?,?,?,?)",
                                  (key, kind, "doing", version, time.time()))
            if cur.rowcount == 1:
                return True
            row = self.db.execute("SELECT state, at FROM actions WHERE key = ?", (key,)).fetchone()
            # a claim left 'failed' (the world call errored) may be tried again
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
        with self.lock:
            row = self.db.execute("SELECT * FROM actions WHERE key = ?", (key,)).fetchone()
        return dict(row) if row else None

    # decisions -----------------------------------------------------------------------------------
    def decision_for_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT decision_json FROM decisions WHERE ticket_id = ?", (ticket_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_ticket_decision(self, ticket_id: str, business_key: str, decision: dict[str, Any], version: str) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO decisions (ticket_id, business_key, decision_json, by_version, at)"
                            " VALUES (?,?,?,?,?)", (ticket_id, business_key, json.dumps(decision, default=str),
                                                    version, time.time()))

    def business_decision(self, business_key: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT decision_json FROM business_decisions WHERE business_key = ?",
                                  (business_key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_business_decision(self, business_key: str, ticket_id: str, decision: dict[str, Any]) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO business_decisions (business_key, ticket_id, decision_json, at)"
                            " VALUES (?,?,?,?)", (business_key, ticket_id, json.dumps(decision, default=str), time.time()))

    # approvals -----------------------------------------------------------------------------------
    def save_approval(self, approval_id: str, approval_key: str, ticket_id: str, decision: dict[str, Any]) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO approvals (approval_id, approval_key, ticket_id, decision_json, state, at)"
                            " VALUES (?,?,?,?,?,?)", (approval_id, approval_key, ticket_id,
                                                      json.dumps(decision, default=str), "pending", time.time()))

    def approval(self, approval_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
        if not row:
            return None
        out = dict(row)
        out["decision"] = json.loads(out.pop("decision_json"))
        return out

    def approval_by_key(self, approval_key: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT approval_id FROM approvals WHERE approval_key = ?", (approval_key,)).fetchone()
        return self.approval(row[0]) if row else None

    def approval_by_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT approval_id FROM approvals WHERE ticket_id = ? ORDER BY at DESC",
                                  (ticket_id,)).fetchone()
        return self.approval(row[0]) if row else None

    def set_approval_state(self, approval_id: str, state: str) -> None:
        with self.lock:
            self.db.execute("UPDATE approvals SET state = ?, at = ? WHERE approval_id = ?", (state, time.time(), approval_id))

    # events --------------------------------------------------------------------------------------
    def first_event(self, event_id: str, kind: str) -> bool:
        with self.lock:
            cur = self.db.execute("INSERT OR IGNORE INTO events (event_id, kind, at) VALUES (?,?,?)",
                                  (event_id, kind, time.time()))
            return cur.rowcount == 1
