"""The product as a small web app: the factory's router sends each delivery here. Harness-owned.

    GET  /health   -> {"ok": true, "version": ..., "policies": [...]}
    POST /deliver  {request_id, kind, virtual_now, payload, budget_s} -> {status, summary, version}

A delivery that takes longer than its budget is answered "deferred" and finished in the background; one bad
request never takes the app down.

Settings come from the environment (the factory sets them when it starts a version):
    APP_VERSION, PORT, WORLD_MCP_URL, WORLD_TOKEN, PRODUCT_DB, MOLD_PATH, WORLD_TOOLS_PATH, LOG_DIR,
    PRODUCT_MODULE (default "app.product"), and the model settings read by ModelHub (optional: without a model
    the reader uses the product's keyword reading).
"""

from __future__ import annotations

import asyncio
import importlib
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import logs
from .engine import Engine
from .policy import load_mold, policies_from_mold
from .store import Store
from .world import WorldClient


def load_tools(path: str | None) -> dict[str, dict[str, Any]]:
    if not path or not Path(path).exists():
        return {}
    listed = json.loads(Path(path).read_text(encoding="utf-8"))
    items = listed.get("tools", listed) if isinstance(listed, dict) else listed
    return {t["name"]: t for t in items}


def make_reader(product: Any, env: dict[str, str], log_dir: Path) -> Any:
    """The product's own reader (make_reader), else the chassis reader on the product's FIELDS."""
    if hasattr(product, "make_reader"):
        return product.make_reader(env, log_dir)
    if not getattr(product, "FIELDS", None):
        return None
    from .models import ModelHub
    from .reader import Reader
    hub = ModelHub(calls_log=log_dir / "model_calls.jsonl", env=env)
    if not hub.endpoints:  # no model set up: the product's keyword reading only
        hub = None
    return Reader(product.FIELDS, getattr(product, "DOMAIN", "a customer service desk"), hub,
                  getattr(product, "keyword_reading", None), getattr(product, "SAFETY", None),
                  on_call=lambda rec: logs.append(log_dir / "model_calls.jsonl", rec))


def build_engine(env: dict[str, str] | None = None, world: Any = None, product: Any = None) -> Engine:
    env = dict(os.environ if env is None else env)
    product = product or importlib.import_module(env.get("PRODUCT_MODULE", "app.product"))
    version = env.get("APP_VERSION", "0.0.0")
    log_dir = Path(env.get("LOG_DIR", "logs"))
    mold = load_mold(env["MOLD_PATH"]) if env.get("MOLD_PATH") else {}
    policies = product.policies_from_mold(mold) if hasattr(product, "policies_from_mold") else policies_from_mold(mold)
    if world is None:
        world = WorldClient(env["WORLD_MCP_URL"], env["WORLD_TOKEN"], log_path=log_dir / "world_calls.jsonl",
                            who=f"app-{version}")
    return Engine(world, load_tools(env.get("WORLD_TOOLS_PATH")), Store(env.get("PRODUCT_DB", "data/product.db")),
                  product, policies, version, log_dir, reader=make_reader(product, env, log_dir))


def create_app(engine: Any) -> Starlette:
    running: set[asyncio.Task[Any]] = set()

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "version": engine.version,
                             "policies": [p.version for p in engine.policies]})

    async def deliver(request: Request) -> JSONResponse:
        req = await request.json()
        rid, kind = str(req.get("request_id", "")), str(req.get("kind", ""))
        budget = float(req.get("budget_s") or 90)
        task = asyncio.get_running_loop().create_task(
            engine.handle(kind, req.get("payload") or {}, req.get("virtual_now"), rid))
        running.add(task)
        task.add_done_callback(running.discard)
        try:
            status, summary = await asyncio.wait_for(asyncio.shield(task), timeout=budget)
        except asyncio.TimeoutError:
            status, summary = "deferred", f"{kind}: still working; it will finish in the background"
        except Exception as exc:  # noqa: BLE001 - one bad request must not take the app down
            engine.log({"event": "deliver_error", "request_id": rid, "kind": kind, "error": repr(exc)[:500]})
            status, summary = "deferred", f"{kind}: hit an error ({type(exc).__name__}); will retry when re-sent"
        engine.log({"event": "deliver", "request_id": rid, "kind": kind, "status": status, "summary": summary})
        return JSONResponse({"status": status, "summary": summary, "version": engine.version})

    @asynccontextmanager
    async def lifespan(_: Starlette):  # type: ignore[no-untyped-def]
        yield
        for t in list(running) + list(engine.background):
            t.cancel()
        if hasattr(engine.world, "aclose"):
            await engine.world.aclose()

    return Starlette(routes=[Route("/health", health), Route("/deliver", deliver, methods=["POST"])],
                     lifespan=lifespan)


def main() -> None:
    import uvicorn

    engine = build_engine()
    uvicorn.run(create_app(engine), host="127.0.0.1", port=int(os.environ.get("PORT", "9101")), log_level="warning")


if __name__ == "__main__":
    main()
