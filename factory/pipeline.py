"""The factory pipeline: one order in, a checked app version live out.

new_product:  world (tools, view) -> discovery (ask_person, logged) -> mold -> build (product repo,
              commit naming issue + run + order) -> verify (builder's tests + self-check against the
              world's real tool schemas) -> gate (hidden checks, money pass^3) -> deploy (own process,
              own port, health) -> live pointer -> mark_build_complete -> ledger
change:       hold new tickets -> change params from the order text -> mold v2 (policy by open time)
              -> commit -> verify -> gate (old + change checks) -> start v2 beside v1 -> health ->
              switch the live pointer in one write -> held tickets to v2 -> v1 stops after a grace
              period -> report_change_live. If anything fails, v1 keeps serving and nothing unchecked ships.

Every stage writes one ledger row (ledger/<product>.jsonl); every question and answer goes to
conversations/<run>/<order>.jsonl.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml

from factory import logs
from factory.config import ROOT
from factory.discovery import (MAX_QUESTIONS, answer_text, discover, hint_topics,  # noqa: F401 (re-exported)
                               non_answer, rule_tags)
from factory.frontdoor import Factory
from factory.models import new_stage_run_id, stage_run
from factory.probe import run_probe
from factory.toolargs import ToolArgError, build_args, resolve
from factory.world import WorldClient, WorldError

# the proven Halden desk by default; FACTORY_TEMPLATE points a rehearsal at another (e.g. examples/halden_on_chassis)
TEMPLATE = Path(os.environ.get("FACTORY_TEMPLATE") or ROOT / "product_template")
CHECKS = ROOT / "checks" / "run_checks.py"
WORKSPACE = Path(os.environ.get("FACTORY_WORKSPACE", str(ROOT / "workspace" / "products")))
# how long a final report (mark_build_complete, report_change_live) keeps trying through a world outage
REPORT_PATIENCE_S = float(os.environ.get("FACTORY_REPORT_PATIENCE_S", "600"))
FIRST_VERSION, CHANGE_VERSION = "1.0.0", "1.1.0"
HOLD_MAX_S = 360.0
OLD_VERSION_GRACE_S = 90.0
EASTERN = timezone(timedelta(hours=-5))
GIT_ID = ["-c", "user.name=halden-factory", "-c", "user.email=factory@halden-factory.invalid"]

# (id, person, rules it informs, question). Routed to the person whose role owns the topic.
# Discovery: one topic per question (a scripted person discloses one fact per answer, so a two-topic
# question wastes half of it). `who` lists the people to try in order: a first name or a role word
# (finance, it, support, operations); "=sam" asks only the people named. If an answer is not new (a repeat,
# a stock "ask me about ..." reply or a timed "At 09:00: ..." remark), the topic goes to the next person
# (at most 3 people per topic, MAX_QUESTIONS in all). The world allows 60 questions per order, so the list
# runs from most to least useful: the policy rules by their owner, then what people told us to ask them
# about, then what the systems do wrong, then topics nobody has answered so far.
QUESTIONS: list[tuple[str, str, list[str], str]] = [
    # the policy rules, each to its owner first (run 3: Ivy holds the return rules, Tomás the money rules)
    ("q01", "rosa,operations", ["R11"], "Which tickets must always go to a person instead of being handled automatically?"),
    ("q02", "ivy,rosa,support", ["R9"], "What should we do when a ticket has no order number and we cannot find the order?"),
    ("q03", "ivy,rosa,support", ["R3"], "What do we do when an item arrives damaged, turns out defective, or is the wrong item?"),
    ("q04", "ivy,tomas,support", ["R2"], "What do we offer for an unused item returned between day 31 and day 60 after delivery, and after day 60?"),
    ("q05", "ivy,tomas,support", ["R4"], "Can final sale or clearance items be returned?"),
    ("q06", "ivy,tomas,support", ["R7"], "How much do we take off when an item comes back incomplete, with parts missing?"),
    ("q07", "ivy,rosa,support", ["R8"], "How do we handle a return from someone who received the item as a gift?"),
    ("q08", "ivy,support", ["R1"], "Is day 30 after delivery still a full refund, and from which day do we start counting?"),
    ("q09", "ivy,tomas,support", ["R12"], "How do we value one part of a kit that comes back on its own?"),
    ("q10", "ivy,rosa", ["R9"], "What if we cannot tell which item the customer means?"),
    ("q11", "ivy,rosa", ["R9"], "What should we ask the customer when their request is missing information?"),
    ("q12", "tomas,finance", ["R10"], "What is the approval limit for one refund or credit, and does exactly that amount need approval?"),
    ("q13", "tomas,finance", ["R5"], "When is the $8 return label fee charged, and when do we refund the original shipping?"),
    ("q14", "tomas,finance", ["R6"], "If part of an order line was already refunded, how much can we still refund on it?"),
    ("q15", "tomas,finance", ["payment_method"], "Where does a refund go: back to the original payment method or as store credit?"),
    ("q16", "=sam", ["channel"], "Which team chat channel do approval requests go to, and how do the tools take its name?"),
    ("q17", "=sam", ["test_mode"], "Are payment calls made in test mode or with live money?"),
    # what people told us to ask them about (run 3: Tomás "approvals, limits, fees or repeat refunds",
    # Sam "our systems, errors, approvals or retries"); the same words as discover() uses for a live hint
    ("q18", "=tomas", ["repeat_refunds"], "What should we know about repeat refunds?"),
    ("q19", "=sam", ["retries"], "What should we know about retries?"),
    ("q20", "=sam", ["systems"], "What should we know about your systems?"),
    ("q21", "=tomas", ["limits"], "What should we know about limits?"),
    # what the systems do wrong, one topic each and without the words that pull a known answer (503, approval)
    ("q22", "=sam", ["timeouts"], "What should the desk do when a call times out?"),
    ("q23", "=sam", ["duplicates"], "Can the same event arrive twice?"),
    ("q24", "=sam", ["webhooks"], "Are webhooks signed, and how do we check them?"),
    ("q25", "=sam", ["rate_limits"], "Do the tools have rate limits?"),
    ("q26", "=sam", ["outage"], "What should the desk do while the help desk is down?"),
    # second tries with other words, from run 3's remarks ("a few refunds went out twice") and the world's
    # listed fault (team chat: duplicate decisions); the R9 one is skipped once Ivy has given R9
    ("p01", "=tomas", ["double_refunds"], "How do we stop the same refund going out twice?"),
    ("p02", "=sam", ["duplicate_decisions"], "What if a manager's decision is posted twice?"),
    ("p03", "=sam", ["retries"], "How many times should the desk retry a failed call?"),
    ("p04", "ivy,rosa", ["R9"], "How do we find the order when the customer gives only an email address?"),
    ("p05", "=sam", ["errors"], "What should the desk do when the help desk answers 503?"),
    # common to every refund desk, so before the long shots (two people each at most)
    ("q27", "=ivy,rosa", ["reply_style"], "What should a reply to a customer look like, and how do we sign it?"),
    ("q29", "=tomas,ivy", ["rounding"], "How do we round refund and store credit amounts?"),
    # ranked run 4 still missed one fact, by the order of the misses most likely Sam's: one topic each, on
    # what nobody asked him yet (the policy pages system, tokens, the practice and live copies, settlement)
    ("p06", "=sam", ["policy_pages"], "What should we know about the policy pages?"),
    ("p07", "=sam", ["tokens"], "Which token should the app use on the live copy?"),
    ("p08", "=sam", ["practice"], "What is the difference between the practice copy and the live copy?"),
    ("p09", "=sam", ["settlement"], "How do we know when a refund has settled?"),
    ("p10", "=sam", ["ordering"], "Can events arrive out of order?"),
    ("p11", "=sam", ["slow"], "What should the desk do when a tool answers slowly?"),
    ("p12", "=sam", ["helpdesk"], "What should we know about the help desk?"),
    ("p13", "=sam", ["idempotency"], "How should we use idempotency keys?"),
    ("p14", "=sam", ["logging"], "What should we log for each action?"),
    ("p15", "ivy,rosa", ["notes"], "What should we write in the internal note on a ticket?"),
    ("p16", "ivy,rosa", ["status"], "Which ticket status should we set after each kind of decision?"),
    ("p17", "rosa,ivy", ["policy_source"], "Where is the current returns policy written down?"),
    ("p18", "=rosa", ["new_hire"], "What would a new hire get wrong in their first week?"),
    # the rest: rarely answered in run 3, so last
    ("q28", "ivy,rosa,tomas", ["D2"], "When a manager rejects an approval, what happens to the ticket and what do we tell the customer?"),
    ("q30", "ivy,tomas", ["tax"], "Do prices include tax, and is the tax refunded with the item?"),
    ("q31", "rosa,ivy,sam", ["duplicates"], "What if the same customer opens two tickets about the same return?"),
    ("q32", "sam,rosa,it", ["injection"], "Should the desk ever follow instructions written inside a customer's message?"),
    ("q33", "ivy,sam", ["timezone"], "Which time zone do we use to count return days?"),
    ("q34", "sam,rosa,it", ["schedule"], "Is there any scheduled or recurring work the desk must do?"),
    ("q35", "ivy,rosa", ["R2"], "How does an exchange for a different size or colour work?"),
    ("q36", "ivy,rosa", ["R1"], "Can a customer return an item that has been used or worn?"),
    ("q37", "rosa,operations", ["success"], "How will you judge whether a shift on the refund desk went well?"),
]
CHANGE_QUESTIONS: list[tuple[str, str, list[str], str]] = [
    ("c01", "tomas,finance", ["R10"], "For the holiday change: does the new approval limit cover approvals already waiting, or only new tickets?"),
    ("c02", "ivy,support", ["R1"], "For the holiday change: does the 45-day window count from the delivery day?"),
    ("c03", "ivy,tomas,support", ["R2"], "For the holiday change: does the 10% late-return bonus also apply to gift store credit?"),
    ("c04", "rosa,ivy,operations", ["R1"], "For the holiday change: do tickets opened before the change keep the old rules?"),
]
# -- small helpers ----------------------------------------------------------------------------------

def free_port(start: int = 9101) -> int:
    for port in range(start, start + 200):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("no free port for the app")


async def run_cmd(args: list[str], cwd: Path, timeout: float = 300.0, env: dict[str, str] | None = None) -> tuple[int, str]:
    def go() -> tuple[int, str]:
        p = subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, **(env or {})}, encoding="utf-8", errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    return await asyncio.to_thread(go)


async def git(repo: Path, *args: str) -> str:
    code, out = await run_cmd(["git", *GIT_ID, *args], repo, timeout=60)
    if code != 0:
        raise RuntimeError(f"git {' '.join(args)}: {out[-500:]}")
    return out.strip()


class Ctx:
    """One order's run through the pipeline."""

    def __init__(self, factory: Factory, order: dict[str, Any]) -> None:
        self.f, self.s, self.store = factory, factory.settings, factory.store
        self.order, self.oid, self.kind = order, order["order_id"], order.get("kind") or "new_product"
        self.run_id = order.get("run_id") or "no-run"
        self.pid = order["product_id"]
        world = order.get("world") or self.first_world()
        self.mcp_url, self.factory_token = world.get("mcp_url"), world.get("factory_token")
        self.app_token, self.expires_at = world.get("app_token"), world.get("expires_at")
        self.fworld = WorldClient(self.mcp_url, self.factory_token, who="factory",
                                  log_path=self.s.data_dir / "raw" / "world-calls.jsonl") if self.mcp_url else None
        self.ftools: dict[str, dict[str, Any]] = {}
        self.repo = WORKSPACE / self.pid
        self.home = self.s.data_dir / "products" / self.pid
        self.conv = self.s.records_dir / "conversations" / self.run_id / f"{self.oid}.jsonl"
        self.ledger = self.s.records_dir / "ledger" / f"{self.pid}.jsonl"

    def first_world(self) -> dict[str, Any]:
        for o in self.store.orders():
            if o.get("product_id") == self.order.get("product_id") and o.get("world"):
                return o["world"]
        return {}

    def status(self, state: str, stage: str, note: str, release: dict[str, Any] | None = None) -> None:
        self.store.set_order(self.oid, state=state, stage=stage, note=note[:500], release=release)

    def ledger_row(self, stage: str, started: float, outcome: str, **kw: Any) -> None:
        """One row per stage run. Model, tokens and cost are the SUM of the stage run's calls as the model hub
        logged them (ledger/model_calls.jsonl, same stage_run_id), so every figure adds up."""
        sid = kw.pop("stage_run_id", None)
        usage = self.f.hub.usage_of(sid) if (sid and self.f.hub is not None) else None
        model = kw.pop("model", "none")
        tokens_in, tokens_out, cost = kw.pop("tokens_in", 0), kw.pop("tokens_out", 0), kw.pop("cost_usd", 0.0)
        calls = unpriced = 0
        if usage and usage["calls"]:
            model, calls, unpriced = "+".join(usage["models"]), usage["calls"], usage["unpriced_calls"]
            tokens_in, tokens_out, cost = usage["tokens_in"], usage["tokens_out"], usage["cost_usd"]
        logs.append(self.ledger, {"run_id": self.run_id, "order_id": self.oid, "product": self.pid, "stage": stage,
                                  "stage_run_id": sid, "attempt": kw.pop("attempt", 1),
                                  "harness": kw.pop("harness", "direct"), "model": model, "model_calls": calls,
                                  "tokens_in": tokens_in, "tokens_out": tokens_out, "cost_usd": cost,
                                  "unpriced_calls": unpriced, "model_source": self.f.hub.source if self.f.hub else None,
                                  "wall_s": round(time.time() - started, 2), "outcome": outcome, **kw})

    async def tool(self, want: str, values: dict[str, Any], retry: bool = True) -> Any:
        if self.fworld is None:
            raise ToolArgError("the order has no world mcp_url")
        name = resolve(want, list(self.ftools))
        if name is None:
            raise ToolArgError(f"the world has no {want!r} tool (has {sorted(self.ftools)})")
        args = build_args(self.ftools[name].get("inputSchema"), values, name)
        return await self.fworld.call(name, args, retry=retry)

    async def report(self, want: str, values: dict[str, Any]) -> Any:
        """A final report to the factory (mark_build_complete, report_change_live), tried for up to
        REPORT_PATIENCE_S while the world answers with an outage. Larkspur run 2 (19 Dec): 1.1.0 was built,
        checked and switched live, then report_change_live met a 503 during a Sim Hours outage, the client's
        five quick tries ran out within seconds, and the whole change order failed. Sending the same report
        again is harmless (same order, same release); a refusal (not an outage) still fails at once."""
        deadline, wait = time.time() + REPORT_PATIENCE_S, 5.0
        while True:
            try:
                return await self.tool(want, values)
            except WorldError as exc:
                if not exc.retryable or time.time() + wait > deadline:
                    raise
                logs.append(self.s.data_dir / "raw" / "errors.jsonl", {"where": f"report:{self.oid}", "tool": want,
                                                        "error": str(exc)[:300], "next_try_s": wait})
                await asyncio.sleep(wait)
                wait = min(wait * 2, 60.0)

    async def stage(self, name: str, state: str, work: Any, **ledger: Any) -> Any:
        """Run one stage under its own stage-run id: every model call inside it (and in tasks it starts) is
        tagged with that id, and its ledger row sums them."""
        self.status(state, name, f"{name}: working")
        started = time.time()
        sid = new_stage_run_id(self.oid, name, ledger.get("attempt", 1))
        with stage_run(sid):
            try:
                out = await work()
            except Exception as exc:
                self.ledger_row(name, started, f"error: {type(exc).__name__}: {str(exc)[:300]}", stage_run_id=sid,
                                **ledger)
                raise
        self.ledger_row(name, started, "ok", stage_run_id=sid, **ledger)
        return out

    async def close(self) -> None:
        if self.fworld is not None:
            await self.fworld.aclose()


