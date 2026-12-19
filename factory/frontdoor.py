"""The front door: Factory contract v1 as an MCP server (describe, submit_order, order_status, deliver).

Each tool answers fast. Real work (discovery, build, deploy) runs in the background order worker,
and deliveries are passed to the product's live version by the Router.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

from factory import logs
from factory.config import HARNESS_NAME, HARNESS_VERSION, Settings
from factory.models import ModelHub
from factory.store import Store

# What the stage loop can route to. Wednesday: a template build (no coding agent) and Gemini for
# discovery and for reading tickets. Friday adds Pi + pi-route (Week 1).
def harnesses() -> list[str]:
    """What builds the apps, as describe reports it: our own coding-agent loop (factory/builder.py) on the general
    path; a copy of the proven Halden desk with FACTORY_PATH=template."""
    if os.environ.get("FACTORY_PATH", "general").strip().lower() == "template":
        return ["template-build"]
    return ["factory-builder (own agent loop, factory/builder.py)"]


class DescribeOut(BaseModel):
    contract_version: str
    name: str
    version: str
    repo_url: str
    harnesses: list[str]
    models: list[str]


class SubmitOrderOut(BaseModel):
    accepted: bool
    product_id: str
    message: str


class OrderStatusOut(BaseModel):
    state: str  # queued | discovering | building | testing | deploying | live | failed
    stage: str
    note: str
    release: dict[str, Any] | None = None  # left out of the answer until there is a release

    def answer(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=True)


NO_VERSION = "none"  # served_by_version when no version served the request


class DeliverOut(BaseModel):
    request_id: str
    status: str  # handled | deferred | rejected
    served_by_version: str
    summary: str


# A dispatcher sends one delivery to one app version and returns (status, summary).
Dispatch = Callable[[str, str, dict[str, Any], float], Awaitable[tuple[str, str]]]
# A pipeline runs one order in the background (discovery → build → gate → deploy → release).
Pipeline = Callable[["Factory", dict[str, Any]], Awaitable[None]]


def product_id_for(order: dict[str, Any]) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (order.get("client_name") or "product").lower()).strip("-") or "product"
    return f"{slug[:40]}-{hashlib.sha256(order['order_id'].encode()).hexdigest()[:8]}"


class Factory:
    """Everything the front door's tools need, in one place."""

    def __init__(self, settings: Settings, store: Store, pipeline: Pipeline | None = None,
                 dispatch: Dispatch | None = None, models: list[str] | None = None, hub: ModelHub | None = None) -> None:
        self.settings, self.store = settings, store
        self.pipeline, self.dispatch = pipeline, dispatch
        self.hub = hub  # every model call goes through it (factory/models.py)
        self.models = models or [settings.gemini_model]
        self.tasks: set[asyncio.Task[Any]] = set()
        self.inflight: dict[str, asyncio.Future[DeliverOut]] = {}
        self.on_webhook: Callable[[str | None, str, str, dict[str, Any]], Awaitable[None]] | None = None
        self.relay: Any = None  # the RelayWorker, when the harness plays through the relay
        # product_id -> {"next_version", "queue": [req...], "since": ts}: while a change order is being
        # built, new tickets wait (answered "deferred") so none is decided under the old rules.
        self.holds: dict[str, dict[str, Any]] = {}
        self.procs: dict[tuple[str, str], Any] = {}  # (product_id, version) -> the app's process

    # -- background work ------------------------------------------------------------------------
    def spawn(self, coro: Awaitable[Any], label: str) -> None:
        async def guarded() -> None:
            try:
                await coro
            except Exception as exc:  # a background failure must never take the server down
                logs.append(self.settings.data_dir / "raw" / "errors.jsonl",
                            {"where": label, "error": repr(exc), "trace": traceback.format_exc()})

        task = asyncio.get_running_loop().create_task(guarded())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    # -- tools ----------------------------------------------------------------------------------
    def describe(self) -> DescribeOut:
        models = self.hub.describe_models() if self.hub is not None else self.models
        return DescribeOut(contract_version="1", name=HARNESS_NAME, version=HARNESS_VERSION,
                           repo_url=self.settings.repo_url, harnesses=harnesses(), models=models)

    def submit_order(self, order: dict[str, Any]) -> SubmitOrderOut:
        first = self.store.order_answer(order["order_id"])
        if first is not None:  # the same order_id twice is one order, with the same answer
            earlier = (self.store.get_order(order["order_id"]) or {}).get("run_id")
            if order.get("run_id") and earlier and earlier != order["run_id"]:
                # A new run reusing an earlier run's order id: replaying the old answer would start no
                # build, and its tickets would get the old run's answers. Say so loudly instead.
                logs.append(self.settings.data_dir / "raw" / "errors.jsonl",
                            {"where": "submit_order", "error": "order id held by an earlier run",
                             "order_id": order["order_id"], "run_id": order["run_id"], "earlier_run": earlier})
                print(f"REFUSED order {order['order_id']} of run {order['run_id']}: this data folder holds run "
                      f"{earlier}; archive data/ and workspace/products/ before a new run", flush=True)
                return SubmitOrderOut(accepted=False, product_id="",
                                      message=f"order {order['order_id']} is held by an earlier run; "
                                              "this harness needs a fresh data folder for a new run")
            return SubmitOrderOut(**first)
        kind = order.get("kind") or "new_product"
        if kind == "change":
            if not order.get("product_id"):
                return SubmitOrderOut(accepted=False, product_id="", message="a change order needs product_id")
        else:
            order["product_id"] = order.get("product_id") or product_id_for(order)
        order["kind"] = kind
        answer = SubmitOrderOut(accepted=True, product_id=order["product_id"],
                                message=f"accepted {kind} order {order['order_id']}; work runs in the background")
        if not self.store.insert_order(order):  # lost a race with the same order_id: answer as it did
            return SubmitOrderOut(**(self.store.order_answer(order["order_id"]) or answer.model_dump()))
        self.store.save_order_answer(order["order_id"], answer.model_dump())
        logs.append(self.settings.data_dir / "raw" / "orders.jsonl", {"event": "accepted", "order": logs.redact(order)})
        if self.hub is not None:  # an order's model_gateway (metered by Sim Hours) wins over our own keys
            self.hub.configure(gateway=order.get("model_gateway"), run_id=order.get("run_id"))
            logs.append(self.settings.data_dir / "raw" / "orders.jsonl",
                        {"event": "model_source", "order_id": order["order_id"], "source": self.hub.source,
                         "endpoints": [e.name for e in self.hub.endpoints], "budget": self.hub.budget,
                         "gateway_fields": sorted(logs.redact(order.get("model_gateway") or {}))})
        if self.pipeline is not None:
            self.spawn(self.pipeline(self, order), f"pipeline:{order['order_id']}")
        return answer

    def order_status(self, order_id: str) -> OrderStatusOut:
        order = self.store.get_order(order_id)
        if order is None:
            return OrderStatusOut(state="failed", stage="unknown", note="no such order", release=None)
        return OrderStatusOut(state=order["state"], stage=order["stage"], note=order["note"],
                              release=order["release"])

    async def deliver(self, req: dict[str, Any]) -> DeliverOut:
        rid = req["request_id"]
        done = self.store.get_delivery(rid)
        if done is not None:  # the same request_id twice returns the first result and changes nothing
            return DeliverOut(request_id=rid, status=done["status"],
                              served_by_version=done["served_by_version"] or NO_VERSION, summary=done["summary"] or "")
        running = self.inflight.get(rid)
        if running is not None:  # still being served: wait for that one run, never start a second
            return await asyncio.shield(running)
        fut: asyncio.Future[DeliverOut] = asyncio.get_running_loop().create_future()
        self.inflight[rid] = fut
        try:
            out = await self._serve(req)
            fut.set_result(out)
            return out
        except BaseException as exc:
            fut.set_exception(exc)
            fut.exception()  # mark retrieved
            raise
        finally:
            self.inflight.pop(rid, None)

    async def _serve(self, req: dict[str, Any]) -> DeliverOut:
        rid, product_id = req["request_id"], req.get("product_id") or ""
        received = time.time()
        version = self.store.live_version(product_id)
        hold = self.holds.get(product_id)
        if version is None or self.dispatch is None:
            status, summary = "rejected", f"no live version for product {product_id!r}"
        elif hold is not None and req.get("kind") == "ticket.created":
            hold["queue"].append(req)
            version = hold["next_version"]
            status, summary = "deferred", (f"held for the change order: version {version} will handle it "
                                           "as soon as it passes its checks")
        else:
            budget = max(5.0, self.settings.deliver_deadline_s - 15.0)
            try:
                status, summary = await self.dispatch(product_id, version, req, budget)
            except Exception as exc:
                status, summary = "deferred", f"accepted; the app will finish it later ({type(exc).__name__})"
        out = DeliverOut(request_id=rid, status=status, served_by_version=version or NO_VERSION, summary=summary)
        completed = time.time()
        self.store.save_delivery({**req, "status": status, "served_by_version": version, "summary": summary,
                                  "received_at": received, "completed_at": completed})
        run_id = self._run_of(product_id)
        logs.append(self.settings.records_dir / "deliveries" / f"{run_id or 'no-run'}.jsonl", {
            "request_id": rid, "product_id": product_id, "kind": req.get("kind"),
            "virtual_now": req.get("virtual_now"), "served_by_version": version, "status": status,
            "latency_ms": round((completed - received) * 1000), "summary": summary,
        })
        return out

    async def webhook(self, run_id: str | None, type_: str, webhook_id: str, body: dict[str, Any]) -> None:
        """A world webhook (approval.decided, refund.settled). Recorded once per webhook_id; a repeat
        changes nothing. The live app acts on it (Phase 5 wires on_webhook)."""
        first = self.store.record_world_webhook(webhook_id, run_id, type_, body)
        logs.append(self.settings.data_dir / "raw" / "webhooks.jsonl",
                    {"webhook_id": webhook_id, "run_id": run_id, "type": type_, "first": first,
                     "body": logs.redact(body)})
        if first and self.on_webhook is not None:
            await self.on_webhook(run_id, type_, webhook_id, body)

    def _run_of(self, product_id: str) -> str | None:
        for order in self.store.orders():
            if order.get("product_id") == product_id and order.get("run_id"):
                return order["run_id"]
        return None


