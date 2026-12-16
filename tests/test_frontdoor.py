"""Phase 1: the front door answers the Factory contract, refuses unsigned calls, and is idempotent."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time

import httpx
import pytest
from starlette.testclient import TestClient

from factory.app import create_app
from factory.auth import sign_simhours, verify
from factory.config import Settings
from factory.simcaller import call_tool_sync, headers_for, rpc_body
from factory.store import Store

SECRET = "test-secret-123"


@pytest.fixture()
def env(tmp_path):
    settings = Settings(secret=SECRET, data_dir=tmp_path / "data", records_dir=tmp_path, repo_url="https://example.org/h")
    store = Store(":memory:")
    calls: list[str] = []

    async def slow_dispatch(product_id, version, req, budget):
        calls.append(req["request_id"])
        await asyncio.sleep(0.2)
        return "handled", f"served {req['request_id']} by {version}"

    app, factory = create_app(settings, store=store, dispatch=slow_dispatch)
    with TestClient(app) as client:
        yield client, factory, store, calls


def tool(client, name, args):
    return call_tool_sync(client, "/mcp", SECRET, name, args)


# -- auth -----------------------------------------------------------------------------------------

def test_verify_simhours_scheme():
    body = b'{"x":1}'
    h = {k.lower(): v for k, v in sign_simhours(SECRET, body).items()}
    assert verify(SECRET, h, body, time.time()).ok
    assert not verify(SECRET, h, body + b" ", time.time()).ok  # body changed
    assert not verify(SECRET, h, body, time.time() + 1000).ok  # stale
    assert verify("other", h, body, time.time()).reason == "bad_bearer"


def test_verify_standard_webhooks_scheme():
    key = b"0123456789abcdef0123456789abcdef"
    secret = "whsec_" + base64.b64encode(key).decode()
    body, ts, mid = b'{"y":2}', str(int(time.time())), "msg_1"
    sig = base64.b64encode(hmac.new(key, f"{mid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    h = {"webhook-id": mid, "webhook-timestamp": ts, "webhook-signature": f"v1,{sig}"}
    v = verify(secret, h, body, time.time())
    assert v.ok and v.scheme == "standard-webhooks"


def standard_headers(secret: str, body: bytes, msg_id: str, ts: int | None = None) -> dict[str, str]:
    key = base64.b64decode(secret[len("whsec_"):])
    ts_s = str(int(time.time()) if ts is None else ts)
    sig = base64.b64encode(hmac.new(key, f"{msg_id}.{ts_s}.".encode() + body, hashlib.sha256).digest()).decode()
    return {"webhook-id": msg_id, "webhook-timestamp": ts_s, "webhook-signature": f"v1,{sig}",
            "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def test_repeated_webhook_id_gets_first_reply_and_runs_once(tmp_path):
    secret = "whsec_" + base64.b64encode(b"k" * 32).decode()
    settings = Settings(secret=secret, data_dir=tmp_path / "data", records_dir=tmp_path)
    store = Store(":memory:")
    seen: list[str] = []

    async def pipeline(factory, order):
        seen.append(order["order_id"])

    app, _ = create_app(settings, store=store, pipeline=pipeline)
    with TestClient(app) as client:
        args = {"order_id": "o-w", "client_name": "Halden Trail", "world": {}}
        body = rpc_body("tools/call", {"name": "submit_order", "arguments": args})
        r1 = client.post("/mcp", content=body, headers=standard_headers(secret, body, "msg_A"))
        r2 = client.post("/mcp", content=body, headers=standard_headers(secret, body, "msg_A"))
        assert r1.status_code == r2.status_code == 200 and r1.content == r2.content
        # an hour-old timestamp and a wrong signature are refused
        old = standard_headers(secret, body, "msg_B", ts=int(time.time()) - 3600)
        assert client.post("/mcp", content=body, headers=old).status_code == 401
        wrong = standard_headers("whsec_" + base64.b64encode(b"z" * 32).decode(), body, "msg_C")
        assert client.post("/mcp", content=body, headers=wrong).status_code == 401
    assert seen == ["o-w"]


def test_unsigned_and_badly_signed_calls_are_refused(env):
    client, *_ = env
    body = rpc_body("tools/call", {"name": "describe", "arguments": {}})
    assert client.post("/mcp", content=body, headers={"Content-Type": "application/json"}).status_code == 401
    bad = headers_for("wrong-secret", body)
    assert client.post("/mcp", content=body, headers=bad).status_code == 401
    assert client.get("/health").status_code == 200  # health is public


# -- tools ----------------------------------------------------------------------------------------

def test_describe(env):
    client, *_ = env
    status, out = tool(client, "describe", {})
    assert status == 200
    assert out["contract_version"] == "1" and out["repo_url"] == "https://example.org/h"
    assert set(out) >= {"name", "version", "harnesses", "models"}


def test_submit_order_twice_is_one_order(env):
    client, factory, store, _ = env
    order = {"order_id": "o-1", "run_id": "r-1", "kind": "new_product", "client_name": "Halden Trail",
             "request_text": "refund desk", "world": {}, "virtual_now": "2026-12-13T18:00:00-05:00"}
    s1, a = tool(client, "submit_order", order)
    s2, b = tool(client, "submit_order", order)
    assert s1 == s2 == 200 and a["accepted"] and a == b  # the same order_id: the same answer, exactly
    assert a["product_id"] == b["product_id"] and a["product_id"].startswith("halden-trail-")
    assert len(store.orders()) == 1
    status, st = tool(client, "order_status", {"order_id": "o-1"})
    assert status == 200 and st["state"] == "queued" and st.get("release") is None


def test_order_id_reused_by_a_new_run_is_refused_loudly(env):
    # Ranked run 2 reused run 1's order id; replaying run 1's answer started no build.
    client, factory, store, _ = env
    order = {"order_id": "halden-order-1", "run_id": "run-1", "kind": "new_product",
             "client_name": "Halden Trail", "request_text": "refund desk", "world": {}}
    _, first = tool(client, "submit_order", order)
    _, again = tool(client, "submit_order", {**order, "run_id": "run-2"})
    assert first["accepted"] and not again["accepted"] and "earlier run" in again["message"]
    assert len(store.orders()) == 1 and store.orders()[0]["run_id"] == "run-1"
    errors = (factory.settings.data_dir / "raw" / "errors.jsonl").read_text(encoding="utf-8")
    assert "order id held by an earlier run" in errors and "run-2" in errors


def test_change_order_needs_product(env):
    client, *_ = env
    _, out = tool(client, "submit_order", {"order_id": "c-1", "kind": "change", "request_text": "x"})
    assert out["accepted"] is False


def test_order_status_unknown(env):
    client, *_ = env
    _, out = tool(client, "order_status", {"order_id": "nope"})
    assert out["state"] == "failed"


def test_deliver_without_live_version_is_rejected_and_repeatable(env):
    client, *_ = env
    args = {"product_id": "p-x", "request_id": "q-1", "kind": "ticket.created", "virtual_now": "t", "payload": {}}
    _, a = tool(client, "deliver", args)
    _, b = tool(client, "deliver", {**args, "payload": {"changed": True}})
    assert a == b and a["status"] == "rejected" and a["served_by_version"] == "none"


def test_deliver_same_request_twice_at_once_runs_once(env):
    client, factory, store, calls = env
    store.upsert_version("p-1", "1.0.0", state="healthy")
    store.set_live("p-1", "1.0.0")
    args = {"product_id": "p-1", "request_id": "q-9", "kind": "ticket.created", "virtual_now": "t", "payload": {}}

    async def both():
        transport = httpx.ASGITransport(app=client.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            async def one():
                body = rpc_body("tools/call", {"name": "deliver", "arguments": args})
                r = await ac.post("/mcp", content=body, headers=headers_for(SECRET, body))
                return r.json()["result"]["structuredContent"]
            return await asyncio.gather(one(), one())

    # Run on the TestClient's portal so both calls share the app's event loop and its in-flight map.
    a, b = client.portal.call(both)
    assert a == b and a["status"] == "handled" and a["served_by_version"] == "1.0.0"
    assert calls == ["q-9"]  # dispatched once
    # and a later repeat is answered from the store without dispatching again
    _, c = tool(client, "deliver", args)
    assert c == a and calls == ["q-9"]
