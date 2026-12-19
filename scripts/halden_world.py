"""A fake Sim Hours world in the REAL Halden shapes, for rehearsing the general path (Phase 8).

Not the old desk fake (scripts/fake_world_server.py, product_template's field names). Everything here is as the
real run 4 world served it:
- the tools: data/archive/run4-.../factory_tools.json (the factory token: 22 tools) and app_tools.json (the app
  token: 17 tools), schemas as they were;
- `view`: the real run 4 view (brief, personas, components); `ask_person`: the Halden people replayed from what
  they really said (scripts/fake_people.py), one fact per answer;
- the app tools: factory.fakeworld.CaseWorld fed with the holdout's records (checks/halden_holdout.py): tickets,
  orders in cents with lines keyed by id, returns counts. Answers come in the real envelope
  ({"status", "replayed", "response", "tool"}), refusals and in-band outages inside an ok answer, and `down`
  makes the next calls fail with HTTP 503, as the real world did.

    from scripts.halden_world import HaldenWorld
    hw = HaldenWorld(cases); app = hw.app()      # a Starlette app: POST /mcp, GET /state
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from factory.builder import tool_list, tool_roles  # noqa: E402
from factory.fakeworld import CaseWorld  # noqa: E402
from fake_people import HaldenPeople, halden_view  # noqa: E402

ARCHIVE = ROOT / "data" / "archive" / "run4-01a27f6f" / "product-halden-trail-00da3e7e"
FACTORY_TOKEN, APP_TOKEN = "fake-factory-token", "fake-app-token"
MONEY_TOOLS = {"payments_refund", "payments_credit"}
READS = {"helpdesk_get_ticket", "helpdesk_customer_returns", "payments_get_order", "payments_find_orders",
         "policy_list", "policy_read", "teamchat_get_approval"}


class Outage(Exception):
    """The world is down: the MCP endpoint answers HTTP 503."""

    def __init__(self, message: str, retryable: bool = True, data: Any = None) -> None:
        super().__init__(message)
        self.retryable, self.data = retryable, data


class RawWorld:
    """What CaseWorld needs from a world module, for a server: failures stay inside the answer (the app's own
    client reads them), and an outage is raised so the server can answer 503."""
    WorldError = Outage

    @staticmethod
    def inner_failure(out: Any) -> None:
        return None


def ids_of(case: dict[str, Any]) -> tuple[str, str]:
    """(ticket id, order id) of a holdout case: TK-<n>, HO-<n>."""
    tid = next(d["payload"]["ticket_id"] for d in case["deliveries"] if "ticket_id" in (d.get("payload") or {}))
    return tid, "HO-" + tid.split("-", 1)[1]


class HaldenWorld:
    def __init__(self, cases: list[dict[str, Any]]) -> None:
        self.factory_tools = json.loads((ARCHIVE / "factory_tools.json").read_text(encoding="utf-8"))
        self.app_tools = json.loads((ARCHIVE / "app_tools.json").read_text(encoding="utf-8"))
        tools = tool_list(self.app_tools)
        self.roles = tool_roles(tools)
        reads, refuse, left = [], [], []
        for c in cases:
            tid, oid = ids_of(c)
            reads += copy.deepcopy(c.get("add") or [])
            refuse += [{**r, "args": {**(r.get("args") or {}), "order_id": oid}} for r in c.get("refuse") or []]
            left += copy.deepcopy(c.get("money_left") or [])
        self.world = CaseWorld(tools, reads=reads, refuse=refuse, money_tools=MONEY_TOOLS, roles=self.roles,
                               money_left=left, envelope=True,
                               read_kinds={t["name"]: ("read" if t["name"] in READS else "write") for t in tools},
                               world_module=RawWorld)
        self.people = HaldenPeople()
        self.factory_calls: list[dict[str, Any]] = []
        self.asked: list[dict[str, str]] = []
        self.seq = 0

    # -- the factory's tools --------------------------------------------------------------------------------
    def factory_tool(self, name: str, args: dict[str, Any]) -> Any:
        self.factory_calls.append({"tool": name, "args": args})
        schema = next((t.get("inputSchema") or {} for t in self.factory_tools if t["name"] == name), {})
        extra = set(args) - set(schema.get("properties") or {})
        if extra and schema.get("additionalProperties") is False:  # as the real world: unknown arguments refused
            return {"ok": False, "data": None, "error": {"code": "invalid_args", "message": f"{name}: check unexpected"},
                    "grade": None}
        if name == "view":
            return {"ok": True, "data": halden_view(), "error": None, "grade": None}
        if name == "ask_person":
            reply = self.people.reply(str(args.get("persona_id")), str(args.get("question")))
            self.asked.append({**args, "reply": reply})
            return {"ok": True, "data": {"persona_id": args.get("persona_id"), "reply": reply}, "error": None,
                    "grade": None}
        if name in ("mark_build_complete", "report_change_live"):
            self.seq += 1
            rel = args.get("release") if isinstance(args.get("release"), dict) else args
            return {"ok": True, "data": {"order_id": args.get("order_id"), "product_id": rel.get("product_id"),
                                         "version": rel.get("version"), "seq": self.seq, "repeat": False},
                    "error": None, "grade": None}
        if name == "practice_reset":
            return {"ok": True, "data": {"reset": True}, "error": None, "grade": None}
        return None  # an app tool on the factory token: the practice copy (same records, read the same way)

    # -- what happened, per ticket ----------------------------------------------------------------------------
    def slice(self, case: dict[str, Any]) -> CaseWorld:
        """The shared shift world seen from one case: its calls, writes and deliveries only (by ticket and order id,
        and approvals asked for that ticket). The gate's judge reads it as if it were that case's own world."""
        tid, oid = ids_of(case)
        mine = re.compile(rf"(?<![\w-])({re.escape(tid)}|{re.escape(oid)})(?![\w-])")
        w = copy.copy(self.world)
        hit = lambda args: bool(mine.search(json.dumps(args, default=str)))  # noqa: E731
        w.calls = [c for c in self.world.calls if hit(c["args"])]
        w.writes = [x for x in self.world.writes if hit(x["args"])]
        approvals = {f"ap_{x['n']}" for x in w.writes if x["tool"] == self.roles.get("approval")}
        w.timeline = [e for e in self.world.timeline
                      if (e["type"] == "write" and hit(e["args"])) or
                      (e["type"] == "delivery" and (hit(e["payload"]) or e["payload"].get("approval_id") in approvals))]
        w.violations = [v for v in self.world.violations if tid in v or oid in v]
        return w

    def approval_for(self, tid: str) -> str | None:
        """The approval id the world gave for a ticket's request (the latest)."""
        tool = self.roles.get("approval")
        got = [x for x in self.world.writes if x["tool"] == tool and tid in json.dumps(x["args"], default=str)]
        return f"ap_{got[-1]['n']}" if got else None

    # -- the MCP server ----------------------------------------------------------------------------------------
    def app(self) -> Starlette:
        async def mcp(request: Request) -> Response:
            token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if token not in (FACTORY_TOKEN, APP_TOKEN):
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            msg = await request.json()
            method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
            if mid is None:
                return Response(status_code=202)
            tools = self.factory_tools if token == FACTORY_TOKEN else self.app_tools
            if method == "initialize":
                return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {
                    "protocolVersion": params.get("protocolVersion"), "capabilities": {"tools": {}},
                    "serverInfo": {"name": "halden-world (rehearsal)", "version": "0"}}})
            if method == "tools/list":
                return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}})
            if method == "tools/call":
                name, args = params.get("name"), params.get("arguments") or {}
                if name not in {t["name"] for t in tools}:
                    return JSONResponse({"jsonrpc": "2.0", "id": mid,
                                         "error": {"code": -32602, "message": f"unknown tool {name}"}})
                try:
                    out = self.factory_tool(name, args) if token == FACTORY_TOKEN else None
                    if out is None:
                        out = await self.world.call(name, args)
                except Outage:
                    return JSONResponse({"error": "service unavailable"}, status_code=503)
                text = json.dumps(out, default=str)
                return JSONResponse({"jsonrpc": "2.0", "id": mid, "result": {
                    "content": [{"type": "text", "text": text}], "isError": False,
                    "structuredContent": json.loads(text)}})
            return JSONResponse({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no such method"}})

        async def state(_: Request) -> JSONResponse:
            w = self.world
            return JSONResponse(json.loads(json.dumps({
                "money": w.money(), "paid_total": str(w.money_total()), "writes": len(w.writes),
                "approvals": w.approvals(), "violations": w.violations, "factory_calls": self.factory_calls},
                default=str)))

        return Starlette(routes=[Route("/mcp", mcp, methods=["POST"]), Route("/state", state)])