def build_mcp(factory: Factory):
    from mcp.server.mcpserver import MCPServer

    mcp = MCPServer(HARNESS_NAME, version=HARNESS_VERSION,
                    instructions="Factory contract v1 front door: describe, submit_order, order_status, deliver.")

    @mcp.tool(name="describe", description="Who this harness is: contract version, name, version, repo, harnesses, models.")
    async def describe() -> DescribeOut:
        return factory.describe()

    @mcp.tool(name="submit_order", description="Place a new_product or change order. Answers at once; work runs in the background.")
    async def submit_order(order_id: str, kind: str = "new_product", run_id: str | None = None,
                           product_id: str | None = None, client_name: str | None = None,
                           request_text: str | None = None, world: dict[str, Any] | None = None,
                           virtual_now: Any = None, model_gateway: dict[str, Any] | None = None) -> SubmitOrderOut:
        return factory.submit_order({
            "order_id": order_id, "kind": kind, "run_id": run_id, "product_id": product_id,
            "client_name": client_name, "request_text": request_text, "world": world,
            "virtual_now": virtual_now, "model_gateway": model_gateway,
        })

    @mcp.tool(name="order_status", description="The state of an order: queued, discovering, building, testing, deploying, live or failed.")
    async def order_status(order_id: str) -> OrderStatusOut:
        return factory.order_status(order_id)

    @mcp.tool(name="deliver", description="Pass one live request to the product's live version. The same request_id twice returns the first result.")
    async def deliver(product_id: str, request_id: str, kind: str, virtual_now: Any = None,
                      payload: dict[str, Any] | None = None) -> DeliverOut:
        return await factory.deliver({"product_id": product_id, "request_id": request_id, "kind": kind,
                                      "virtual_now": virtual_now, "payload": payload or {}})

    return mcp