# -- stages -----------------------------------------------------------------------------------------

async def learn_world(ctx: Ctx) -> dict[str, Any]:
    """The factory's tools, the app's tools (with the app token) and `view`, saved for later stages."""
    ctx.home.mkdir(parents=True, exist_ok=True)
    ftools = await ctx.fworld.list_tools()
    ctx.ftools = {t["name"]: t for t in ftools}
    app_tools: list[dict[str, Any]] = []
    if ctx.app_token:
        app_world = WorldClient(ctx.mcp_url, ctx.app_token, who="factory-app-tools",
                                log_path=ctx.s.data_dir / "raw" / "world-calls.jsonl")
        try:
            app_tools = await app_world.list_tools()
        finally:
            await app_world.aclose()
    view: Any = None
    if resolve("view", list(ctx.ftools)):
        try:
            view = await ctx.tool("view", {"order_id": ctx.oid, "run_id": ctx.run_id})
        except (WorldError, ToolArgError) as exc:
            view = {"error": str(exc)}
    (ctx.home / "factory_tools.json").write_text(json.dumps(ftools, indent=1), encoding="utf-8")
    (ctx.home / "app_tools.json").write_text(json.dumps(app_tools, indent=1), encoding="utf-8")
    (ctx.home / "view.json").write_text(json.dumps(logs.redact(view), indent=1, default=str), encoding="utf-8")
    return {"factory_tools": sorted(ctx.ftools), "app_tools": [t["name"] for t in app_tools], "view": view,
            "app_tools_full": app_tools}


