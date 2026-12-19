"""Phase 8: the general path end to end, against a fake world in the real Halden shapes (scripts/halden_world.py).

    python scripts/rehearse_general.py --builder anthropic/claude-haiku-5.5 --examiner gemini-3.5-flash-lite \
        --fallback deepseek/deepseek-v4.1-flash [--keep]

There is no template and no question list. Halden is treated as a client the harness has never seen:
1. a new_product order: world -> probe -> discovery (the Halden people replayed from the logs) -> make (build and
   examine at once, gate, repairs, referee) -> deploy the app (its own process) -> mark_build_complete;
2. a shift: the 24 holdout tickets in bursts, an HTTP 503 outage, approvals answered (one twice, one rejected);
3. the holiday change order, with tickets arriving while it is built (held, then sent to the new version);
4. after the change: C1 (approval for $172), C2 (credit offered $167.20), C3 (opened before: still v1, re-sent);
5. re-sends of early tickets under new request ids.

Each ticket is judged by the gate's own judge (factory/gate_runner.judge) on its slice of the shared world, against
the holdout's expectations, which neither the builder nor the examiner ever saw. Also checked: no money above what
is left, every delivery answered, the change switched, post-change tickets served by the new version, and the
factory tools called the real way. Everything runs in a temporary folder.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
TMP = Path(tempfile.mkdtemp(prefix="halden-general-"))
PORT = 9301


def setup_env(a: argparse.Namespace) -> None:
    from make_replay import models_env
    os.environ.update({k: v for k, v in models_env(a.builder, a.examiner, a.fallback).items()
                       if k not in ("FACTORY_PATH", "FACTORY_TEMPLATE")})
    os.environ.update(FACTORY_DATA_DIR=str(TMP / "data"), FACTORY_RECORDS_DIR=str(TMP / "records"),
                      FACTORY_WORKSPACE=str(TMP / "workspace"), FACTORY_PIPELINE="full", SIMHOURS_RELAY_KEY="",
                      PRODUCT_REPO_URL="https://example.invalid/halden-general")
    os.environ.pop("FACTORY_PATH", None)  # the default: the general path
    os.environ.pop("FACTORY_TEMPLATE", None)


async def main(a: argparse.Namespace) -> int:
    setup_env(a)
    import uvicorn

    from checks.halden_holdout import AFTER, CHANGE_AT, T, cases, change_cases
    from factory.config import load_settings
    from factory.gate_runner import judge
    from factory.wiring import build
    from halden_world import APP_TOKEN, FACTORY_TOKEN, HaldenWorld, ids_of
    from change_replay import TEXT

    before, after = cases(), change_cases()
    for c in before + after:
        c["_limit"] = "150" if c["at"] >= CHANGE_AT else "250"
    hw = HaldenWorld(before + after)
    server = uvicorn.Server(uvicorn.Config(hw.app(), host="127.0.0.1", port=PORT, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    _, factory = build(load_settings())
    problems: list[str] = []
    answers: dict[str, dict] = {}
    t0 = time.time()

    def say(text: str) -> None:
        print(f"[{time.time() - t0:6.1f}s] {text}", flush=True)

    async def wait_live(oid: str, limit: float) -> dict:
        start = time.time()
        while time.time() - start < limit:
            st = factory.order_status(oid)
            if st.state in ("live", "failed"):
                return st.model_dump() if hasattr(st, "model_dump") else dict(st.__dict__)
            await asyncio.sleep(1.0)
        return {"state": "timeout"}

    world_block = {"mcp_url": f"http://127.0.0.1:{PORT}/mcp", "factory_token": FACTORY_TOKEN, "app_token": APP_TOKEN,
                   "expires_at": "2026-12-16T00:00:00+00:00"}
    sub = factory.submit_order({"order_id": "halden-order-1", "kind": "new_product", "run_id": "rehearsal",
                                "client_name": "Halden Trail", "world": world_block,
                                "request_text": hw_request(), "virtual_now": "2026-12-14T08:00:00-05:00"})
    pid = sub.product_id
    say(f"new product order accepted: {pid}")
    st = await wait_live("halden-order-1", a.build_limit)
    say(f"new product: {st.get('state')} {str(st.get('detail') or st.get('summary') or '')[:300]}")
    if st.get("state") != "live":
        problems.append(f"the new product did not go live: {json.dumps(st, default=str)[:600]}")
        return finish(problems, hw, factory, a.keep, server, serving)

    async def deliver(rid: str, kind: str, payload: dict, now: str) -> dict:
        hw.world.delivered(kind, payload)
        out = await factory.deliver({"product_id": pid, "request_id": rid, "kind": kind, "virtual_now": now,
                                     "payload": payload})
        answers[rid] = out.model_dump()
        return answers[rid]

    async def run_case(c: dict, tag: str = "") -> None:
        tid, _ = ids_of(c)
        if c.get("outage"):
            hw.world.outage.update(c["outage"])
        for i, d in enumerate(c["deliveries"]):
            payload = dict(d.get("payload") or {})
            if payload.get("approval_id") == "{approval_id}":
                aid = None
                for _ in range(120):  # the app may still be asking (deferred work)
                    aid = hw.approval_for(tid)
                    if aid:
                        break
                    await asyncio.sleep(0.5)
                if aid is None:
                    problems.append(f"{c['id']}: no approval was asked, so the decision cannot be sent")
                    return
                payload["approval_id"] = aid
            await deliver(f"r-{c['id']}-{i}{tag}", d["kind"], payload, d.get("at") or c["at"])
            await asyncio.sleep(0.3)

    # -- 2. the shift before the change -------------------------------------------------------------------------
    plain = [c for c in before if not c.get("outage")]
    for i in range(0, len(plain), 6):
        if i == 12:
            hw.world.down = 4  # an HTTP 503 outage in the middle of a burst
            say("outage: the next 4 world calls answer 503")
        await asyncio.gather(*(run_case(c) for c in plain[i:i + 6]))
    for c in before:
        if c.get("outage"):
            await run_case(c)  # its in-band outage is for its own reads
    await settle(hw)
    say(f"before the change: paid {hw.world.money_total()} in {len(hw.world.money())} payments")
    c3 = next(c for c in after if c["id"] == "C3")
    await deliver("r-C3-0", "ticket.created", dict(c3["deliveries"][0]["payload"]), T)  # opened before the change

    # -- 3. the change order, with tickets arriving while it is built ---------------------------------------------
    ch = factory.submit_order({"order_id": "halden-change-1", "kind": "change", "run_id": "rehearsal",
                               "product_id": pid, "client_name": "Halden Trail", "virtual_now": CHANGE_AT,
                               "request_text": TEXT})
    if not getattr(ch, "accepted", True):
        problems.append(f"the change order was refused: {ch}")
    c2 = next(c for c in after if c["id"] == "C2")
    held = await deliver("r-C2-0", "ticket.created", dict(c2["deliveries"][0]["payload"]), AFTER)
    say(f"C2 sent during the change: {held.get('status')} ({str(held.get('summary'))[:120]})")
    st2 = await wait_live("halden-change-1", a.change_limit)
    say(f"change order: {st2.get('state')} {str(st2.get('detail') or st2.get('summary') or '')[:300]}")
    if st2.get("state") != "live":
        problems.append(f"the change did not go live: {json.dumps(st2, default=str)[:600]}")
    c1 = next(c for c in after if c["id"] == "C1")
    await run_case(c1)
    await deliver("r-C3-1", "ticket.created", dict(c3["deliveries"][0]["payload"]), AFTER)  # C3 re-sent after
    await settle(hw)

    # -- 5. re-sends of early tickets under new request ids ---------------------------------------------------------
    counts = {c["id"]: len(hw.slice(c).writes) for c in before}
    for c in before[:10]:
        first = c["deliveries"][0]
        await deliver(f"resend-{c['id']}", first["kind"], dict(first["payload"]), AFTER)
    await settle(hw)

    # -- checks ---------------------------------------------------------------------------------------------------
    bundle = {"roles": hw.roles}
    table = []
    for c in before + after:
        s = hw.slice(c)
        extra = s.writes[counts[c["id"]]:] if c["id"] in counts else []
        out = {"writes": s.writes, "final_status": s.final_status(), "error": "",
               "repeat_writes": [{"tool": w["tool"]} for w in extra]}
        fails = judge(c, s, out, bundle)
        table.append((c["id"], not fails, fails))
    passed = [cid for cid, ok, _ in table if ok]
    (TMP / "judged.json").write_text(json.dumps([{"id": cid, "ok": ok, "failures": fails} for cid, ok, fails in table],
                                                indent=1), encoding="utf-8")
    say(f"tickets judged by the holdout: {len(passed)}/{len(table)} pass (judged.json)")
    for cid, ok, fails in table:
        if not ok:
            print(f"    {cid:12s} " + "; ".join(f"{f['category']}: {f['detail'][:150]}" for f in fails))
    if hw.world.violations:
        problems.append(f"money above what is left or not positive: {hw.world.violations[:5]}")
    bad = {r: x for r, x in answers.items() if x.get("status") not in ("handled", "deferred")}
    if bad:
        problems.append(f"deliveries not answered handled/deferred: {json.dumps(bad, default=str)[:600]}")
    if st2.get("state") == "live":
        late = {r: x.get("served_by_version") for r, x in answers.items()
                if r.startswith(("r-C1", "r-C3-1", "resend-"))}  # r-C2-0 was answered while held
        old = {r: v for r, v in late.items() if v in (None, "", "1.0.0")}
        if old:
            problems.append(f"after the change, served by the old version: {old}")
    calls = [x["tool"] for x in hw.factory_calls]
    for need in ("view", "ask_person", "mark_build_complete", "report_change_live"):
        if need not in calls:
            problems.append(f"the harness never called {need}")
    found = hw.people.found([x["reply"] for x in hw.asked])
    from fake_people import FACTS
    say(f"discovery: {len(found)} of {len(FACTS)} facts heard in {len(hw.asked)} questions")
    if len(passed) < len(table):
        problems.append(f"{len(table) - len(passed)} of {len(table)} tickets failed the holdout's expectations")
    say(f"paid {hw.world.money_total()} in {len(hw.world.money())} payments; {len(answers)} deliveries")
    return finish(problems, hw, factory, a.keep, server, serving)


def hw_request() -> str:
    from fake_people import HALDEN_REQUEST
    return HALDEN_REQUEST


async def settle(hw, quiet_s: float = 3.0, limit_s: float = 120.0) -> None:  # noqa: ANN001
    """Wait until the world has seen no new call for a few seconds (deferred work and retries finished)."""
    start, last, n = time.time(), time.time(), len(hw.world.calls)
    while time.time() - start < limit_s:
        await asyncio.sleep(0.5)
        if len(hw.world.calls) != n:
            n, last = len(hw.world.calls), time.time()
        elif time.time() - last >= quiet_s:
            return


def finish(problems, hw, factory, keep, server, serving) -> int:  # noqa: ANN001
    for (_pid, _ver), proc in list(getattr(factory, "procs", {}).items()):
        if proc.poll() is None:
            proc.terminate()
    (TMP / "world_state.json").write_text(json.dumps({"money": hw.world.money(), "writes": hw.world.writes,
                                                      "factory_calls": hw.factory_calls, "asked": hw.asked},
                                                     default=str, indent=1), encoding="utf-8")
    print("GENERAL REHEARSAL", "PASSED" if not problems else "FAILED")
    for p in problems:
        print("  -", p)
    print(f"files: {TMP}")
    server.should_exit = True
    if not keep and not problems:
        time.sleep(1.0)
        shutil.rmtree(TMP, ignore_errors=True)
    return 0 if not problems else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--builder", default="")
    ap.add_argument("--examiner", default="")
    ap.add_argument("--fallback", default="")
    ap.add_argument("--build-limit", type=float, default=2700.0, help="seconds for the new product to go live")
    ap.add_argument("--change-limit", type=float, default=1500.0)
    ap.add_argument("--keep", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args())))
