"""The refund desk as a small web app (the chassis's server): GET /health and POST /deliver.

Settings come from the environment (the factory sets them when it starts a version):
    APP_VERSION, PORT, WORLD_MCP_URL, WORLD_TOKEN, PRODUCT_DB, MOLD_PATH, WORLD_TOOLS_PATH, LOG_DIR,
    GEMINI_API_KEY and GEMINI_MODEL (optional: without them the desk reads messages by keywords only).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from refund_desk import product
from refund_desk.chassis.server import create_app, load_tools  # noqa: F401 - create_app is the app
from refund_desk.chassis.world import WorldClient
from refund_desk.mold import load_mold, policies_from_mold
from refund_desk.pstore import ProductStore
from refund_desk.service import Desk


def build_desk(env: dict[str, str] | None = None, world: Any = None) -> Desk:
    env = dict(os.environ if env is None else env)
    version = env.get("APP_VERSION", "0.0.0")
    log_dir = Path(env.get("LOG_DIR", "logs"))
    mold = load_mold(env["MOLD_PATH"]) if env.get("MOLD_PATH") else {}
    if world is None:
        world = WorldClient(env["WORLD_MCP_URL"], env["WORLD_TOKEN"], log_path=log_dir / "world_calls.jsonl",
                            who=f"refund-desk-{version}")
    return Desk(world, load_tools(env.get("WORLD_TOOLS_PATH")), ProductStore(env.get("PRODUCT_DB", "data/product.db")),
                product.make_reader(env, log_dir), policies_from_mold(mold), version, log_dir)


def main() -> None:
    import uvicorn

    desk = build_desk()
    uvicorn.run(create_app(desk), host="127.0.0.1", port=int(os.environ.get("PORT", "9101")), log_level="warning")


if __name__ == "__main__":
    main()