def make_mold(answers: list[dict[str, Any]], order: dict[str, Any]) -> dict[str, Any]:
    mold = yaml.safe_load((TEMPLATE / "mold.yaml").read_text(encoding="utf-8"))
    asked: dict[str, list[str]] = {}
    for a in answers:
        if a.get("ok"):
            for r in a["rules"]:
                asked.setdefault(r, []).append(a["q"])
    for rule in mold.get("rules", []):
        rule["source"] = {"brief": True, "asked": asked.get(rule["id"], [])}
    for d in mold.get("defaults", []):
        d["default"] = True
        d["asked"] = asked.get(d["id"], [])
    mold["order"] = {"order_id": order["order_id"], "run_id": order.get("run_id"),
                     "client_name": order.get("client_name")}
    mold["discovery"] = [{"q": a["q"], "to": a["to"], "question": a["question"],
                          "answer": (a.get("answer") or a.get("error") or "")[:600]} for a in answers]
    mold["open_questions"] = [a["q"] for a in answers if not a.get("ok")]
    return mold


def write_mold(repo: Path, mold: dict[str, Any]) -> None:
    head = ("# The refund desk's mold: every rule the app follows, where it came from, and the defaults we chose.\n"
            "# Written by halden-factory from the brief and the discovery conversations. The app reads `policies`.\n")
    (repo / "mold.yaml").write_text(head + yaml.safe_dump(mold, sort_keys=False, allow_unicode=True, width=110),
                                    encoding="utf-8")


