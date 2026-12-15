"""Choose the pipeline and dispatcher the front door runs with.

FACTORY_PIPELINE=probe (default until the full pipeline lands): on any order, connect to the world
with the factory token, save its tool list and ``view`` under data/raw/, and stop. This is how we
learn the real world's shapes from the contract check without guessing.
"""

from __future__ import annotations

import json
import os
from typing import Any

from factory import logs
from factory.config import Settings
from factory.frontdoor import Factory
from factory.world import WorldClient, WorldError


async def probe_pipeline(factory: Factory, order: dict[str, Any]) -> None:
    store, settings = factory.store, factory.settings
    oid = order["order_id"]
    store.set_order(oid, state="discovering", stage="probe-world", note="reading the world")
    world = order.get("world") or {}
    url, token = world.get("mcp_url"), world.get("factory_token")
    out: dict[str, Any] = {"order": logs.redact(order)}
    if not url or not token:
        store.set_order(oid, note="probe: order has no world mcp_url/factory_token")
        logs.append(settings.data_dir / "raw" / "probe.jsonl", {"order_id": oid, "result": "no world"})
        return
    client = WorldClient(url, token, log_path=settings.data_dir / "raw" / "world-calls.jsonl", who="probe")
    try:
        out["initialize"] = await client.initialize()
        out["tools"] = await client.list_tools()
        try:
            out["view"] = await client.call("view", {}, retry=False)
        except WorldError as exc:
            out["view_error"] = str(exc)
        note = f"probe: world has {len(out['tools'])} tools"
    except (WorldError, Exception) as exc:  # noqa: BLE001 - record whatever went wrong
        out["error"] = repr(exc)
        note = f"probe failed: {type(exc).__name__}"
    finally:
        await client.aclose()
    path = settings.data_dir / "raw" / f"world-{oid}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(logs.redact(out), indent=2, default=str), encoding="utf-8")
    store.set_order(oid, note=note)


def build(settings: Settings) -> tuple[Any, Factory]:
    from factory.app import create_app

    mode = os.environ.get("FACTORY_PIPELINE", "probe")
    if mode != "full":
        return create_app(settings, pipeline=probe_pipeline)
    from factory.pipeline import full_pipeline
    from factory.router import Router

    app, factory = create_app(settings, pipeline=full_pipeline)
    router = Router(factory)
    factory.dispatch, factory.on_webhook = router, router.on_webhook
    return app, factory
