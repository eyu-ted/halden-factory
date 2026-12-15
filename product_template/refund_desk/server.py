"""The refund desk as a small web app. The factory's router sends each delivery here.

    GET  /health   -> {"ok": true, "version": ...}
    POST /deliver  {request_id, kind, virtual_now, payload, budget_s} -> {status, summary, version}

Settings come from the environment (the factory sets them when it starts a version):
    APP_VERSION, PORT, WORLD_MCP_URL, WORLD_TOKEN, PRODUCT_DB, MOLD_PATH, WORLD_TOOLS_PATH, LOG_DIR,
    GEMINI_API_KEY and GEMINI_MODEL (optional: without them the desk reads messages by keywords only).

A delivery that takes longer than its budget is answered "deferred" and finished in the background.
"""

from __future__ import annotations

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from refund_desk.chassis import logs
from refund_desk.chassis.world import WorldClient
from refund_desk.mold import load_mold, policies_from_mold
from refund_desk.pstore import ProductStore
from refund_desk.reader import Reader, gemini_model_fn
from refund_desk.service import Desk


def build_desk(env: dict[str, str] | None = None, world: Any = None) -> Desk:
    env = dict(os.environ if env is None else env)
    version = env.get("APP_VERSION", "0.0.0")
    log_dir = Path(env.get("LOG_DIR", "logs"))
    mold = load_mold(env["MOLD_PATH"]) if env.get("MOLD_PATH") else {}
    tools: dict[str, dict[str, Any]] = {}
    if env.get("WORLD_TOOLS_PATH") and Path(env["WORLD_TOOLS_PATH"]).exists():
        listed = json.loads(Path(env["WORLD_TOOLS_PATH"]).read_text(encoding="utf-8"))
        tools = {t["name"]: t for t in (listed.get("tools", listed) if isinstance(listed, dict) else listed)}
    if world is None:
        world = WorldClient(env["WORLD_MCP_URL"], env["WORLD_TOKEN"], log_path=log_dir / "world_calls.jsonl",
                            who=f"refund-desk-{version}")
    model_fn = None
    if env.get("GEMINI_API_KEY"):
        model_fn = gemini_model_fn(env["GEMINI_API_KEY"], env.get("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    reader = Reader(model_fn, on_call=lambda rec: logs.append(log_dir / "model_calls.jsonl", rec))
    store = ProductStore(env.get("PRODUCT_DB", "data/product.db"))
    return Desk(world, tools, store, reader, policies_from_mold(mold), version, log_dir)


def create_app(desk: Desk) -> Starlette:
    running: set[asyncio.Task[Any]] = set()

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "version": desk.version,
                             "policies": [p.version for p in desk.policies]})

    async def deliver(request: Request) -> JSONResponse:
        req = await request.json()
        rid, kind = str(req.get("request_id", "")), str(req.get("kind", ""))
        budget = float(req.get("budget_s") or 90)
        task = asyncio.get_running_loop().create_task(
            desk.handle(kind, req.get("payload") or {}, req.get("virtual_now"), rid))
        running.add(task)
        task.add_done_callback(running.discard)
        try:
            status, summary = await asyncio.wait_for(asyncio.shield(task), timeout=budget)
        except asyncio.TimeoutError:
            status, summary = "deferred", f"{kind}: still working; it will finish in the background"
        except Exception as exc:  # noqa: BLE001 - one bad request must not take the desk down
            desk.log({"event": "deliver_error", "request_id": rid, "kind": kind, "error": repr(exc)[:500]})
            status, summary = "deferred", f"{kind}: hit an error ({type(exc).__name__}); will retry when re-sent"
        desk.log({"event": "deliver", "request_id": rid, "kind": kind, "status": status, "summary": summary})
        return JSONResponse({"status": status, "summary": summary, "version": desk.version})

    @asynccontextmanager
    async def lifespan(_: Starlette):  # type: ignore[no-untyped-def]
        yield
        for t in list(running) + list(desk.background):
            t.cancel()
        if hasattr(desk.world, "aclose"):
            await desk.world.aclose()

    return Starlette(routes=[Route("/health", health), Route("/deliver", deliver, methods=["POST"])],
                     lifespan=lifespan)


def main() -> None:
    import uvicorn

    desk = build_desk()
    uvicorn.run(create_app(desk), host="127.0.0.1", port=int(os.environ.get("PORT", "9101")), log_level="warning")


if __name__ == "__main__":
    main()
