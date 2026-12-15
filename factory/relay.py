"""The relay worker: the front door's second way in, for a harness that runs on a laptop.

Sim Hours could not reach our public URL, so the harness connects OUT to Sim Hours' relay MCP server
(SIMHOURS_RELAY_URL, Bearer SIMHOURS_RELAY_KEY) and loops:

    endpoint_inbox_next (long-poll) -> endpoint_inbox_ack -> do the work -> endpoint_reply

An item is a contract tool call (describe, submit_order, order_status, deliver), a health check, a
world webhook (approval.decided, refund.settled) or a probe. Each item goes to the same Factory
methods the HTTPS front door uses, so both doors behave the same.

Several pollers run at once and each item is handled in its own task, so a slow delivery never
blocks the next one. A message_id that comes again gets the first answer again; work never runs
twice for it.
"""

from __future__ import annotations

import asyncio
import time
import traceback
from typing import Any

from factory import logs
from factory.frontdoor import Factory
from factory.world import WorldClient, WorldError


class RelayWorker:
    def __init__(self, factory: Factory, url: str, key: str, *, pollers: int = 1,
                 client: Any | None = None, wait_s: float = 20) -> None:
        self.factory, self.pollers, self.wait_s = factory, pollers, wait_s
        log_dir = factory.settings.data_dir / "raw"
        self.log_path = log_dir / "relay.jsonl"
        # Each poller has its own MCP session, and replies use another one, so a 20-second long-poll
        # can never hold up an answer (the relay may serve one session's requests one at a time).
        if client is not None:
            self.client = client
            self.poll_clients = [client] * pollers
        else:
            self.client = WorldClient(url, key, log_path=None, who="relay-reply", timeout=20, attempts=3)
            self.poll_clients = [WorldClient(url, key, log_path=None, who=f"relay-poll-{i}",
                                             timeout=self.wait_s + 20, attempts=1) for i in range(pollers)]
        self.answers: dict[str, dict[str, Any]] = {}  # message_id -> the reply we sent
        self.inflight: dict[str, asyncio.Task[Any]] = {}
        self.stopping = False
        self.last_poll_ok: float | None = None

    # -- the loop ---------------------------------------------------------------------------------
    async def run(self) -> None:
        await asyncio.gather(*(self._poll(i) for i in range(self.pollers)))

    async def stop(self) -> None:
        self.stopping = True

    async def _poll(self, n: int) -> None:
        backoff = 1.0
        while not self.stopping:
            try:
                got = await self.poll_clients[n].call("endpoint_inbox_next", {"wait_s": self.wait_s}, retry=False)
                self.last_poll_ok, backoff = time.time(), 1.0
            except (WorldError, Exception) as exc:  # noqa: BLE001 - keep polling whatever happens
                logs.append(self.log_path, {"event": "poll_error", "poller": n, "error": repr(exc)[:300]})
                await asyncio.sleep(backoff)
                backoff = min(15.0, backoff * 2)
                continue
            item = self._item_of(got)
            if item is None:
                continue
            mid = str(item.get("message_id"))
            if mid in self.inflight:  # the same message being handled: its first handler replies
                continue
            task = asyncio.get_running_loop().create_task(self.handle(item))
            self.inflight[mid] = task
            task.add_done_callback(lambda _t, m=mid: self.inflight.pop(m, None))

    @staticmethod
    def _item_of(got: Any) -> dict[str, Any] | None:
        if not isinstance(got, dict):
            return None
        if "message_id" in got:
            return got
        item = got.get("item")
        return item if isinstance(item, dict) and item.get("message_id") else None

    # -- one item ---------------------------------------------------------------------------------
    async def handle(self, item: dict[str, Any]) -> None:
        mid = str(item["message_id"])
        started = time.time()
        logs.append(self.log_path, {"event": "item", "message_id": mid, "kind": item.get("kind"),
                                    "tool": item.get("tool"), "type": item.get("type"),
                                    "run_id": item.get("run_id"), "deadline": item.get("deadline"),
                                    "item": logs.redact(item)})
        if mid in self.answers:  # came again after we answered: the first answer again
            await self._reply(mid, self.answers[mid], started, again=True)
            return
        if item.get("kind") == "call" and item.get("tool") == "deliver":
            # Only deliveries can take long; quick items are answered at once without an ack round trip.
            try:
                await self.client.call("endpoint_inbox_ack", {"message_id": mid}, retry=True)
            except WorldError as exc:
                logs.append(self.log_path, {"event": "ack_error", "message_id": mid, "error": str(exc)[:300]})
        try:
            reply = await self.dispatch(item)
        except Exception as exc:  # noqa: BLE001
            logs.append(self.log_path, {"event": "handler_error", "message_id": mid, "error": repr(exc),
                                        "trace": traceback.format_exc()[-2000:]})
            reply = {"error": {"code": "harness_error", "message": f"{type(exc).__name__}"}}
        self.answers[mid] = reply
        await self._reply(mid, reply, started)

    async def _reply(self, mid: str, reply: dict[str, Any], started: float, again: bool = False) -> None:
        try:
            result = await self.client.call("endpoint_reply", {"message_id": mid, **reply}, retry=True)
        except WorldError as exc:
            result = {"error": str(exc)[:300]}
        logs.append(self.log_path, {"event": "replied", "message_id": mid, "again": again,
                                    "ms": round((time.time() - started) * 1000),
                                    "reply": logs.redact(reply), "relay_said": logs.redact(result)})

    async def dispatch(self, item: dict[str, Any]) -> dict[str, Any]:
        kind = item.get("kind")
        f = self.factory
        if kind in ("call", "health"):
            tool, args = item.get("tool") or ("describe" if kind == "health" else None), item.get("args") or {}
            if tool == "describe":
                return {"output": f.describe().model_dump()}
            if tool == "submit_order":
                order = dict(args)
                if "run_id" not in order and item.get("run_id"):
                    order["run_id"] = item["run_id"]
                return {"output": f.submit_order(order).model_dump()}
            if tool == "order_status":
                return {"output": f.order_status(str(args.get("order_id", ""))).answer()}
            if tool == "deliver":
                req = {"product_id": args.get("product_id") or "", "request_id": str(args.get("request_id")),
                       "kind": args.get("kind") or "", "virtual_now": args.get("virtual_now"),
                       "payload": args.get("payload") or {}}
                return {"output": (await f.deliver(req)).model_dump()}
            return {"error": {"code": "unknown_tool", "message": f"no tool {tool!r}"}}
        if kind == "webhook":
            await f.webhook(run_id=item.get("run_id"), type_=item.get("type") or "",
                            webhook_id=str(item.get("webhook_id") or item["message_id"]),
                            body=item.get("body") or {})
            return {"output": {}}
        if kind == "probe":
            return {"output": {"status": 200, "body": {"ok": True, "name": "halden-factory"}}}
        return {"error": {"code": "unknown_kind", "message": f"no kind {kind!r}"}}

    async def send_webhook(self, run_id: str, webhook_id: str, type_: str, data: dict[str, Any],
                           in_reply_to: str | None = None) -> Any:
        args: dict[str, Any] = {"run_id": run_id, "webhook_id": webhook_id, "type": type_, "data": data}
        if in_reply_to:
            args["in_reply_to"] = in_reply_to
        return await self.client.call("run_webhook_send", args, retry=True)