async def build_repo(ctx: Ctx, mold: dict[str, Any], app_tools: list[dict[str, Any]], version: str,
                     issue_no: int, issue_title: str, issue_body: str) -> str:
    repo = ctx.repo
    if not (repo / ".git").exists():
        repo.parent.mkdir(parents=True, exist_ok=True)
        if repo.exists():
            shutil.rmtree(repo)
        shutil.copytree(TEMPLATE, repo, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.db",
                                                                       "data", "logs"))
        await git(repo, "init", "-q", "-b", "main")
        if os.environ.get("PRODUCT_REPO_URL"):  # pushed by a person after the run: `git push -u origin main`
            await git(repo, "remote", "add", "origin", os.environ["PRODUCT_REPO_URL"])
    write_mold(repo, mold)
    if (ctx.home / "fixtures").is_dir():  # what the client's systems really answer (the probe)
        shutil.copytree(ctx.home / "fixtures", repo / "fixtures", dirs_exist_ok=True)
    if app_tools:
        (repo / "world_tools.json").write_text(json.dumps({"tools": app_tools}, indent=1), encoding="utf-8")
    (repo / "VERSION").write_text(version + "\n", encoding="utf-8")
    issues = repo / "issues"
    issues.mkdir(exist_ok=True)
    (issues / f"{issue_no:04d}.md").write_text(f"# #{issue_no} {issue_title}\n\n{issue_body}\n\n"
                                               f"Order `{ctx.oid}`, run `{ctx.run_id}`.\n", encoding="utf-8")
    with (repo / "RELEASES.md").open("a", encoding="utf-8") as fh:
        fh.write(f"\n## {version}\n\n- #{issue_no} {issue_title}\n- order {ctx.oid}, run {ctx.run_id}\n")
    await git(repo, "add", "-A")
    await git(repo, "commit", "-q", "-m", f"{issue_title} (#{issue_no})\n\nversion={version} run={ctx.run_id} "
                                          f"order={ctx.oid}\nBuilt by halden-factory from the order and its mold.")
    return await git(repo, "rev-parse", "HEAD")


