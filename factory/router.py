"""The traffic router: each delivery goes to the live app version's own process, over HTTP.

The front door already handles "same request_id twice" and records every answer. This part:
- finds the port of the version the live pointer names, and POSTs the delivery to its /deliver;
- if that process is gone, starts it again (same release folder, same settings) and retries once;
- forwards world webhooks (approval.decided, refund.settled, schedule.*) to the live app as deliveries.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from factory import logs
from factory.frontdoor import Factory


class Router:
    def __init__(self, factory: Factory) -> None:
        self.factory = factory
        self.http = httpx.AsyncClient()
        self.restart_lock = asyncio.Lock()

    async def __call__(self, product_id: str, version: str, req: dict[str, Any], budget: float) -> tuple[str, str]:
        row = self.factory.store.get_version(product_id, version)
        if row is None or not row.get("port"):
            return "rejected", f"version {version} of {product_id} has no running app"
        body = {"request_id": req["request_id"], "kind": req.get("kind"), "virtual_now": req.get("virtual_now"),
                "payload": req.get("payload") or {}, "budget_s": max(3.0, budget - 3.0)}
        for attempt in (1, 2):
            try:
                resp = await self.http.post(f"http://127.0.0.1:{row['port']}/deliver", json=body, timeout=budget)
                out = resp.json()
                return str(out.get("status") or "deferred"), str(out.get("summary") or "")
            except (httpx.ConnectError, httpx.RemoteProtocolError) as exc:
                if attempt == 2:
                    raise
                logs.append(self.factory.settings.data_dir / "raw" / "router.jsonl",
                            {"event": "app_unreachable", "product_id": product_id, "version": version,
                             "error": repr(exc)})
                await self.restart(product_id, version)
        return "deferred", "unreachable"

    async def restart(self, product_id: str, version: str) -> None:
        from factory.pipeline import start_app  # the pipeline owns how an app version is started

        async with self.restart_lock:
            if await self.healthy(product_id, version):
                return
            await start_app(self.factory, product_id, version)

    async def healthy(self, product_id: str, version: str) -> bool:
        row = self.factory.store.get_version(product_id, version)
        if not row or not row.get("port"):
            return False
        try:
            r = await self.http.get(f"http://127.0.0.1:{row['port']}/health", timeout=3)
            return r.status_code == 200 and r.json().get("version") == version
        except httpx.HTTPError:
            return False

    async def on_webhook(self, run_id: str | None, type_: str, webhook_id: str, body: dict[str, Any]) -> None:
        """A world webhook arrives through the relay: hand it to the live app like a delivery."""
        if isinstance(body, (str, bytes)):  # the raw signed body: parse it
            try:
                body = json.loads(body)
            except ValueError:
                body = {"raw": body if isinstance(body, str) else body.decode("utf-8", "replace")}
        if not isinstance(body, dict):
            body = {"raw": body}
        data = body.get("data") if isinstance(body.get("data"), dict) else body
        type_ = type_ or str(body.get("type") or "")
        product_id = data.get("product_id") or body.get("product_id") or self.product_for_run(run_id)
        if not product_id:
            logs.append(self.factory.settings.data_dir / "raw" / "router.jsonl",
                        {"event": "webhook_without_product", "webhook_id": webhook_id, "type": type_})
            return
        await self.factory.deliver({"product_id": product_id, "request_id": f"webhook:{webhook_id}",
                                    "kind": type_, "virtual_now": body.get("virtual_now") or data.get("virtual_now"),
                                    "payload": {**data, "event_id": data.get("event_id") or webhook_id}})

    def product_for_run(self, run_id: str | None) -> str | None:
        live = [o["product_id"] for o in self.factory.store.orders()
                if o.get("product_id") and (run_id is None or o.get("run_id") == run_id)
                and self.factory.store.live_version(o["product_id"])]
        return live[-1] if live else None
