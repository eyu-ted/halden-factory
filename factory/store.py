"""The factory's memory: one SQLite file under data/ (git-ignored, because orders carry tokens).

Tables
- orders: one row per order_id (the same order_id twice is one order)
- deliveries: one row per request_id, holding the first answer (the same request_id twice returns it)
- versions: each released version of each product (port, commit, state) and which one is live
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    run_id TEXT, kind TEXT, product_id TEXT, client_name TEXT, request_text TEXT,
    world_json TEXT, virtual_now TEXT, model_gateway_json TEXT,
    state TEXT NOT NULL, stage TEXT NOT NULL, note TEXT NOT NULL,
    release_json TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
    request_id TEXT PRIMARY KEY,
    product_id TEXT, kind TEXT, virtual_now TEXT, payload_json TEXT,
    status TEXT, served_by_version TEXT, summary TEXT,
    received_at REAL NOT NULL, completed_at REAL
);
CREATE TABLE IF NOT EXISTS versions (
    product_id TEXT NOT NULL, version TEXT NOT NULL,
    commit_sha TEXT, port INTEGER, pid INTEGER, state TEXT NOT NULL,
    created_at REAL NOT NULL, live_since REAL,
    PRIMARY KEY (product_id, version)
);
CREATE TABLE IF NOT EXISTS live (
    product_id TEXT PRIMARY KEY, version TEXT NOT NULL, switched_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS order_answers (
    order_id TEXT PRIMARY KEY, answer_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS world_webhooks (
    webhook_id TEXT PRIMARY KEY, run_id TEXT, type TEXT, body_json TEXT, received_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS webhook_replies (
    webhook_id TEXT PRIMARY KEY, status INTEGER NOT NULL, headers_json TEXT NOT NULL, body BLOB NOT NULL,
    created_at REAL NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("PRAGMA journal_mode=WAL;" + SCHEMA)

    # -- orders ---------------------------------------------------------------------------------
    def insert_order(self, order: dict[str, Any]) -> bool:
        """Insert a new order. False (and nothing written) when its order_id already exists."""
        now = time.time()
        with self.lock:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO orders (order_id, run_id, kind, product_id, client_name, request_text,"
                " world_json, virtual_now, model_gateway_json, state, stage, note, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (order["order_id"], order.get("run_id"), order.get("kind"), order.get("product_id"),
                 order.get("client_name"), order.get("request_text"), json.dumps(order.get("world") or {}),
                 order.get("virtual_now"), json.dumps(order.get("model_gateway")),
                 "queued", "queued", "accepted", now, now),
            )
            return cur.rowcount == 1

    def get_order(self, order_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["world"] = json.loads(out.pop("world_json") or "{}")
        out["model_gateway"] = json.loads(out.pop("model_gateway_json") or "null")
        out["release"] = json.loads(out.pop("release_json") or "null")
        return out

    def set_order(self, order_id: str, *, state: str | None = None, stage: str | None = None,
                  note: str | None = None, release: dict[str, Any] | None = None,
                  product_id: str | None = None) -> None:
        sets, args = ["updated_at = ?"], [time.time()]
        for col, val in (("state", state), ("stage", stage), ("note", note), ("product_id", product_id)):
            if val is not None:
                sets.append(f"{col} = ?")
                args.append(val)
        if release is not None:
            sets.append("release_json = ?")
            args.append(json.dumps(release))
        with self.lock:
            self.db.execute(f"UPDATE orders SET {', '.join(sets)} WHERE order_id = ?", (*args, order_id))

    def order_answer(self, order_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT answer_json FROM order_answers WHERE order_id = ?", (order_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_order_answer(self, order_id: str, answer: dict[str, Any]) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO order_answers (order_id, answer_json) VALUES (?,?)",
                            (order_id, json.dumps(answer)))

    def orders(self) -> list[dict[str, Any]]:
        with self.lock:
            ids = [r[0] for r in self.db.execute("SELECT order_id FROM orders ORDER BY created_at")]
        return [o for o in (self.get_order(i) for i in ids) if o]

    # -- deliveries -----------------------------------------------------------------------------
    def get_delivery(self, request_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM deliveries WHERE request_id = ?", (request_id,)).fetchone()
        return dict(row) if row else None

    def save_delivery(self, d: dict[str, Any]) -> None:
        """Store a delivery's first answer. A second save for the same request_id changes nothing."""
        with self.lock:
            self.db.execute(
                "INSERT OR IGNORE INTO deliveries (request_id, product_id, kind, virtual_now, payload_json,"
                " status, served_by_version, summary, received_at, completed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (d["request_id"], d.get("product_id"), d.get("kind"), d.get("virtual_now"),
                 json.dumps(d.get("payload")), d["status"], d.get("served_by_version"), d.get("summary"),
                 d["received_at"], d.get("completed_at")),
            )

    # -- versions and the live pointer ----------------------------------------------------------
    def upsert_version(self, product_id: str, version: str, **fields: Any) -> None:
        now = time.time()
        with self.lock:
            self.db.execute(
                "INSERT INTO versions (product_id, version, state, created_at) VALUES (?,?,?,?)"
                " ON CONFLICT(product_id, version) DO NOTHING",
                (product_id, version, fields.get("state", "starting"), now),
            )
            for col, val in fields.items():
                self.db.execute(f"UPDATE versions SET {col} = ? WHERE product_id = ? AND version = ?",
                                (val, product_id, version))

    def get_version(self, product_id: str, version: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute("SELECT * FROM versions WHERE product_id = ? AND version = ?",
                                  (product_id, version)).fetchone()
        return dict(row) if row else None

    def versions(self, product_id: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute("SELECT * FROM versions WHERE product_id = ? ORDER BY created_at",
                                   (product_id,)).fetchall()
        return [dict(r) for r in rows]

    def set_live(self, product_id: str, version: str) -> None:
        """Move the live pointer in one write: the switch in a blue-green release."""
        now = time.time()
        with self.lock:
            self.db.execute(
                "INSERT INTO live (product_id, version, switched_at) VALUES (?,?,?)"
                " ON CONFLICT(product_id) DO UPDATE SET version = excluded.version,"
                " switched_at = excluded.switched_at",
                (product_id, version, now),
            )
            self.db.execute("UPDATE versions SET state = 'live', live_since = ? WHERE product_id = ? AND version = ?",
                            (now, product_id, version))

    # -- world webhooks (approval.decided, refund.settled): recorded once per webhook_id ----------
    def record_world_webhook(self, webhook_id: str, run_id: str | None, type_: str, body: Any) -> bool:
        """True the first time this webhook_id is seen; False for a repeat (do nothing again)."""
        with self.lock:
            cur = self.db.execute(
                "INSERT OR IGNORE INTO world_webhooks (webhook_id, run_id, type, body_json, received_at)"
                " VALUES (?,?,?,?,?)", (webhook_id, run_id, type_, json.dumps(body), time.time()))
            return cur.rowcount == 1

    # -- replies by webhook-id (a repeated webhook-id gets the first reply, and nothing runs again) --
    def get_reply(self, webhook_id: str) -> tuple[int, list[tuple[str, str]], bytes] | None:
        with self.lock:
            row = self.db.execute("SELECT status, headers_json, body FROM webhook_replies WHERE webhook_id = ?",
                                  (webhook_id,)).fetchone()
        if row is None:
            return None
        return row[0], [tuple(h) for h in json.loads(row[1])], bytes(row[2])

    def put_reply(self, webhook_id: str, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO webhook_replies (webhook_id, status, headers_json, body, created_at)"
                            " VALUES (?,?,?,?,?)", (webhook_id, status, json.dumps(headers), body, time.time()))

    def live_version(self, product_id: str) -> str | None:
        with self.lock:
            row = self.db.execute("SELECT version FROM live WHERE product_id = ?", (product_id,)).fetchone()
        return row[0] if row else None