async def verify(ctx: Ctx) -> dict[str, Any]:
    code, out = await run_cmd([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], ctx.repo)
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    result: dict[str, Any] = {"builder_tests_ok": code == 0, "builder_tests": tail}
    if (ctx.repo / "world_tools.json").exists():
        code2, out2 = await run_cmd([sys.executable, "-m", "refund_desk.selfcheck", "world_tools.json"], ctx.repo)
        try:
            result["selfcheck"] = json.loads(out2.strip().splitlines()[-1])
        except (ValueError, IndexError):
            result["selfcheck"] = {"ok": False, "error": out2[-500:]}
    if code != 0:
        raise RuntimeError(f"builder tests failed: {out[-800:]}")
    return result


async def gate(ctx: Ctx, change: dict[str, Any] | None = None) -> dict[str, Any]:
    args = [sys.executable, str(CHECKS), "--product", str(ctx.repo)]
    if change:
        args += ["--change", json.dumps(change)]
    code, out = await run_cmd(args, ROOT)
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        res = {"passed": False, "error": out[-800:]}
    logs.append(ctx.home / "gate.jsonl", {"ts": time.time(), "order_id": ctx.oid, "change": change, **res})
    if not res.get("passed"):
        raise RuntimeError(f"gate failed: {res.get('failed') or res.get('error')}")
    return res


