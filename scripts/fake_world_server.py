"""A fake Sim Hours world as a real MCP server over HTTP (JSON-RPC), for local rehearsals.

Two tokens, as in a real order's world block:
- the factory token sees: view, ask_person, mark_build_complete, report_change_live, practice_reset
- the app token sees: helpdesk_*, payments_*, teamchat_request_approval (backed by FakeWorld)

    python scripts/fake_world_server.py --port 9300     (or import make_app for in-process use)

GET /state shows what happened (money, replies, statuses, approvals, factory calls).
"""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "product_template" / "tests"))
sys.path.insert(0, str(ROOT / "product_template"))
from fakeworld import FakeWorld  # noqa: E402
from refund_desk.chassis.world import WorldError  # noqa: E402

FACTORY_TOKEN, APP_TOKEN = "fake-factory-token", "fake-app-token"


def obj(props: dict[str, str], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": {k: {"type": v} for k, v in props.items()}, "required": required}


APP_TOOLS = [
    ("helpdesk_get_ticket", obj({"ticket_id": "string"}, ["ticket_id"])),
    ("helpdesk_customer_returns", obj({"email": "string", "days": "integer"}, ["email"])),
    ("helpdesk_reply", obj({"ticket_id": "string", "text": "string", "idempotency_key": "string"}, ["ticket_id", "text"])),
    ("helpdesk_note", obj({"ticket_id": "string", "note": "string", "idempotency_key": "string"}, ["ticket_id", "note"])),
    ("helpdesk_set_status", {"type": "object", "properties": {
        "ticket_id": {"type": "string"}, "idempotency_key": {"type": "string"},
        "status": {"type": "string", "enum": ["open", "pending", "solved", "escalated"]}}, "required": ["ticket_id", "status"]}),
    ("payments_get_order", obj({"order_id": "string"}, ["order_id"])),
    ("payments_find_orders", obj({"email": "string"}, ["email"])),
    ("payments_refund", obj({"order_id": "string", "line_id": "string", "amount": "number", "reason": "string",
                             "idempotency_key": "string"}, ["order_id", "amount", "idempotency_key"])),
    ("payments_credit", obj({"order_id": "string", "email": "string", "amount": "number", "reason": "string",
                             "idempotency_key": "string"}, ["amount", "idempotency_key"])),
    ("payments_replacement", obj({"order_id": "string", "line_id": "string", "idempotency_key": "string"},
                                 ["order_id", "line_id"])),
    ("payments_exchange", obj({"order_id": "string", "line_id": "string", "idempotency_key": "string"},
                              ["order_id", "line_id"])),
    ("payments_label", obj({"order_id": "string", "line_id": "string", "free": "boolean", "idempotency_key": "string"},
                           ["order_id"])),
    ("teamchat_request_approval", obj({"channel": "string", "summary": "string", "amount": "number",
                                       "ticket_id": "string", "idempotency_key": "string"}, ["channel", "summary"])),
]
FACTORY_TOOLS = [
    ("view", obj({"order_id": "string"}, [])),
    ("ask_person", obj({"person": "string", "question": "string", "order_id": "string"}, ["person", "question"])),
    ("mark_build_complete", {"type": "object", "properties": {
        "order_id": {"type": "string"}, "release": {"type": "object", "properties": {
            "product_id": {"type": "string"}, "version": {"type": "string"}, "repo_url": {"type": "string"},
            "commit_sha": {"type": "string"}, "notes": {"type": "string"}},
            "required": ["product_id", "version", "commit_sha"]}}, "required": ["order_id", "release"]}),
    ("report_change_live", obj({"order_id": "string", "version": "string", "commit_sha": "string", "notes": "string"},
                               ["order_id", "version"])),
    ("practice_reset", obj({}, [])),
]
PEOPLE = [{"id": "p-rosa", "name": "Rosa Lind", "role": "Head of support"},
          {"id": "p-tomas", "name": "Tomás Berg", "role": "Finance"},
          {"id": "p-ivy", "name": "Ivy Chen", "role": "Support lead"},
          {"id": "p-sam", "name": "Sam Okafor", "role": "Systems"}]


def make_app(world: FakeWorld | None = None) -> tuple[Starlette, FakeWorld, dict[str, Any]]:
    world = world or FakeWorld()
    log: dict[str, Any] = {"factory_calls": [], "asked": []}

    def tools_for(token: str) -> list[tuple[str, dict[str, Any]]]:
        return FACTORY_TOOLS if token == FACTORY_TOKEN else APP_TOOLS if token == APP_TOKEN else []

    async def factory_tool(name: str, args: dict[str, Any]) -> Any:
        log["factory_calls"].append({"tool": name, "args": args})
        if name == "view":
            return {"brief": "Halden Trail refund desk", "people": PEOPLE}
        if name == "ask_person":
            log["asked"].append(args)
            return {"answer": f"(fake {args['person']}) The brief is right; follow it exactly."}
        return {"ok": True}

    async def mcp(request: Request) -> Response:
        token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if token not in (FACTORY_TOKEN, APP_TOKEN):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        msg = await request.json()
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if mid is None:
            return Response(status_code=202)
        if method == "initialize":
            return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": params.get("protocolVersion"), "capabilities": {"tools": {}},
                "serverInfo": {"name": "fake-world", "version": "0"}}})
        if method == "tools/list":
            return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {"tools": [
                {"name": n, "description": n, "inputSchema": s} for n, s in tools_for(token)]}})
        if method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            if name not in {n for n, _ in tools_for(token)}:
                return JSONResponse({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
            try:
                out = await (factory_tool(name, args) if token == FACTORY_TOKEN else world.call(name, args))
                err = False
            except WorldError as exc:
                out, err = {"error": str(exc)}, True
            text = json.dumps(out, default=str)
            return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": text}], "isError": err,
                **({} if err else {"structuredContent": json.loads(text)})}})
        return JSONResponse({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no such method"}})

    async def state(_: Request) -> JSONResponse:
        return JSONResponse(json.loads(json.dumps({
            "money": world.money, "paid_total": str(world.paid_total()), "status": world.status,
            "replies": world.replies, "approvals": world.approvals, "factory_calls": log["factory_calls"]},
            default=str)))

    app = Starlette(routes=[Route("/mcp", mcp, methods=["POST"]), Route("/state", state)])
    return app, world, log


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=9300)
    a = ap.parse_args()
    app, _, _ = make_app()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
