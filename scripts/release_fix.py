"""Ship a fixed app version for a product through the same checks as the pipeline (a person runs this).

    python scripts/release_fix.py prepare --order <order_id> --version 1.0.1 --issue 3 --title "..."
        copy the fixed app code from product_template/ into the product repo, commit (issue + run + order),
        builder tests + self-check against the real world tools + hidden gate, release folder + settings
    python scripts/run_app.py data/products/<pid>/releases/<version>.env.json     (start it; separate process)
    python scripts/release_fix.py switch --order <order_id> --version 1.0.1
        health check, move the live pointer in one write, stop the old version
    python scripts/release_fix.py mark --order <order_id> --version 1.0.1
        mark_build_complete with the release (only if the order's first call did not go through)

Every step writes a ledger row, like the pipeline's stages.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import httpx  # noqa: E402

from factory.config import load_settings  # noqa: E402
from factory.frontdoor import Factory  # noqa: E402
from factory.pipeline import TEMPLATE, Ctx, app_env, build_repo, free_port, gate, repo_url, snapshot, verify  # noqa: E402
from factory.store import Store  # noqa: E402
from factory.toolargs import build_args, resolve  # noqa: E402

CODE_PATHS = ["refund_desk", "tests", "pytest.ini", "requirements.txt", "README.md", ".gitignore"]


def context(order_id: str) -> Ctx:
    settings = load_settings()
    store = Store(settings.data_dir / "factory.sqlite3")
    order = store.get_order(order_id)
    if order is None:
        raise SystemExit(f"no order {order_id}")
    return Ctx(Factory(settings, store), order)


async def prepare(ctx: Ctx, version: str, issue: int, title: str, body: str) -> None:
    import yaml

    started = time.time()
    for name in CODE_PATHS:
        src, dst = TEMPLATE / name, ctx.repo / name
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        elif src.exists():
            shutil.copy2(src, dst)
    mold = yaml.safe_load((ctx.repo / "mold.yaml").read_text(encoding="utf-8"))
    sha = await build_repo(ctx, mold, [], version, issue, title, body)
    ctx.ledger_row("build", started, "ok", commit=sha, issue=issue, note="fix release")
    started = time.time()
    checked = await verify(ctx)
    ctx.ledger_row("verify", started, "ok", commit=sha, builder_tests=checked["builder_tests"],
                   selfcheck_ok=(checked.get("selfcheck") or {}).get("ok"))
    started = time.time()
    result = await gate(ctx)
    ctx.ledger_row("gate", started, "ok", commit=sha, checks=result["total"])
    folder = snapshot(ctx, version)
    port = free_port(9102)
    env_path = folder.parent / f"{version}.env.json"
    env_path.write_text(json.dumps(app_env(ctx, version, folder, port)), encoding="utf-8")
    ctx.store.upsert_version(ctx.pid, version, commit_sha=sha, port=port, state="ready")
    print(json.dumps({"commit_sha": sha, "port": port, "env": str(env_path), "builder_tests": checked["builder_tests"],
                      "selfcheck_ok": (checked.get("selfcheck") or {}).get("ok"),
                      "selfcheck_must_fail": (checked.get("selfcheck") or {}).get("must_fail"),
                      "gate": f"{result['total']} checks passed"}))


async def switch(ctx: Ctx, version: str) -> None:
    started = time.time()
    row = ctx.store.get_version(ctx.pid, version)
    async with httpx.AsyncClient() as http:
        r = await http.get(f"http://127.0.0.1:{row['port']}/health", timeout=5)
        if r.status_code != 200 or r.json().get("version") != version:
            raise SystemExit(f"{version} is not healthy on port {row['port']}: {r.text[:200]}")
    old = ctx.store.live_version(ctx.pid)
    ctx.store.set_live(ctx.pid, version)
    ctx.ledger_row("deploy", started, "ok", commit=row.get("commit_sha"), note=f"live pointer {old} -> {version}")
    if old and old != version:
        old_row = ctx.store.get_version(ctx.pid, old) or {}
        if old_row.get("pid"):
            subprocess.run(["taskkill", "/PID", str(old_row["pid"]), "/T", "/F"], capture_output=True)
        ctx.store.upsert_version(ctx.pid, old, state="retired")
    print(json.dumps({"live": ctx.store.live_version(ctx.pid), "retired": old}))


async def mark(ctx: Ctx, version: str, notes: str) -> None:
    started = time.time()
    row = ctx.store.get_version(ctx.pid, version)
    release = {"product_id": ctx.pid, "version": version, "repo_url": repo_url(ctx), "commit_sha": row["commit_sha"],
               "notes": notes[:1800]}
    ctx.ftools = {t["name"]: t for t in json.loads((ctx.home / "factory_tools.json").read_text(encoding="utf-8"))}
    name = resolve("mark_build_complete", list(ctx.ftools))
    args = build_args(ctx.ftools[name]["inputSchema"], {"order_id": ctx.oid, **release, "release": release}, name)
    try:
        out = await ctx.fworld.call(name, args, retry=True)
    finally:
        await ctx.fworld.aclose()
    ctx.ledger_row("release", started, "ok", commit=row["commit_sha"])
    ctx.status("live", "live", f"{version} live on port {row['port']}", release=release)
    print(json.dumps({"mark_build_complete": out, "release": release}, default=str))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["prepare", "switch", "mark"])
    ap.add_argument("--order", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--issue", type=int, default=0)
    ap.add_argument("--title", default="")
    ap.add_argument("--body", default="")
    ap.add_argument("--notes", default="")
    a = ap.parse_args()
    ctx = context(a.order)
    if a.step == "prepare":
        asyncio.run(prepare(ctx, a.version, a.issue, a.title, a.body))
    elif a.step == "switch":
        asyncio.run(switch(ctx, a.version))
    else:
        asyncio.run(mark(ctx, a.version, a.notes))


if __name__ == "__main__":
    main()
