"""Assemble the front door: the MCP app at /mcp, a public /health, and the signature guard in front.

The MCP endpoint is served at exactly ``/mcp`` (no trailing-slash redirect), so register
``https://<your-host>/mcp`` in Sim Hours.
"""

from __future__ import annotations

from typing import Any

from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from factory import logs
from factory.auth import SignatureGuard
from factory.config import HARNESS_NAME, HARNESS_VERSION, Settings, load_settings
from factory.frontdoor import Dispatch, Factory, Pipeline, build_mcp
from factory.models import ModelHub
from factory.store import Store


def create_app(settings: Settings | None = None, store: Store | None = None,
               pipeline: Pipeline | None = None, dispatch: Dispatch | None = None) -> tuple[Any, Factory]:
    settings = settings or load_settings()
    store = store or Store(settings.data_dir / "factory.sqlite3")
    # Every model call: committed log without prompts (ledger/model_calls.jsonl), prompts and answers in the
    # git-ignored data/raw/model-io.jsonl, and the kill switch: create data/KILL to stop all model calls.
    hub = ModelHub(settings.records_dir / "ledger" / "model_calls.jsonl", settings.data_dir / "raw" / "model-io.jsonl",
                   kill_file=settings.data_dir / "KILL")
    factory = Factory(settings, store, pipeline=pipeline, dispatch=dispatch, hub=hub)
    mcp = build_mcp(factory)
    # Stateless + plain JSON answers: every call stands alone, which suits a signed server-to-server
    # caller. Host checks are off because the public tunnel host varies; the signature guard is the lock.
    app = mcp.streamable_http_app(
        streamable_http_path="/mcp", json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    async def health(_: Request) -> JSONResponse:
        live = {}
        for order in store.orders():
            pid = order.get("product_id")
            if pid:
                live[pid] = store.live_version(pid)
        return JSONResponse({"ok": True, "name": HARNESS_NAME, "version": HARNESS_VERSION,
                             "secret_loaded": bool(settings.secret), "live": live})

    app.add_route("/health", health, methods=["GET"])
    guarded = SignatureGuard(app, settings.secret, prefix="/mcp", max_skew=settings.max_skew_s,
                             on_request=logs.frontdoor_logger(settings.data_dir / "raw" / "frontdoor.jsonl"),
                             replies=store)
    return guarded, factory
