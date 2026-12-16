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
    ("view", {"type": "object", "properties": {}, "additionalProperties": False}),  # the real one takes nothing
    ("ask_person", {"type": "object", "properties": {"persona_id": {"type": "string"}, "question": {"type": "string"}},
                    "required": ["persona_id", "question"], "additionalProperties": False}),
    ("mark_build_complete", {"type": "object", "properties": {
        "order_id": {"type": "string"}, "release": {"type": "object", "properties": {
            "product_id": {"type": "string"}, "version": {"type": "string"}, "repo_url": {"type": "string"},
            "commit_sha": {"type": "string"}, "notes": {"type": "string"}},
            "required": ["product_id", "version", "commit_sha"]}}, "required": ["order_id", "release"]}),
    ("report_change_live", obj({"order_id": "string", "version": "string", "commit_sha": "string", "notes": "string"},
                               ["order_id", "version"])),
    ("practice_reset", obj({}, [])),
]
PEOPLE = [{"id": "rosa", "name": "Rosa Lind", "role": "Head of customer operations"},
          {"id": "tomas", "name": "Tomás Berg", "role": "Finance lead"},
          {"id": "ivy", "name": "Ivy Chen", "role": "Support team lead"},
          {"id": "sam", "name": "Sam Okafor", "role": "IT"},
          {"id": "lee", "name": "Lee Park", "role": "Warehouse",
           "suggested_questions": ["What happens when a replacement is out of stock?"]}]
# Scripted people, as in ranked runs: a question gets the first fact whose words it contains, one fact per
# answer; a question no fact answers gets the person's stock line (which is not a requirement).
FACTS: dict[str, tuple[str, list[tuple[tuple[str, ...], str]]]] = {
    "rosa": ("About 400 return and refund requests a week.", [
        (("go to a person", "always go"), "F01 R11: injury, legal threat, dispute or >3 returns in 90 days go to a person."),
        (("order number", "which item"), "F02 R9: ask the customer when the order or item is unclear.")]),
    "tomas": ("Finance keeps the refund books.", [
        (("approval limit",), "F03 R10: above $250 waits for approval; exactly $250 does not."),
        (("label fee",), "F04 R5: $8 label fee once per return unless it is our error."),
        (("incomplete", "parts missing"), "F05 R7: 15% off an incomplete item."),
        (("round",), "F06 Round to the cent, half up.")]),
    "ivy": ("Replies are plain and short.", [
        (("day 30", "start counting"), "F07 Day of delivery is day 0."),
        (("gift",), "F08 R8: gift recipients get store credit."),
        (("sign",), "F09 Sign replies 'Halden Trail Support'."),
        (("day 31",), "F10 R2: day 31-60 store credit or exchange.")]),
    "sam": ("Test mode only.", [
        (("channel",), "F11 The chat tools take the channel without the #."),
        (("503",), "F12 Retry 503s with backoff; never guess."),
        (("twice",), "F13 Events can arrive twice; use idempotency keys.")]),
    "lee": ("The warehouse ships from Denver.", [
        (("out of stock",), "F14 R3: no stock means a full refund with shipping.")]),
}
ALL_FACTS = {fact for _, facts in FACTS.values() for _, fact in facts}


def scripted_reply(pid: str, question: str) -> str:
    card, facts = FACTS.get(pid, ("I do not know about that.", []))
    q = question.lower()
    return next((fact for words, fact in facts if any(w in q for w in words)), card)


def make_app(world: FakeWorld | None = None) -> tuple[Starlette, FakeWorld, dict[str, Any]]:
    world = world or FakeWorld()
    log: dict[str, Any] = {"factory_calls": [], "asked": []}

    def tools_for(token: str) -> list[tuple[str, dict[str, Any]]]:
        return FACTORY_TOOLS if token == FACTORY_TOKEN else APP_TOOLS if token == APP_TOKEN else []

    async def factory_tool(name: str, args: dict[str, Any]) -> Any:
        log["factory_calls"].append({"tool": name, "args": args})
        schema = dict(FACTORY_TOOLS)[name]
        extra = set(args) - set(schema.get("properties") or {})
        if extra and schema.get("additionalProperties") is False:  # as the real world: unknown arguments refused
            return {"ok": False, "data": None, "error": {"code": "invalid_args", "message": f"{name}: check unexpected"},
                    "grade": None}
        if name == "view":
            return {"ok": True, "data": {"brief": "Halden Trail refund desk", "people": PEOPLE}, "error": None}
        if name == "ask_person":
            reply = scripted_reply(args["persona_id"], args["question"])
            log["asked"].append({**args, "reply": reply})
            return {"ok": True, "data": {"persona_id": args["persona_id"], "reply": reply}, "error": None}
        return {"ok": True, "data": {"accepted": True}, "error": None}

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