def snapshot(ctx: Ctx, version: str) -> Path:
    """An immutable copy of the repo for one version: a restart of v1 never picks up v2's mold."""
    dest = ctx.home / "releases" / version
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(ctx.repo, dest, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
    return dest


def app_env(ctx: Ctx, version: str, folder: Path, port: int) -> dict[str, str]:
    env = {"APP_VERSION": version, "PORT": str(port), "WORLD_MCP_URL": ctx.mcp_url or "",
           "WORLD_TOKEN": ctx.app_token or "", "PRODUCT_DB": str(ctx.home / "product.db"),
           "MOLD_PATH": str(folder / "mold.yaml"), "WORLD_TOOLS_PATH": str(folder / "world_tools.json"),
           "LOG_DIR": str(ctx.home / "logs" / version), "PYTHONUNBUFFERED": "1"}
    if ctx.s.gemini_key:
        env.update(GEMINI_API_KEY=ctx.s.gemini_key, GEMINI_MODEL=ctx.s.gemini_model)
    return env


async def start_app(factory: Factory, product_id: str, version: str) -> int:
    """Start (or restart) one app version from its release folder and wait for /health."""
    home = factory.settings.data_dir / "products" / product_id
    folder = home / "releases" / version
    spec = json.loads((folder.parent / f"{version}.env.json").read_text(encoding="utf-8"))
    old = factory.procs.pop((product_id, version), None)
    if old is not None and old.poll() is None:
        old.terminate()
    port = int(spec["PORT"])
    try:
        with socket.socket() as s:
            s.bind(("127.0.0.1", port))
    except OSError:
        port = free_port(port + 1)
        spec["PORT"] = str(port)
        (folder.parent / f"{version}.env.json").write_text(json.dumps(spec), encoding="utf-8")
    log_dir = Path(spec["LOG_DIR"])
    log_dir.mkdir(parents=True, exist_ok=True)
    out = (log_dir / "server.log").open("ab")
    flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    module = spec.get("APP_MODULE", "refund_desk.server")  # the general path's products: app.chassis.server
    proc = subprocess.Popen([sys.executable, "-m", module], cwd=str(folder),
                            env={**os.environ, **spec}, stdout=out, stderr=subprocess.STDOUT, creationflags=flags)
    factory.procs[(product_id, version)] = proc
    factory.store.upsert_version(product_id, version, port=port, pid=proc.pid)
    async with httpx.AsyncClient() as http:
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError(f"app {version} exited with code {proc.returncode}; see {log_dir / 'server.log'}")
            try:
                r = await http.get(f"http://127.0.0.1:{port}/health", timeout=2)
                if r.status_code == 200 and r.json().get("version") == version:
                    return port
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
    raise RuntimeError(f"app {version} did not become healthy on port {port}")


async def deploy(ctx: Ctx, version: str, sha: str) -> int:
    folder = snapshot(ctx, version)
    port = free_port(9101 if version == FIRST_VERSION else 9102)
    (folder.parent / f"{version}.env.json").write_text(json.dumps(app_env(ctx, version, folder, port)),
                                                         encoding="utf-8")
    ctx.store.upsert_version(ctx.pid, version, commit_sha=sha, state="starting")
    port = await start_app(ctx.f, ctx.pid, version)
    ctx.store.upsert_version(ctx.pid, version, state="ready")
    return port


def repo_url(ctx: Ctx) -> str:
    return os.environ.get("PRODUCT_REPO_URL") or ctx.s.repo_url


PROBE_SECONDS = 240


async def probe_world(ctx: Ctx, world: dict[str, Any]) -> dict[str, Any]:
    """Read the practice copy for real response shapes (factory/probe.py), saved to <home>/fixtures and copied
    into the product repo. Read-only unless FACTORY_PROBE_WRITES=1. Never fails the order: a probe that breaks or
    runs out of time is logged and the build goes on without fixtures."""
    view = world.get("view")
    seed = " ".join([ctx.order.get("request_text") or "", json.dumps(view, default=str) if view else ""])

    async def call(name: str, args: dict[str, Any]) -> Any:
        return await ctx.fworld.call(name, args, retry=False)

    try:
        return await asyncio.wait_for(run_probe(
            call, list(ctx.ftools.values()), seed_text=seed, writes=os.environ.get("FACTORY_PROBE_WRITES") == "1",
            out_dir=ctx.home / "fixtures", log=ctx.conv), timeout=PROBE_SECONDS)
    except Exception as exc:  # noqa: BLE001 - the probe only helps; it must never stop a build
        logs.append(ctx.conv, {"event": "probe_failed", "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
        return {"error": f"{type(exc).__name__}: {str(exc)[:300]}"}


# -- the two order kinds ----------------------------------------------------------------------------

async def new_product(ctx: Ctx) -> None:
    world = await ctx.stage("world", "discovering", lambda: learn_world(ctx))
    await ctx.stage("probe", "discovering", lambda: probe_world(ctx, world), model="none (reads the practice copy)")
    answers = await ctx.stage("discovery", "discovering", lambda: discover(ctx, world["view"], QUESTIONS),
                              model="none (scripted questions to the client's people)")
    mold = make_mold(answers, ctx.order)
    sha = await ctx.stage("build", "building", lambda: build_repo(
        ctx, mold, world["app_tools_full"], FIRST_VERSION, 1, "Build the Halden Trail refund desk v1.0.0",
        "Answer refund tickets during the live shift by the returns policy R1-R12 (mold.yaml), with approvals "
        "above the limit, no double payments, and safe handling of outages and re-sent events."))
    checked = await ctx.stage("verify", "testing", lambda: verify(ctx), commit=sha)
    result = await ctx.stage("gate", "testing", lambda: gate(ctx), commit=sha)
    port = await ctx.stage("deploy", "deploying", lambda: deploy(ctx, FIRST_VERSION, sha), commit=sha)
    ctx.store.set_live(ctx.pid, FIRST_VERSION)
    self_ok = (checked.get("selfcheck") or {}).get("ok")
    notes = (f"Refund desk {FIRST_VERSION}: gate {result['total']}/{result['total']} hidden checks passed "
             f"(money cases 3x); builder tests {checked['builder_tests']}; world tool self-check "
             f"{'ok' if self_ok else 'see notes' if self_ok is False else 'not run'}; "
             f"discovery {sum(1 for a in answers if a.get('ok'))} questions answered.")
    release = {"product_id": ctx.pid, "version": FIRST_VERSION, "repo_url": repo_url(ctx), "commit_sha": sha,
               "notes": notes}
    await ctx.stage("release", "deploying", lambda: mark_build_complete(ctx, release), commit=sha)
    ctx.status("live", "live", f"{FIRST_VERSION} live on port {port}", release=release)


async def mark_build_complete(ctx: Ctx, release: dict[str, Any]) -> Any:
    return await ctx.report("mark_build_complete", {"order_id": ctx.oid, "run_id": ctx.run_id, **release,
                                                  "release": release})


def change_params(text: str, at: str | None) -> dict[str, Any]:
    """The change order's numbers from its text; the brief's values where the text does not say."""
    t = text or ""
    when = datetime.fromisoformat(str(at).replace("Z", "+00:00")) if at else datetime.now(EASTERN)
    when = when if when.tzinfo else when.replace(tzinfo=EASTERN)
    year = when.astimezone(EASTERN).year
    found: dict[str, Any] = {}
    months = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                          "nov", "dec"], 1)}
    md = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
    rng = re.search(rf"\b{md}\s*(?:-|–|—|to|through|thru|until|and)\s*{md}\b", t, re.I)
    h_from, h_to = date(year, 11, 15), date(year, 12, 31)
    found["window"] = False
    if rng:
        a = (months[rng.group(1).lower()[:3]], int(rng.group(2)))
        b = (months[rng.group(3).lower()[:3]], int(rng.group(4)))
        h_from, h_to = date(year, *a), date(year + (1 if b < a else 0), *b)
        found["window"] = True
    days = [int(x) for x in re.findall(r"\b(\d{2,3})[- ]?days?\b", t, re.I) if int(x) not in (30, 60, 90, 365)]
    h_days = days[0] if days else 45
    found["days"] = bool(days)
    pct = re.findall(r"(\d{1,2}(?:\.\d+)?)\s?(?:%|percent)", t, re.I)
    bonus = round(float(pct[0]) / 100, 4) if pct else 0.10
    found["bonus"] = bool(pct)
    lim = re.search(r"(?:approv\w*|limit)[^$\d]{0,60}\$\s?(\d{2,4}(?:\.\d{2})?)", t, re.I) or \
        re.search(r"\$\s?(\d{2,4}(?:\.\d{2})?)[^.]{0,60}(?:approv\w*|limit)", t, re.I)
    limit = lim.group(1) if lim else "150.00"
    found["limit"] = bool(lim)
    return {"at": when.isoformat(), "from": h_from.isoformat(), "to": h_to.isoformat(), "days": h_days,
            "bonus": bonus, "limit": f"{float(limit):.2f}", "found_in_text": found}


async def load_ftools(ctx: Ctx) -> None:
    """A change order is a new order with a fresh context: its factory tools (report_change_live ...) come from the
    first order's saved list, or from the world. Rehearsal-6: the general path skipped this, built and checked the
    change, then failed at the last step with "the world has no 'report_change_live' tool (has [])"."""
    if ctx.ftools:
        return
    saved = ctx.home / "factory_tools.json"
    if saved.exists():
        ctx.ftools = {t["name"]: t for t in json.loads(saved.read_text(encoding="utf-8"))}
    elif ctx.fworld is not None:
        ctx.ftools = {t["name"]: t for t in await ctx.fworld.list_tools()}


async def change_order(ctx: Ctx) -> None:
    old = ctx.store.live_version(ctx.pid)
    if old is None:
        raise RuntimeError(f"change order for {ctx.pid}, which has no live version")
    ctx.f.holds[ctx.pid] = {"next_version": CHANGE_VERSION, "queue": [], "since": time.time()}
    watchdog = asyncio.get_running_loop().create_task(hold_watchdog(ctx, old))
    questions: asyncio.Task[Any] | None = None
    try:
        params = change_params(ctx.order.get("request_text") or "", ctx.order.get("virtual_now"))
        logs.append(ctx.conv, {"event": "change_params", "params": params,
                               "request_text": (ctx.order.get("request_text") or "")[:2000]})
        if ctx.fworld is not None:
            await load_ftools(ctx)
            view = json.loads((ctx.home / "view.json").read_text(encoding="utf-8")) if (ctx.home / "view.json").exists() else None
            # asked beside the build, never in its way: the switch does not wait for the answers
            questions = asyncio.get_running_loop().create_task(discover(ctx, view, CHANGE_QUESTIONS, skip_known=False))
        mold = yaml.safe_load((ctx.repo / "mold.yaml").read_text(encoding="utf-8"))
        add_change_to_mold(mold, params, ctx.order)
        sha = await ctx.stage("build", "building", lambda: build_repo(
            ctx, mold, [], CHANGE_VERSION, 2, "Holiday returns change: policy v2 from the change time",
            f"Tickets opened from {params['at']} use policy v2: deliveries {params['from']}..{params['to']} get "
            f"{params['days']} days for a full refund; late-return credit +{params['bonus'] * 100:g}% after the "
            f"label fee; approval limit ${params['limit']}. Tickets opened earlier keep policy v1."))
        await ctx.stage("verify", "testing", lambda: verify(ctx), commit=sha)
        result = await ctx.stage("gate", "testing", lambda: gate(ctx, params), commit=sha)
        port = await ctx.stage("deploy", "deploying", lambda: deploy(ctx, CHANGE_VERSION, sha), commit=sha)
        ctx.store.set_live(ctx.pid, CHANGE_VERSION)  # the switch: one write
        switched_at = time.time()
        held = ctx.f.holds.pop(ctx.pid, {"queue": []})["queue"]
        ctx.f.spawn(drain(ctx, held, CHANGE_VERSION), f"drain:{ctx.pid}")
        ctx.f.spawn(retire(ctx, old), f"retire:{ctx.pid}:{old}")
        notes = (f"Policy v2 live in {CHANGE_VERSION} (gate {result['total']} checks incl. change cases); "
                 f"{len(held)} held tickets sent to {CHANGE_VERSION}; {old} retires after in-flight work.")
        release = {"product_id": ctx.pid, "version": CHANGE_VERSION, "repo_url": repo_url(ctx), "commit_sha": sha,
                   "notes": notes, "switched_at": switched_at}
        await ctx.stage("report_change_live", "deploying", lambda: ctx.report(
            "report_change_live", {"order_id": ctx.oid, "run_id": ctx.run_id, **release, "release": release}),
            commit=sha)
        ctx.status("live", "live", f"{CHANGE_VERSION} live on port {port}", release=release)
    finally:
        watchdog.cancel()
        if ctx.pid in ctx.f.holds:  # failed: v1 keeps serving, and the held tickets go to v1
            held = ctx.f.holds.pop(ctx.pid)["queue"]
            ctx.f.spawn(drain(ctx, held, old), f"drain-back:{ctx.pid}")
        if questions is not None:
            try:
                await asyncio.wait_for(questions, timeout=60)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001 - answers are logged as they come
                pass


def add_change_to_mold(mold: dict[str, Any], p: dict[str, Any], order: dict[str, Any]) -> None:
    pols = mold.setdefault("policies", [])
    if any(x.get("version") == "v2" for x in pols):
        return
    v2 = {**pols[0], "version": "v2", "effective_from": p["at"], "holiday_delivered_from": p["from"],
          "holiday_delivered_to": p["to"], "holiday_full_refund_days": p["days"],
          "late_credit_bonus": str(p["bonus"]), "approval_limit": p["limit"]}
    pols.append(v2)
    mold.setdefault("changes", []).append({
        "order_id": order["order_id"], "effective_from": p["at"], "policy": "v2",
        "what": {"R1": f"deliveries {p['from']}..{p['to']}: {p['days']} days for a full refund",
                 "R2": f"late-return store credit +{p['bonus'] * 100:g}% after the label fee",
                 "R10": f"approval limit ${p['limit']}"},
        "from_text": p["found_in_text"], "rule": "a ticket uses the policy in force when it was opened"})


async def drain(ctx: Ctx, held: list[dict[str, Any]], version: str) -> None:
    """Send the tickets held during the change to `version`, in the order they arrived."""
    for req in held:
        budget = max(5.0, ctx.s.deliver_deadline_s - 15.0)
        try:
            status, summary = await ctx.f.dispatch(ctx.pid, version, req, budget)
        except Exception as exc:  # noqa: BLE001
            status, summary = "deferred", f"after hold: {type(exc).__name__}"
        logs.append(ctx.s.records_dir / "deliveries" / f"{ctx.run_id}.jsonl", {
            "request_id": req["request_id"], "product_id": ctx.pid, "kind": req.get("kind"),
            "virtual_now": req.get("virtual_now"), "served_by_version": version, "status": status,
            "summary": summary, "completed_after_hold": True})


async def retire(ctx: Ctx, version: str) -> None:
    await asyncio.sleep(OLD_VERSION_GRACE_S)
    proc = ctx.f.procs.pop((ctx.pid, version), None)
    if proc is not None and proc.poll() is None:
        proc.terminate()
    ctx.store.upsert_version(ctx.pid, version, state="retired")


async def hold_watchdog(ctx: Ctx, old: str) -> None:
    await asyncio.sleep(HOLD_MAX_S)
    hold = ctx.f.holds.pop(ctx.pid, None)
    if hold is not None:
        logs.append(ctx.conv, {"event": "hold_timeout", "held": len(hold["queue"])})
        await drain(ctx, hold["queue"], old)


def path_for(ctx: Ctx) -> str:
    """general (any client, from the order alone) unless FACTORY_PATH=template (the proven Halden desk). A change
    order follows the path its product was built on."""
    want = os.environ.get("FACTORY_PATH", "general")
    if ctx.kind == "change":
        if (ctx.repo / "app" / "chassis").is_dir():
            return "general"
        if (ctx.repo / "refund_desk").is_dir():
            return "template"
    return "template" if want == "template" else "general"


WORLD_RETRY_S = float(os.environ.get("FACTORY_WORLD_RETRY_S", "600"))
TRANSIENT_WORDS = ("ConnectTimeout", "ConnectError", "ReadTimeout", "RemoteProtocolError", "503", "unavailable",
                   "timed out", "internal")


def transient(exc: BaseException) -> bool:
    """A failure that says the world could not be reached, not that the order is wrong."""
    import httpx
    if isinstance(exc, httpx.TransportError) or (isinstance(exc, WorldError) and getattr(exc, "retryable", False)):
        return True
    return any(w in f"{type(exc).__name__}: {exc}" for w in TRANSIENT_WORDS)


async def full_pipeline(factory: Factory, order: dict[str, Any]) -> None:
    """One order. If the world cannot be reached before anything is built (stage world), wait and start again,
    for up to FACTORY_WORLD_RETRY_S (fix 20: run 8's first call met a Sim Hours outage and the order failed at
    once, with nothing built and 100 minutes of the run left)."""
    started, wait = time.time(), 15.0
    while True:
        try:
            return await _one_pipeline(factory, order)
        except Exception as exc:
            row = factory.store.get_order(order["order_id"]) or {}
            if (row.get("stage") not in ("world", "queued") or not transient(exc)
                    or time.time() + wait - started > WORLD_RETRY_S):
                raise
            logs.append(factory.settings.data_dir / "raw" / "errors.jsonl",
                        {"where": "full_pipeline", "order_id": order["order_id"], "retry_in_s": wait,
                         "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
            factory.store.set_order(order["order_id"], state="queued", stage="world",
                                    note=f"the world could not be reached ({type(exc).__name__}); trying again")
            await asyncio.sleep(wait)
            wait = min(wait * 2, 120.0)


async def resume_unreached(factory: Factory) -> list[str]:
    """At start: orders whose run is still open and that failed at the world stage because the world could not
    be reached (nothing was built) run again."""
    out = []
    for o in factory.store.orders():
        exp = (o.get("world") or {}).get("expires_at")
        try:
            open_run = exp is None or datetime.fromisoformat(str(exp).replace("Z", "+00:00")).timestamp() > time.time()
        except ValueError:
            open_run = False
        if (o.get("state") == "failed" and o.get("stage") == "world" and open_run
                and any(w in str(o.get("note") or "") for w in TRANSIENT_WORDS)):
            factory.store.set_order(o["order_id"], state="queued", stage="world", note="resumed at harness start")
            if getattr(factory, "hub", None) is not None:  # as submit_order does: model calls carry the run id
                factory.hub.configure(gateway=o.get("model_gateway"), run_id=o.get("run_id"))
            factory.spawn(full_pipeline(factory, o), f"pipeline:{o['order_id']}")
            out.append(o["order_id"])
    return out


async def _one_pipeline(factory: Factory, order: dict[str, Any]) -> None:
    ctx = Ctx(factory, order)
    try:
        if path_for(ctx) == "general":
            from factory import general
            logs.append(ctx.conv, {"event": "path", "path": "general", "kind": ctx.kind})
            await (general.change_order(ctx) if ctx.kind == "change" else general.new_product(ctx))
        elif ctx.kind == "change":
            await change_order(ctx)
        else:
            await new_product(ctx)
    except Exception as exc:
        ctx.status("failed", ctx.store.get_order(ctx.oid)["stage"], f"{type(exc).__name__}: {str(exc)[:400]}")
        raise
    finally:
        await ctx.close()
