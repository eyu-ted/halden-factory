"""The builder: our own coding-agent loop. It writes the product's business code from the mold, inside a jail.

    scaffold  (harness code)  the repo: the chassis (read-only), the mold, the world's tools, the probe's fixtures,
                              app/product.py (constants from the mold and the tools) and tests/test_contract.py
    analyse   (model)         mold -> build plan: the facts' types, the reading fields, issues by rule group
    render    (harness code)  app/types.py and app/reading.py from the plan
    implement (model)         one issue at a time: app/facts.py, app/rules.py, app/replies.py and their tests;
                              after each issue its tests run, and up to 2 repair rounds fix what fails
    verify    (harness code)  every test in the repo, with no secrets in the environment
    repair    (model)         up to 3 rounds over the whole module, from the test output

Each issue is one commit naming its issue, run, order and stage. Each step writes one ledger row (model, tokens,
cost, time, outcome, commit). Every file the builder reads or writes goes through the jail and is logged: it can
write only .py files under app/ and tests/ of the product repo, never the chassis, the glue or the contract test,
and it can read nothing outside the repo. The examiner's checks live outside, so the builder never sees them.
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from factory import builder_prompts as P
from factory import chassis_kit, logs
from factory.models import ModelError, ModelHub, new_stage_run_id, stage_run

MAX_ISSUE_REPAIRS = 2
MAX_FINAL_REPAIRS = 3
TEST_TIMEOUT_S = 300
CODE_TOKENS = 16000
READ_ONLY = ("app/chassis/", "app/product.py", "tests/test_contract.py")
WRITABLE = ("app/", "tests/")
GIT_ID = ["-c", "user.name=halden-factory", "-c", "user.email=factory@halden-factory.invalid"]
SAFE_ENV = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "PATHEXT",
            "COMSPEC", "LANG", "LC_ALL", "PYTHONIOENCODING", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")


class JailError(Exception):
    """The builder asked for a path it may not touch."""


# -- the jail -----------------------------------------------------------------------------------------

class Jail:
    """The only way the builder touches files: inside the product repo, logged, chassis and glue read-only."""

    def __init__(self, repo: Path, log_path: Path) -> None:
        self.repo, self.log_path = Path(repo).resolve(), Path(log_path)

    def _log(self, tool: str, path: str, ok: bool, **kw: Any) -> None:
        logs.append(self.log_path, {"tool": tool, "path": path, "ok": ok, **kw})

    def rel(self, path: str) -> str:
        p = str(path).replace("\\", "/").strip()
        while p.startswith("./"):
            p = p[2:]
        if not p or p.startswith("/") or re.match(r"^[A-Za-z]:", p) or ".." in p.split("/") or p.startswith(".git"):
            raise JailError(f"{path!r} is outside the product repo")
        full = (self.repo / p).resolve()
        if self.repo not in full.parents and full != self.repo:
            raise JailError(f"{path!r} is outside the product repo")
        return p

    def list(self, folder: str = ".") -> list[str]:
        base = self.repo if folder in (".", "") else self.repo / self.rel(folder)
        out = sorted(str(p.relative_to(self.repo)).replace("\\", "/") for p in base.rglob("*")
                     if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts
                     and ".pytest_cache" not in p.parts)
        self._log("list", folder, True, files=len(out))
        return out

    def read(self, path: str) -> str:
        try:
            p = self.rel(path)
        except JailError as exc:
            self._log("read", str(path), False, why=str(exc))
            raise
        text = (self.repo / p).read_text(encoding="utf-8") if (self.repo / p).is_file() else ""
        self._log("read", p, True, bytes=len(text))
        return text

    def write(self, path: str, content: str) -> None:
        try:
            p = self.rel(path)
            if not p.endswith(".py"):
                raise JailError(f"{p}: the builder writes only .py files")
            if p.startswith(READ_ONLY):
                raise JailError(f"{p} is harness code (read-only)")
            if not p.startswith(WRITABLE):
                raise JailError(f"{p}: the builder writes only under app/ and tests/")
        except JailError as exc:
            self._log("write", str(path), False, why=str(exc))
            raise
        (self.repo / p).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / p).write_text(content, encoding="utf-8")
        self._log("write", p, True, bytes=len(content))

    async def run_tests(self, paths: list[str] | None = None) -> tuple[bool, str]:
        """pytest in the repo, with no secrets in the environment (only what Python needs to run)."""
        env = {k: os.environ[k] for k in SAFE_ENV if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", *(paths or [])]

        def go() -> tuple[int, str]:
            try:
                p = subprocess.run(args, cwd=str(self.repo), capture_output=True, text=True, timeout=TEST_TIMEOUT_S,
                                   env=env, encoding="utf-8", errors="replace")
                return p.returncode, (p.stdout or "") + (p.stderr or "")
            except subprocess.TimeoutExpired as exc:
                return 1, f"the tests did not finish within {TEST_TIMEOUT_S} s: {str(exc.stdout or '')[-2000:]}"
        code, out = await asyncio.to_thread(go)
        missing = self.undefined()
        if missing:  # run 5: a job used WorldError without importing it; no test reached it, the gate crashed on it
            code = code or 1
            out = ("UNDEFINED NAMES (each one raises NameError when that line runs; import or define it):\n"
                   + "\n".join(f"{m}" for m in missing) + "\n\n" + out)
        self._log("run_tests", " ".join(paths or ["(all)"]), code == 0, summary=summary_line(out))
        return code == 0, out

    def undefined(self) -> list[str]:
        """Names the module's own code (app/, not the chassis) uses but never binds anywhere in that file."""
        out = []
        for path in self.list("app"):
            if not path.endswith(".py") or path.startswith(READ_ONLY):
                continue
            try:
                src = (self.repo / path).read_text(encoding="utf-8")
            except OSError:
                continue
            out += [f"{path}:{line}: name '{name}' is not defined" for name, line in undefined_names(src)]
        return out


def undefined_names(src: str) -> list[tuple[str, int]]:
    """(name, line) for each name a file loads but binds nowhere in the file and Python does not provide.

    Deliberately loose (one set of bound names for the whole file, not per scope), so it never flags working code;
    type annotations are skipped (with postponed annotations they are never evaluated). A file that does not parse
    is left to pytest, which reports the SyntaxError itself."""
    import builtins
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    bound = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__", "__path__", "__builtins__"}
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
            if not isinstance(node, ast.ClassDef):
                a = node.args
                for arg in a.posonlyargs + a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]:
                    bound.add(arg.arg)
                    if arg.annotation is not None:
                        skip |= {id(n) for n in ast.walk(arg.annotation)}
                if node.returns is not None:
                    skip |= {id(n) for n in ast.walk(node.returns)}
        elif isinstance(node, ast.Lambda):
            a = node.args
            bound |= {arg.arg for arg in a.posonlyargs + a.args + a.kwonlyargs + [x for x in (a.vararg, a.kwarg) if x]}
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for al in node.names:
                if al.name == "*":
                    return []  # a star import can bind anything
                bound.add(al.asname or al.name.split(".")[0])
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            bound.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            bound.add(node.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            bound |= set(node.names)
        elif isinstance(node, ast.AnnAssign):
            skip |= {id(n) for n in ast.walk(node.annotation)}
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            bound.add(node.rest)
    seen: dict[str, int] = {}
    for node in ast.walk(tree):
        if (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id not in bound
                and id(node) not in skip and node.id not in seen):
            seen[node.id] = node.lineno
    return sorted(seen.items(), key=lambda x: x[1])


def norm_path(path: str) -> str:
    """'app/ facts.py' -> 'app/facts.py' (models put spaces in paths)."""
    return re.sub(r"\s*/\s*", "/", str(path).strip().strip("`")).replace(" ", "")


def jobs_of(mold: dict[str, Any]) -> list[str]:
    """The names of the mold's scheduled jobs (each arrives as a delivery of kind schedule.<name>)."""
    return [str(j.get("name")).strip() for j in mold.get("scheduled_jobs") or [] if str(j.get("name") or "").strip()]


def plan_gaps(plan: dict[str, Any], mold: dict[str, Any]) -> list[str]:
    """What the harness checks in a plan: every rule has its inputs, every field named there is defined, and every
    scheduled job is in an issue."""
    gaps = []
    issues_text = json.dumps(plan.get("issues") or []).lower()
    for name in jobs_of(mold):
        if name.lower() not in issues_text and f"job:{name}".lower() not in issues_text:
            gaps.append(f"scheduled job {name!r} (delivery kind schedule.{name}) is in no issue: put it in the last "
                        "rule issue, handled by on_schedule in app/rules.py, with a test")
    fields = {str(f.get("name")) for f in plan.get("reading_fields") or []}
    facts = {str(f.get("name")) for t in plan.get("types") or [] for f in t.get("fields") or []}
    inputs = {str(r.get("rule")): r for r in plan.get("rule_inputs") or []}
    for rid in [str(r.get("id")) for r in mold.get("rules") or []]:
        if rid not in inputs:
            gaps.append(f"rule {rid} has no entry in rule_inputs")
    for rid, r in inputs.items():
        for name in r.get("reading") or []:
            if str(name).split(".")[0] not in fields:
                gaps.append(f"{rid} needs reading field {name!r}, which reading_fields does not define")
        for name in r.get("facts") or []:
            last = str(name).split(".")[-1]
            if last not in facts:
                gaps.append(f"{rid} needs facts field {name!r}, which no type defines")
    return gaps


def summary_line(out: str) -> str:
    lines = [ln for ln in out.strip().splitlines() if re.search(r"\b(passed|failed|error|no tests ran)\b", ln)]
    return (lines[-1] if lines else out.strip().splitlines()[-1] if out.strip() else "")[:200]


# -- reading the model's files ------------------------------------------------------------------------

FILE_RX = re.compile(r"^=== FILE: *(.+?) *===[^\n]*\n(.*?)\n=== END FILE ===", re.S | re.M)


def parse_files(text: str) -> tuple[dict[str, str], list[str]]:
    """{path: content} from the model's answer, and the paths that were cut off (no END line)."""
    files: dict[str, str] = {}
    for m in FILE_RX.finditer(text):
        body = m.group(2)
        fence = re.match(r"^\s*```[a-zA-Z]*\n(.*?)\n?```\s*$", body, re.S)
        files[norm_path(m.group(1))] = (fence.group(1) if fence else body).rstrip() + "\n"
    opened = re.findall(r"^=== FILE: *(.+?) *===", text, re.M)
    cut = [norm_path(p) for p in opened if norm_path(p) not in files]
    if cut and cut[-1].endswith(".py"):  # the last block may just lack its END line (Haiku, make-6): if what
        last = list(re.finditer(r"^=== FILE: *(.+?) *===[ \t]*\n", text, re.M))[-1]  # follows is whole Python, keep it
        body = text[last.end():].rstrip()
        fence = re.match(r"^\s*```[a-zA-Z]*\n(.*?)\n?```\s*$", body, re.S)
        body = (fence.group(1) if fence else body).rstrip() + "\n"
        try:
            ast.parse(body)
        except SyntaxError:
            pass
        else:
            files[cut.pop()] = body
    return files, cut


# -- what the harness knows for certain: constants from the mold and the tools --------------------------

STATUS_WORDS = {
    "done": ["solved", "resolved", "closed", "done", "completed", "complete"],
    "waiting": ["waiting_on_customer", "waiting", "pending_customer", "awaiting_customer", "pending", "on_hold"],
    "person": ["with_person", "escalated", "handoff", "needs_human", "assigned", "human", "escalate"],
}


def tool_list(tools: Any) -> list[dict[str, Any]]:
    if isinstance(tools, dict):
        tools = tools.get("tools", list(tools.values()))
    return [t for t in tools or [] if isinstance(t, dict) and t.get("name")]


def props_of(tool: dict[str, Any]) -> dict[str, Any]:
    return (tool.get("inputSchema") or {}).get("properties") or {}


def writes(tool: dict[str, Any]) -> bool:
    return any("idempotency" in k.lower() for k in props_of(tool))


def tool_roles(tools: list[dict[str, Any]]) -> dict[str, str]:
    """reply / note / status / approval: the write tools for each, by name (and description)."""
    roles: dict[str, str] = {}
    w = [t for t in tools if writes(t)]

    def first(rx: str, also: str | None = None) -> str | None:
        for t in w:
            if re.search(rx, t["name"], re.I) and (also is None or re.search(also, t["name"] + " " +
                                                                              str(t.get("description", "")), re.I)):
                return t["name"]
        return None
    for role, rx, also in (("reply", r"reply|respond", None), ("note", r"note|comment|internal", None),
                           ("status", r"status|state", None), ("approval", r"approv", r"request|ask|create|submit")):
        name = first(rx, also)
        if name:
            roles[role] = name
    return roles


def status_words(tools: list[dict[str, Any]], status_tool: str | None) -> dict[str, str]:
    tool = next((t for t in tools if t["name"] == status_tool), None)
    if tool is None:
        return {}
    prop = next((v for k, v in props_of(tool).items() if k.lower() in ("status", "state", "new_status")), {}) or {}
    offered = [str(e) for e in prop.get("enum") or []] or \
        re.findall(r"[a-z][a-z_]+", f"{tool.get('description', '')} {prop.get('description', '')}".lower())
    out = {}
    for which, words in STATUS_WORDS.items():
        found = next((w for w in words if w in offered), None)
        if found:
            out[which] = found
    return out


def kinds_of(mold: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(request kinds, event kinds) from the mold's request_kinds."""
    req, ev = [], []
    for k in mold.get("request_kinds") or []:
        kind = str(k.get("kind") or "").strip()
        if not kind or kind.startswith("schedule.") or kind == "approval.decided":
            continue
        if not re.fullmatch(r"[a-z0-9_]+(\.[a-z0-9_]+)+", kind):  # deliveries are dotted names; a model once
            continue  # listed "change order (submit_order)", the factory's own order, as a request kind
        (ev if re.search(r"\.(settled|updated|completed|failed|paid)$", kind) else req).append(kind)
    return req, ev


@dataclass
class Derived:
    request_kinds: list[str]
    event_kinds: list[str]
    subject_arg: str
    tools: dict[str, str]
    status: dict[str, str]
    approval_channel: str | None
    domain: str
    channels: list[str] = field(default_factory=list)

    def product_py(self) -> str:
        return GLUE.format(request_kinds=repr(set(self.request_kinds)), event_kinds=repr(set(self.event_kinds)),
                           subject_arg=repr(self.subject_arg), tools=json.dumps(self.tools, indent=4).replace("\n", "\n"),
                           status=json.dumps(self.status), channel=repr(self.approval_channel),
                           channels=repr(list(self.channels)))


# A team chat channel someone named ("in #accounts"); a letter first, so "#12" (an order) and "C#" are not channels.
_NAMED_CHANNEL = re.compile(r"(?<![\w&/])#([A-Za-z][\w.-]{0,60})")
_CHANNEL_NAME = re.compile(r"^#?[A-Za-z0-9][\w.-]{0,79}$")


def channels_named(mold: dict[str, Any]) -> list[str]:
    """The team chat channels the client's people named anywhere in the mold, in order of first mention. Never
    invented: Larkspur run 2's builder made up "team" and the world refused all 783 of its posts."""
    out: list[str] = []
    for m in _NAMED_CHANNEL.finditer(json.dumps(mold, ensure_ascii=False, default=str)):
        name = m.group(1).rstrip(".-")
        if name.lower() not in {o.lower() for o in out}:
            out.append(name)
    return out


def approval_channel_of(mold: dict[str, Any], tools: list[dict[str, Any]], named: list[str]) -> str | None:
    """The approval channel: the mold's value when it is a channel name (not a tool name, not a sentence such as
    run 2's "teamchat_request_approval; the decision arrives as a webhook"); else a channel named in the money
    section; else one named next to an approval; else None (the chassis then tries the named channels)."""
    money = mold.get("money") or {}
    said = str(money.get("approval_channel") or "").strip()
    tool_names = {str(t.get("name") or "").lower() for t in tools}
    if _CHANNEL_NAME.match(said) and said.lstrip("#").lower() not in tool_names:
        return said.lstrip("#")
    for text in (said, json.dumps(money, ensure_ascii=False, default=str)):
        m = _NAMED_CHANNEL.search(text)
        if m:
            return m.group(1).rstrip(".-")
    blob = json.dumps(mold, ensure_ascii=False, default=str)
    for m in _NAMED_CHANNEL.finditer(blob):
        if re.search(r"approv", blob[max(0, m.start() - 160):m.end() + 160], re.I):
            return m.group(1).rstrip(".-")
    return None


def derive(mold: dict[str, Any], tools: list[dict[str, Any]], subject_arg: str | None = None) -> Derived:
    req, ev = kinds_of(mold)
    roles = tool_roles(tools)
    all_args = {k for t in tools for k in props_of(t)}
    if not subject_arg or subject_arg not in all_args:
        payload = next((p for k in mold.get("request_kinds") or [] if k.get("kind") in req
                        for p in k.get("payload") or [] if str(p).endswith("_id") and p in all_args), None)
        subject_arg = payload or subject_arg or "ticket_id"
    named = channels_named(mold)
    channel = approval_channel_of(mold, tools, named)
    return Derived(req or ["ticket.created"], ev, subject_arg, roles, status_words(tools, roles.get("status")),
                   channel, str((mold.get("product") or {}).get("name") or "a customer service desk"), named)


GLUE = '''"""The product module the chassis runs (app/chassis/CHASSIS.md). Written by the harness, not the builder: the
constants come from the mold and the world's tools; the logic is the builder's (facts.py, rules.py, replies.py)
and reading.py."""

import importlib as _importlib
import pkgutil as _pkgutil
from pathlib import Path as _Path

from app import facts as _facts
from app import reading as _reading
from app import rules as _rules

REQUEST_KINDS = {request_kinds}
EVENT_KINDS = {event_kinds}
SUBJECT_ARG = {subject_arg}
TOOLS = {tools}
STATUS = {{**{{"done": "solved", "waiting": "waiting_on_customer", "person": "with_person"}}, **{status}}}
APPROVAL_CHANNEL = {channel}
CHANNELS = {channels}  # the team chat channels the client's people named; the chassis tries them on channel_unknown

FIELDS, SAFETY, DOMAIN = _reading.FIELDS, _reading.SAFETY, _reading.DOMAIN
keyword_reading = _reading.keyword_reading

# A hook the builder wrote in a module of its own (app/events.py, app/schedule.py) counts too; facts.py and
# rules.py come first. (Larkspur runs 1-2: on_schedule sat in such a module and the weekly job never ran.)
_OTHERS = [_importlib.import_module("app." + _m.name)
           for _m in sorted(_pkgutil.iter_modules([str(_Path(__file__).parent)]), key=lambda m: m.name)
           if not _m.ispkg and _m.name not in ("product", "facts", "rules", "reading")]
for _mod in (_facts, _rules, *_OTHERS):
    for _name in ("subject_of", "gather", "text_of", "choices_of", "describe", "decide", "business_key",
                  "on_rejected", "on_schedule", "on_event", "refusal_code"):
        if hasattr(_mod, _name) and _name not in globals():
            globals()[_name] = getattr(_mod, _name)
'''

CONTRACT_TEST = '''"""The product module's contract with the chassis. Written by the harness; the builder may not edit this file."""

import inspect
import json
from datetime import datetime, timezone
from pathlib import Path

from app import product
from app.chassis.testing import FakeWorld, make_engine, settle

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime.now(timezone.utc).isoformat()


def test_the_module_has_what_the_chassis_needs():
    missing = [n for n in ("REQUEST_KINDS", "SUBJECT_ARG", "TOOLS", "subject_of", "gather", "decide")
               if not hasattr(product, n)]
    assert not missing, f"app.product lacks {missing}"
    assert inspect.iscoroutinefunction(product.gather), "gather must be async"
    assert not inspect.iscoroutinefunction(product.decide), "decide must be a plain (pure) function"


def test_decide_is_pure_and_reads_the_customer_only_through_the_reading():
    import ast
    src = (ROOT / "app" / "rules.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr in ("now", "today", "utcnow"):  # datetime.now(), not the facts' own date
            bad.append(f"line {node.lineno}: the clock ({node.func.attr}()): use the request time in the facts")
        if isinstance(node, ast.Attribute) and node.attr == "text" and isinstance(node.value, ast.Name) \
                and node.value.id in ("facts", "f"):
            bad.append(f"line {node.lineno}: reads the message text (use a reading field)")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
            if any(n.split(".")[0] in ("random", "httpx", "requests", "socket", "time") for n in names):
                bad.append(f"line {node.lineno}: imports {names}")
        if isinstance(node, ast.Await):
            bad.append(f"line {node.lineno}: awaits (decide must not call the world)")
    assert not bad, "app/rules.py: " + "; ".join(bad)


def test_the_rules_leave_reply_note_and_status_to_the_chassis():
    import ast
    tree = ast.parse((ROOT / "app" / "rules.py").read_text(encoding="utf-8"))
    own = {product.TOOLS[r] for r in ("reply", "note", "status") if r in product.TOOLS}
    named = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert not own & named, (f"app/rules.py makes its own {sorted(own & named)} steps: put the text in "
                             "Plan(reply=..., note=..., status=...) and the chassis sends it once")


def test_every_scheduled_job_has_a_handler():
    import yaml
    mold = yaml.safe_load((ROOT / "mold" / "mold.yaml").read_text(encoding="utf-8")) or {}
    jobs = [j.get("name") for j in mold.get("scheduled_jobs") or [] if j.get("name")]
    if jobs:
        assert inspect.iscoroutinefunction(getattr(product, "on_schedule", None)), \
            f"the mold has scheduled jobs {jobs}: app/rules.py needs async on_schedule(ctx, kind, payload, now)"


def test_the_keyword_reading_gives_every_field():
    reading = product.keyword_reading("hello", [])
    assert set(product.FIELDS) <= set(reading), set(product.FIELDS) - set(reading)


def subject_from_fixtures(world):
    for samples in world.fixtures.values():
        for s in samples:
            if product.SUBJECT_ARG in (s.get("args") or {}):
                return str(s["args"][product.SUBJECT_ARG])
    return "S-1"


async def test_a_request_on_the_sample_data_runs_end_to_end_and_twice_writes_nothing_more(tmp_path):
    world = FakeWorld.from_repo(ROOT)
    engine = make_engine(product, world, tmp_path, mold_path=ROOT / "mold" / "mold.yaml")
    kind, payload = sorted(product.REQUEST_KINDS)[0], {product.SUBJECT_ARG: subject_from_fixtures(world)}
    status, summary = await engine.handle(kind, payload, NOW)
    await settle(engine)
    log = [json.loads(x) for x in (tmp_path / "desk.jsonl").read_text(encoding="utf-8").splitlines()] \\
        if (tmp_path / "desk.jsonl").exists() else []
    deferred = [r for r in log if r.get("event") == "request_deferred"]
    assert not deferred, f"the request could not be carried out: {deferred[0].get('error')}"
    assert status in ("handled", "deferred"), summary
    for args in world.writes():
        assert any("idempotency" in k for k in args), f"a write without an idempotency key: {args}"
    n = len(world.writes())
    await engine.handle(kind, payload, NOW)
    assert len(world.writes()) == n, "the same request again wrote again"
    engine.store.close()


async def test_a_request_read_by_the_model_runs_end_to_end(tmp_path):
    """The live app reads messages with a model: lists for "which items", enum words, flags. A reading shaped
    like that must reach a decision without a crash (the keyword reading alone never shows this)."""
    from app.chassis.reader import Reader
    from app.chassis.testing import ModelShapedHub
    world = FakeWorld.from_repo(ROOT)
    reader = Reader(product.FIELDS, hub=ModelShapedHub(), keyword_reading=product.keyword_reading,
                    safety=getattr(product, "SAFETY", None) or {})
    engine = make_engine(product, world, tmp_path, mold_path=ROOT / "mold" / "mold.yaml", reader=reader)
    kind, payload = sorted(product.REQUEST_KINDS)[0], {product.SUBJECT_ARG: subject_from_fixtures(world)}
    status, summary = await engine.handle(kind, payload, NOW)
    await settle(engine)
    log = [json.loads(x) for x in (tmp_path / "desk.jsonl").read_text(encoding="utf-8").splitlines()] \\
        if (tmp_path / "desk.jsonl").exists() else []
    deferred = [r for r in log if r.get("event") == "request_deferred"]
    assert not deferred, f"the request could not be carried out: {deferred[0].get('error')}"
    sources = [r.get("reading_source") for r in log if r.get("event") == "decided"]
    assert not sources or all(s == "model" for s in sources), f"the model reading was not used: {sources}"
    assert status in ("handled", "deferred"), summary
    engine.store.close()
'''

PYTEST_INI = "[pytest]\ntestpaths = tests\npythonpath = .\nasyncio_mode = auto\nasyncio_default_fixture_loop_scope = function\n"
REQUIREMENTS = "httpx>=0.27\nstarlette>=0.37\nuvicorn>=0.29\npyyaml>=6\npytest>=8\npytest-asyncio>=0.23\n"


# -- rendering the plan into code (harness code, so the model's files agree on names) -------------------

BASIC = {"str": ('str', '""'), "int": ("int", "0"), "bool": ("bool", "False"), "Decimal": ("Decimal", 'Decimal("0")'),
         "date": ("date | None", "None"), "datetime": ("datetime | None", "None"), "Any": ("Any", "None"),
         "float": ("float", "0.0"), "dict": ("dict[str, Any]", "field(default_factory=dict)")}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def py_type(t: str, known: set[str]) -> tuple[str, str]:
    t = str(t).replace("Optional[", "").replace(" ", "").strip()
    if t.endswith("]") and t.startswith(("Optional",)):
        t = t[:-1]
    optional = t.endswith("|None") or t.startswith("None|")
    t = t.replace("|None", "").replace("None|", "")
    m = re.match(r"^(?:list|List|tuple|Tuple)\[(\w+)(?:,\.\.\.)?\]$", t)
    if m:
        inner = m.group(1)
        inner_t = BASIC[inner][0].replace(" | None", "") if inner in BASIC else inner if inner in known else "Any"
        return f"tuple[{inner_t}, ...]", "()"
    if t in BASIC:
        ty, default = BASIC[t]
        if optional and "None" not in ty:
            return f"{ty} | None", "None"
        return ty, default
    if t in known:
        return f"{t} | None", "None"
    return "Any", "None"


def render_types(types: list[dict[str, Any]]) -> str:
    known: set[str] = set()
    out = ['"""The facts the rules work on. Written by the harness from the build plan (BUILD_PLAN.md); the builder',
           'may add fields here when a rule needs them."""', "", "from __future__ import annotations", "",
           "from dataclasses import dataclass, field", "from datetime import date, datetime",
           "from decimal import Decimal", "from typing import Any", ""]
    ordered = [t for t in types if t.get("name") != "Facts"] + [t for t in types if t.get("name") == "Facts"]
    if not any(t.get("name") == "Facts" for t in ordered):
        ordered.append({"name": "Facts", "doc": "One request's facts.", "fields": []})
    for t in ordered:
        name = str(t.get("name") or "")
        if not IDENT.match(name) or name in known:
            continue
        fields = [f for f in t.get("fields") or [] if IDENT.match(str(f.get("name") or ""))]
        if name == "Facts":  # what every request needs, whatever the plan forgot
            have = {f["name"] for f in fields}
            for need, ty, doc in (("opened_at", "datetime", "when the request was opened (picks the policy)"),
                                  ("text", "str", "the customer's message")):
                if need not in have:
                    fields.append({"name": need, "type": ty, "doc": doc})
        out += ["", "@dataclass", f"class {name}:", f'    """{str(t.get("doc") or name).strip()[:300]}"""']
        seen: set[str] = set()
        for f in fields:
            if f["name"] in seen:
                continue
            seen.add(f["name"])
            ty, default = py_type(str(f.get("type") or "Any"), known)
            doc = str(f.get("doc") or "").replace("\n", " ").strip()[:110]
            out.append(f"    {f['name']}: {ty} = {default}" + (f"  # {doc}" if doc else ""))
        if not seen:
            out.append("    pass")
        known.add(name)
    return "\n".join(out) + "\n"


def render_reading(fields: list[dict[str, Any]], domain: str) -> str:
    spec: dict[str, Any] = {}
    safety: dict[str, str] = {}
    keywords: dict[str, Any] = {}
    for f in fields:
        name = str(f.get("name") or "")
        if not IDENT.match(name) or name in spec:
            continue
        kind = str(f.get("type") or "enum").lower()
        desc = str(f.get("description") or name)
        words = [str(w) for w in f.get("keywords") or [] if str(w).strip()]
        if kind == "bool":
            spec[name] = {"type": "boolean", "default": False, "description": desc}
            if words:
                (safety if f.get("safety") else keywords)[name] = _rx(words)
        elif kind == "ids":
            spec[name] = {"type": "array", "items": {"type": "string"}, "default": [], "description": desc}
            keywords[name] = "ids"
        else:
            values = [v for v in f.get("values") or [] if str(v.get("value") or "").strip()]
            names = [str(v["value"]) for v in values]
            default = str(f.get("default") or ("unclear" if "unclear" in names else names[-1] if names else "unclear"))
            if default not in names:
                names.append(default)
            means = [f"{v['value']} = {str(v['means']).strip()}" for v in values if str(v.get("means") or "").strip()]
            if means:  # the reader sees only this text: say what each choice covers (rehearsal: "too big" read as
                desc = f"{desc.rstrip('. ')}. Choices: {'; '.join(means)}."  # wrong_item, so no label fee)
            spec[name] = {"type": "string", "enum": names, "default": default, "description": desc}
            keywords[name] = [(str(v["value"]), _rx([str(w) for w in v.get("keywords") or []]))
                              for v in values if v.get("keywords")]
    return READING.format(domain=repr(domain), fields=_pyrepr(spec), safety=_pyrepr(safety),
                          keywords=_pyrepr(keywords))


def _rx(words: list[str]) -> str:
    return r"\b(" + "|".join(re.escape(w.strip().lower()) for w in words if w.strip()) + r")(?:s|es|ed|d|ing|ning|ned)?\b"


def _pyrepr(x: Any) -> str:
    return json.dumps(x, indent=4, ensure_ascii=False).replace(": true", ": True").replace(": false", ": False") \
        .replace(": null", ": None")


READING = '''"""What the rules need from the customer's words, as fixed choices. Written by the harness from the build plan.
The chassis reader fills FIELDS with a model at temperature 0 (it can only pick these values, never an amount);
SAFETY words are OR-ed with the model, so either one sends the request to a person; keyword_reading is the
reading without a model and the fallback when the model fails. The builder may tune the keywords."""

import re
from typing import Any

DOMAIN = {domain}

FIELDS = {fields}

SAFETY = {safety}

KEYWORDS = {keywords}


def keyword_reading(text: str, choices: Any) -> dict[str, Any]:
    low = (text or "").lower()
    out: dict[str, Any] = {{name: spec.get("default") for name, spec in FIELDS.items()}}
    for name, rule in KEYWORDS.items():
        if rule == "ids":
            out[name] = [str(c.get("id")) for c in choices or [] if isinstance(c, dict) and c.get("name")
                         and str(c["name"]).lower() in low]
        elif isinstance(rule, str):
            out[name] = bool(re.search(rule, low))
        else:
            for value, rx in rule:
                if re.search(rx, low):
                    out[name] = value
                    break
    for name, rx in SAFETY.items():
        if re.search(rx, low):
            out[name] = True
    return out
'''


# -- the context the model reads ------------------------------------------------------------------------

MOLD_PARTS = ("product", "request_kinds", "rules", "defaults", "money", "handoff", "replies", "operations",
              "scheduled_jobs", "success", "open_questions", "uncited_facts", "changes")


def mold_brief(mold: dict[str, Any]) -> str:
    part = {k: mold[k] for k in MOLD_PARTS if mold.get(k)}
    part["request_text"] = (mold.get("order") or {}).get("request_text")
    part["systems"] = [{"id": s.get("id"), "faults": s.get("faults")} for s in mold.get("systems") or []]
    return yaml.safe_dump(part, sort_keys=False, allow_unicode=True, width=110)


def params_brief(mold: dict[str, Any]) -> str:
    units = {}
    for rule in mold.get("rules") or []:
        for prm in rule.get("params") or []:
            name = re.sub(r"[^a-z0-9_]+", "_", str(prm.get("name", "")).lower()).strip("_")
            if prm.get("unit"):
                units[f"{rule['id']}.{name}"] = str(prm["unit"])
    lines = []
    for pol in mold.get("policies") or []:
        lines.append(f"policy {pol.get('version')} (effective_from {pol.get('effective_from')}):")
        lines += [f"  {k} = {v}" + (f"  ({units[k]})" if k in units else "") for k, v in (pol.get("params") or {}).items()]
    return "\n".join(lines) or "(no params)"


def tools_brief(tools: list[dict[str, Any]]) -> str:
    out = []
    for t in tools:
        schema = t.get("inputSchema") or {}
        req = set(schema.get("required") or [])
        args = []
        for k, v in (schema.get("properties") or {}).items():
            ty = v.get("type", "any")
            enum = f" one of {v['enum']}" if v.get("enum") else ""
            args.append(f"{k}: {ty}{enum}{'' if k in req else ' (optional)'}")
        out.append(f"- {t['name']} [{'write' if writes(t) else 'read'}]({', '.join(args)})\n    "
                   f"{str(t.get('description') or '').strip()}")
    return "\n".join(out)


def fixtures_brief(repo: Path, jail: Jail, limit: int = 2500) -> str:
    out = []
    for path in jail.list("fixtures") if (repo / "fixtures").is_dir() else []:
        if not path.endswith(".json") or path.endswith("tools.json"):
            continue
        try:
            data = json.loads(jail.read(path))
        except ValueError:
            continue
        if data.get("kind") != "read":
            continue
        ok = [s for s in data.get("samples") or [] if "response" in s]
        bad = [e for e in data.get("errors") or [] if "replay" not in str(e.get("error", ""))]
        lines = [f"## {data.get('tool')}", f"shape: {json.dumps(data.get('shape'), default=str)[:limit]}"]
        for s in ok[:3 if data.get("known") else 1]:  # known records vary in shape: show the variants (fix 19)
            lines.append(f"sample args {json.dumps(s.get('args'))} -> {json.dumps(s['response'], default=str)[:limit]}")
        if bad:
            lines.append(f"an error answer (args {json.dumps(bad[0].get('args'))}): {str(bad[0].get('error'))[:200]} "
                         f"{json.dumps(bad[0].get('data'), default=str)[:300]}")
        out.append("\n".join(lines))
    return "\n\n".join(out) or "(no samples: the practice copy gave none; parse defensively by the tool descriptions)"


# -- the builder ------------------------------------------------------------------------------------------

ANALYSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["summary", "subject_arg", "types", "reading_fields", "rule_inputs", "issues", "business_key",
                 "notes"],
    "properties": {
        "summary": {"type": "string"},
        "subject_arg": {"type": "string"},
        "types": {"type": "array", "items": {
            "type": "object", "required": ["name", "doc", "fields"],
            "properties": {"name": {"type": "string"}, "doc": {"type": "string"},
                           "fields": {"type": "array", "items": {
                               "type": "object", "required": ["name", "type", "doc"],
                               "properties": {"name": {"type": "string"}, "type": {"type": "string"},
                                              "doc": {"type": "string"}}}}}}},
        "reading_fields": {"type": "array", "items": {
            "type": "object", "required": ["name", "type", "description", "safety"],
            "properties": {"name": {"type": "string"}, "type": {"type": "string", "enum": ["enum", "bool", "ids"]},
                           "description": {"type": "string"}, "default": {"type": "string"},
                           "safety": {"type": "boolean"},
                           "keywords": {"type": "array", "items": {"type": "string"}},
                           "values": {"type": "array", "items": {
                               "type": "object", "required": ["value", "keywords"],
                               "properties": {"value": {"type": "string"}, "means": {"type": "string"},
                                              "keywords": {"type": "array", "items": {"type": "string"}}}}}}}},
        "issues": {"type": "array", "items": {
            "type": "object", "required": ["title", "rules", "files", "what", "tests"],
            "properties": {"title": {"type": "string"}, "rules": {"type": "array", "items": {"type": "string"}},
                           "files": {"type": "array", "items": {"type": "string"}}, "what": {"type": "string"},
                           "tests": {"type": "array", "items": {"type": "string"}}}}},
        "rule_inputs": {"type": "array", "items": {
            "type": "object", "required": ["rule", "facts", "reading", "how"],
            "properties": {"rule": {"type": "string"}, "facts": {"type": "array", "items": {"type": "string"}},
                           "reading": {"type": "array", "items": {"type": "string"}}, "how": {"type": "string"}}}},
        "business_key": {"type": "string"},
        "notes": {"type": "array", "items": {"type": "string"}},
    },
}


@dataclass
class BuildReport:
    ok: bool = False
    repo: str = ""
    commits: list[dict[str, str]] = field(default_factory=list)
    issues: list[dict[str, Any]] = field(default_factory=list)
    tests: str = ""
    test_output: str = ""
    repairs: int = 0
    refused_writes: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    model_calls: int = 0
    seconds: float = 0.0


class Builder:
    def __init__(self, hub: ModelHub, repo: Path, *, mold: dict[str, Any], tools: Any, fixtures: Path | None = None,
                 order: dict[str, Any] | None = None, log_dir: Path, ledger: Path | None = None,
                 product: str = "", role: str = "builder") -> None:
        self.hub, self.repo, self.mold = hub, Path(repo), mold
        self.live_note = ""  # set for a change order when the live app's real records differ (factory/live.py)
        self.tools = tool_list(tools)
        self.fixtures, self.order = fixtures, order or mold.get("order") or {}
        self.log_dir, self.ledger, self.product, self.role = Path(log_dir), ledger, product, role
        self.jail = Jail(self.repo, self.log_dir / "builder_tools.jsonl")
        self.report = BuildReport(repo=str(self.repo))
        self.plan: dict[str, Any] = {}
        self.derived: Derived | None = None

    # -- steps, ledger and commits ----------------------------------------------------------------------
    async def step(self, name: str, work: Any) -> Any:
        """One builder step under its own stage-run id: one ledger row with its model calls summed."""
        sid = new_stage_run_id(str(self.order.get("order_id") or "build"), name)
        started = time.time()
        outcome, commit = "ok", ""
        with stage_run(sid):
            try:
                out = await work()
                commit = out.get("commit", "") if isinstance(out, dict) else ""
                if isinstance(out, dict) and out.get("outcome"):
                    outcome = out["outcome"]
                return out
            except Exception as exc:
                outcome = f"error: {type(exc).__name__}: {str(exc)[:300]}"
                raise
            finally:
                usage = self.hub.usage_of(sid)
                self.report.model_calls += usage["calls"]
                if self.ledger is not None:
                    logs.append(self.ledger, {
                        "run_id": self.order.get("run_id"), "order_id": self.order.get("order_id"),
                        "product": self.product, "stage": name, "stage_run_id": sid, "harness": "halden-factory builder",
                        "model": "+".join(usage["models"]) or "none", "model_calls": usage["calls"],
                        "tokens_in": usage["tokens_in"], "tokens_out": usage["tokens_out"],
                        "cost_usd": usage["cost_usd"], "unpriced_calls": usage["unpriced_calls"],
                        "model_source": self.hub.source, "wall_s": round(time.time() - started, 2),
                        "outcome": outcome, "commit": commit})

    async def git(self, *args: str) -> str:
        def go() -> tuple[int, str]:
            p = subprocess.run(["git", *GIT_ID, *args], cwd=str(self.repo), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            return p.returncode, (p.stdout or "") + (p.stderr or "")
        code, out = await asyncio.to_thread(go)
        if code != 0:
            raise RuntimeError(f"git {' '.join(args)}: {out[-400:]}")
        return out.strip()

    async def commit(self, title: str, number: int, stage: str, model: str = "") -> str:
        await self.git("add", "-A")
        status = await self.git("status", "--porcelain")
        if not status:
            return ""
        msg = (f"{title} (#{number})\n\nrun={self.order.get('run_id')} order={self.order.get('order_id')} "
               f"stage={stage}" + (f"\nmodel={model}" if model else "") +
               "\nWritten by halden-factory's builder from mold/mold.yaml.")
        await self.git("commit", "-q", "-m", msg)
        sha = await self.git("rev-parse", "HEAD")
        self.report.commits.append({"sha": sha, "issue": str(number), "stage": stage, "title": title})
        return sha

    # -- 1. scaffold ----------------------------------------------------------------------------------
    async def scaffold(self) -> dict[str, Any]:
        repo = self.repo
        if repo.exists() and not (repo / ".git").exists():
            shutil.rmtree(repo)
        repo.mkdir(parents=True, exist_ok=True)
        if not (repo / ".git").exists():
            await self.git("init", "-q", "-b", "main")
        chassis_kit.install(repo / "app" / "chassis")
        (repo / "app" / "__init__.py").write_text("", encoding="utf-8")
        (repo / "tests").mkdir(exist_ok=True)
        (repo / "pytest.ini").write_text(PYTEST_INI, encoding="utf-8")
        (repo / "requirements.txt").write_text(REQUIREMENTS, encoding="utf-8")
        (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n*.db\n*.db-*\nlogs/\ndata/\n", encoding="utf-8")
        (repo / "world_tools.json").write_text(json.dumps({"tools": self.tools}, indent=1), encoding="utf-8")
        if self.fixtures and Path(self.fixtures).is_dir():
            shutil.copytree(self.fixtures, repo / "fixtures", dirs_exist_ok=True)
        from factory.mold import write as write_mold
        write_mold(repo, self.mold)
        self.derived = derive(self.mold, self.tools)
        sha = await self.commit("Scaffold: chassis, mold, world tools and fixtures", 0, "scaffold")
        return {"commit": sha}

    # -- 2. analyse ------------------------------------------------------------------------------------
    def context(self) -> str:
        chassis_doc = self.jail.read("app/chassis/CHASSIS.md")
        plan_src = self.jail.read("app/chassis/plan.py")
        return (f"# CHASSIS.md\n{chassis_doc}\n\n# app/chassis/plan.py\n```python\n{plan_src}\n```\n\n"
                f"# THE MOLD (the client's rules; the code is built from this)\n```yaml\n{mold_brief(self.mold)}```\n\n"
                f"# POLICY PARAMS (read them with pol.number(key))\n{params_brief(self.mold)}\n\n"
                f"# THE WORLD'S TOOLS\n{tools_brief(self.tools)}\n\n"
                f"# SAMPLE ANSWERS FROM THE PRACTICE COPY (fixtures/)\n{fixtures_brief(self.repo, self.jail)}\n")

    async def analyse(self) -> dict[str, Any]:
        d = self.derived
        assert d is not None
        user = (self.context() + f"\n# WHAT THE HARNESS ALREADY KNOWS\nrequest kinds {d.request_kinds}; tools by role "
                f"{d.tools}; status words {d.status}; approval channel {d.approval_channel}; team chat channels people "
                f"named {d.channels or 'none'} (a message to the team uses one of these names exactly; never invent "
                f"a channel name)\n\nPlan the build.")
        reply = await self.hub.chat(self.plan_role, user, system=P.ANALYSE_SYSTEM, schema=ANALYSE_SCHEMA,
                                    max_tokens=12000, temperature=0, purpose="build.analyse")
        plan = reply.data
        gaps = plan_gaps(plan, self.mold)
        if gaps:
            self.report.problems.append(f"the first plan had gaps, sent back once: {gaps[:6]}")
            again = await self.hub.chat(self.plan_role, [
                {"role": "user", "content": user}, {"role": "assistant", "content": json.dumps(plan)},
                {"role": "user", "content": "Fix these gaps and send the whole plan again:\n- " + "\n- ".join(gaps)}],
                system=P.ANALYSE_SYSTEM, schema=ANALYSE_SCHEMA, max_tokens=12000, temperature=0,
                purpose="build.analyse.again")
            plan = again.data
        plan["issues"] = self.check_issues(plan.get("issues") or [])
        self.plan = plan
        self.derived = derive(self.mold, self.tools, plan.get("subject_arg"))
        (self.repo / "app" / "types.py").write_text(render_types(plan.get("types") or []), encoding="utf-8")
        (self.repo / "app" / "reading.py").write_text(render_reading(plan.get("reading_fields") or [],
                                                                     self.derived.domain), encoding="utf-8")
        (self.repo / "app" / "product.py").write_text(self.derived.product_py(), encoding="utf-8")
        (self.repo / "tests" / "test_contract.py").write_text(CONTRACT_TEST, encoding="utf-8")
        self.write_plan_docs(reply.model)
        (self.repo / "BUILD_PLAN.json").write_text(json.dumps(plan, indent=1, default=str), encoding="utf-8")
        sha = await self.commit("Build plan: types, reading fields and issues", 0, "analyse", reply.model)
        return {"commit": sha}

    def check_issues(self, issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Issue 1 reads the world; every rule and default of the mold is in some issue (the harness checks)."""
        ids = [str(r.get("id")) for r in self.mold.get("rules") or []] + \
              [str(x.get("id")) for x in self.mold.get("defaults") or []]
        clean = []
        for i in issues:
            files = [norm_path(f) for f in i.get("files") or [] if isinstance(f, str)]
            files = [f for f in files if f.startswith(WRITABLE) and f.endswith(".py") and not f.startswith(READ_ONLY)]
            clean.append({**i, "files": files or ["app/rules.py", "app/replies.py"]})
        if not clean or not any("app/facts.py" in i["files"] for i in clean[:1]):
            clean.insert(0, {"title": "Facts: read the world", "rules": [], "files": ["app/facts.py", "tests/test_facts.py"],
                             "what": "gather the facts the rules need with the read tools", "tests": []})
        covered = {r for i in clean for r in i.get("rules") or []}
        missing = [r for r in ids if r not in covered]
        if missing:
            last = next((i for i in reversed(clean) if "app/rules.py" in i["files"]), None)
            if last is None:
                clean.append({"title": "Rules", "rules": [], "files": ["app/rules.py", "app/replies.py",
                                                                        f"tests/test_rules_{len(clean) + 1}.py"],
                              "what": "the remaining rules", "tests": []})
                last = clean[-1]
            last["rules"] = list(last.get("rules") or []) + missing
            self.report.problems.append(f"the plan left out {missing}; added to issue '{last['title']}'")
        for n, i in enumerate(clean, 1):
            i["number"] = n
        self.report.issues = [{"number": i["number"], "title": i["title"], "rules": i.get("rules", [])} for i in clean]
        return clean

    def write_plan_docs(self, model: str) -> None:
        p = self.plan
        lines = [f"# Build plan\n\nWritten by halden-factory's builder ({model}) from `mold/mold.yaml`.\n",
                 p.get("summary", ""), "", f"Subject: `{self.derived.subject_arg if self.derived else ''}`. "
                 f"Business key: {p.get('business_key', '')}", "", "## Issues", ""]
        issues_dir = self.repo / "issues"
        issues_dir.mkdir(exist_ok=True)
        for i in p["issues"]:
            lines.append(f"{i['number']}. **{i['title']}** ({', '.join(i.get('rules') or []) or 'no rule'}): "
                         f"{', '.join(i['files'])}")
            body = [f"# #{i['number']} {i['title']}", "", i.get("what", ""), "",
                    f"Rules: {', '.join(i.get('rules') or []) or '-'}", f"Files: {', '.join(i['files'])}", "",
                    "## Tests that prove it", ""] + [f"- {t}" for t in i.get("tests") or []] + \
                   ["", f"Order `{self.order.get('order_id')}`, run `{self.order.get('run_id')}`."]
            slug = re.sub(r"[^a-z0-9]+", "-", i["title"].lower()).strip("-")[:40]
            (issues_dir / f"{i['number']:04d}-{slug}.md").write_text("\n".join(body) + "\n", encoding="utf-8")
        lines += ["", "## Notes", ""] + [f"- {n}" for n in p.get("notes") or []]
        (self.repo / "BUILD_PLAN.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # -- 3. implement and repair -------------------------------------------------------------------------
    def current_files(self) -> str:
        out = []
        for path in self.jail.list("app") + self.jail.list("tests"):
            if path.startswith("app/chassis/") or not path.endswith(".py"):
                continue
            out.append(f"=== FILE: {path} ===\n{self.jail.read(path)}\n=== END FILE ===")
        return "\n\n".join(out)

    @property
    def plan_role(self) -> str:
        """The build plan goes to the planner role (the builder unless MODEL_PLANNER is set)."""
        return "planner" if self.role == "builder" else self.role

    async def ask_files(self, user: str, purpose: str, want: list[str] | None = None,
                        role: str | None = None) -> tuple[dict[str, str], str]:
        """One model answer with files; a cut-off answer is asked again once, for the missing files only."""
        role = role or self.role
        reply = await self.hub.chat(role, user, system=P.CODE_SYSTEM + "\n\n" + P.EXAMPLE,
                                    max_tokens=CODE_TOKENS, temperature=0, purpose=purpose)
        files, cut = parse_files(reply.text)
        if cut:
            again = await self.hub.chat(role, [
                {"role": "user", "content": user}, {"role": "assistant", "content": reply.text},
                {"role": "user", "content": f"Your answer was cut off in {cut}. Send only those files again, complete "
                                            "and shorter (fewer comments, fewer tests)."}],
                system=P.CODE_SYSTEM, max_tokens=CODE_TOKENS, temperature=0, purpose=purpose + ".cut")
            more, _ = parse_files(again.text)
            files.update(more)
        if not files:  # it described the fix instead of writing it (seen with Haiku): ask once for the files
            again = await self.hub.chat(role, [
                {"role": "user", "content": user}, {"role": "assistant", "content": reply.text},
                {"role": "user", "content": "Now write that change: send every file you change, complete, as "
                                            "=== FILE: <path> === ... === END FILE === blocks. Nothing else."}],
                system=P.CODE_SYSTEM, max_tokens=CODE_TOKENS, temperature=0, purpose=purpose + ".files")
            files, _ = parse_files(again.text)
        if not files:
            raise ModelError(f"{purpose}: the answer had no FILE blocks: {reply.text[:300]!r}")
        return files, reply.model

    def save(self, files: dict[str, str]) -> list[str]:
        saved = []
        for path, content in files.items():
            try:
                self.jail.write(path, content)
                saved.append(path)
            except JailError as exc:
                self.report.refused_writes.append(str(exc))
        return saved

    async def implement(self, issue: dict[str, Any]) -> dict[str, Any]:
        n, files = issue["number"], issue["files"]
        tests = [f for f in files if f.startswith("tests/")] or [f"tests/test_issue_{n}.py"]
        rules = ", ".join(issue.get("rules") or []) or "-"
        user = (self.context() + f"\n# BUILD PLAN\n{json.dumps(self.plan, indent=1)[:12000]}\n\n"
                f"# THE MODULE SO FAR\n{self.current_files()}\n\n"
                f"# NOW: issue #{n} {issue['title']} (rules {rules})\n{issue.get('what', '')}\n"
                f"Tests that prove it: {json.dumps(issue.get('tests') or [])}\n"
                f"Write these files, complete: {', '.join(sorted(set(files) | set(tests)))}. Keep what earlier issues "
                "wrote in a file you rewrite (rewrite the whole file). app/product.py, app/chassis/ and "
                "tests/test_contract.py are the harness's: do not write them.")
        got, model = await self.ask_files(user, f"build.implement#{n}")
        saved = self.save(got)
        named = rules != "-" and f"({rules})" not in issue["title"]
        sha = await self.commit(issue["title"] + (f" ({rules})" if named else ""), n, "implement", model)
        # this issue's tests: the test files it wrote (or the ones the plan named, if they exist)
        tests = sorted({f for f in saved if f.startswith("tests/")} |
                       {f for f in tests if (self.repo / f).is_file()})
        if not tests:
            self.report.problems.append(f"issue #{n} wrote no tests")
            return {"commit": sha, "saved": saved, "tests_ok": True, "repairs": 0, "outcome": "ok (no tests written)"}
        ok, out = await self.jail.run_tests(tests)
        rounds = 0
        while not ok and rounds < MAX_ISSUE_REPAIRS:
            rounds += 1
            ok, out, sha2 = await self.repair_round(out, f"build.repair#{n}-{rounds}", n, issue["title"], tests)
            sha = sha2 or sha
        return {"commit": sha, "saved": saved, "tests_ok": ok, "repairs": rounds,
                "outcome": "ok" if ok else f"tests failing after {rounds} repairs: {summary_line(out)}"}

    async def repair_round(self, output: str, purpose: str, number: int, title: str,
                           tests: list[str] | None = None) -> tuple[bool, str, str]:
        user = (self.context() + f"\n# BUILD PLAN\n{json.dumps(self.plan, indent=1)[:8000]}\n\n"
                f"# THE MODULE NOW\n{self.current_files()}\n\n# TEST OUTPUT\n```\n{trim_output(output)}\n```\n\n"
                + P.REPAIR_NOTE)
        got, model = await self.ask_files(user, purpose)
        self.save(got)
        self.report.repairs += 1
        sha = await self.commit(f"Repair: {title}", number, "repair", model)
        ok, out = await self.jail.run_tests(tests)
        return ok, out, sha

    async def gate_repair(self, hints: list[str], n: int) -> dict[str, Any]:
        """One repair from the gate's rule-level hints (never the cases), then this module's own tests."""
        user = (self.context() + f"\n# BUILD PLAN\n{json.dumps(self.plan, indent=1)[:8000]}\n\n"
                f"# THE MODULE NOW\n{self.current_files()}\n\n# WHAT THE HIDDEN CHECKS FOUND\n"
                + "\n".join(f"- {h}" for h in hints[:25]) + "\n\n" + P.GATE_REPAIR_NOTE)
        got, model = await self.ask_files(user, f"build.repair#gate-{n}")  # the builder: run 6's three Sonnet
        # repairs cost $0.68 and moved the gate from 41 to 35 failing; the referee now clears wrong cases first
        self.save(got)
        self.report.repairs += 1
        rules = sorted({r for h in hints for r in re.findall(r"\b[A-Z]{1,3}\d{1,3}\b", h.split(":")[0])})
        sha = await self.commit(f"Repair from the gate ({', '.join(rules[:8]) or 'rules'})", len(self.plan.get("issues") or []) + 1,
                                "repair", model)
        ok, out = await self.jail.run_tests()
        if not ok:  # its own tests broke: one round to put them right
            ok, out, sha2 = await self.repair_round(out, f"build.repair#gate-{n}-tests", len(self.plan.get("issues") or []) + 1,
                                                    "make every test pass after the gate repair")
            sha = sha2 or sha
        self.report.ok, self.report.tests, self.report.test_output = ok, summary_line(out), out[-4000:]
        return {"commit": sha, "tests_ok": ok, "outcome": "ok" if ok else f"own tests failing: {summary_line(out)}"}

    # -- a change order on a built module -------------------------------------------------------------------
    def resume(self) -> None:
        """Pick up a module built earlier (for a change order): its plan and the harness's derived constants."""
        f = self.repo / "BUILD_PLAN.json"
        self.plan = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"issues": []}
        self.derived = derive(self.mold, self.tools, self.plan.get("subject_arg"))

    async def change_edit(self, change: dict[str, Any], n: int) -> dict[str, Any]:
        """The client changed its rules: edit the module so the NEW policy version gets the new behaviour and older
        requests keep the old one, then this module's tests."""
        from factory.mold import write as write_mold
        write_mold(self.repo, self.mold)  # the new mold, with the new policy version, in the repo first
        what = json.dumps({k: change.get(k) for k in ("summary", "effective_from", "params", "new_params", "rules",
                                                       "new_rules", "applies_to")}, indent=1, default=str)
        user = (self.context() + f"\n# BUILD PLAN\n{json.dumps(self.plan, indent=1)[:8000]}\n\n"
                f"# THE MODULE NOW\n{self.current_files()}\n\n# THE CHANGE ORDER (now in THE MOLD as a new policy "
                f"version)\n{what}\n\n" + P.CHANGE_NOTE
                + (f"\n\n# REAL RECORDS FROM THE LIVE SYSTEM\n{self.live_note}" if self.live_note else ""))
        got, model = await self.ask_files(user, f"build.change#{n}")  # the builder (run 8: $0.68 left)
        self.save(got)
        self.report.repairs += 1
        sha = await self.commit(f"Change order: {str(change.get('summary') or 'new policy version')[:70]}",
                                len(self.plan.get("issues") or []) + 1 + n, "change", model)
        ok, out = await self.jail.run_tests()
        if not ok:
            ok, out, sha2 = await self.repair_round(out, f"build.change#{n}-tests", len(self.plan.get("issues") or []) + 1,
                                                    "make every test pass after the change")
            sha = sha2 or sha
        self.report.ok, self.report.tests, self.report.test_output = ok, summary_line(out), out[-4000:]
        return {"commit": sha, "tests_ok": ok, "outcome": "ok" if ok else f"own tests failing: {summary_line(out)}"}

    # -- the whole build ----------------------------------------------------------------------------------
    async def run(self) -> BuildReport:
        started = time.time()
        try:
            await self.step("build.scaffold", self.scaffold)
            await self.step("build.analyse", self.analyse)
            for issue in self.plan["issues"]:
                await self.step(f"build.implement#{issue['number']}", lambda i=issue: self.implement(i))
            ok, out = await self.step("build.verify", self.verify)
            rounds = 0
            while not ok and rounds < MAX_FINAL_REPAIRS:
                rounds += 1
                res = await self.step(f"build.repair#final-{rounds}", lambda o=out, r=rounds: self.final_repair(o, r))
                ok, out = res["tests_ok"], res["output"]
            self.report.ok, self.report.tests, self.report.test_output = ok, summary_line(out), out[-4000:]
        except (ModelError, RuntimeError, JailError) as exc:
            self.report.problems.append(f"{type(exc).__name__}: {str(exc)[:500]}")
        self.report.seconds = round(time.time() - started, 1)
        logs.append(self.log_dir / "builder_report.jsonl", self.report.__dict__)
        return self.report

    async def verify(self) -> tuple[bool, str]:
        return await self.jail.run_tests()

    async def final_repair(self, output: str, rounds: int) -> dict[str, Any]:
        ok, out, sha = await self.repair_round(output, f"build.repair#final-{rounds}", len(self.plan["issues"]) + 1,
                                               "make every test pass")
        return {"commit": sha, "tests_ok": ok, "output": out,
                "outcome": "ok" if ok else f"tests failing: {summary_line(out)}"}


def trim_output(out: str, limit: int = 14000) -> str:
    """The part of pytest's output that explains the failures: the FAILURES section and the summary."""
    if len(out) <= limit:
        return out
    i = out.find("= FAILURES =")
    j = out.find("short test summary")
    head = out[i:i + limit - 3000] if i >= 0 else out[:limit - 3000]
    tail = out[j:] if j >= 0 else out[-2500:]
    return head + "\n...\n" + tail[-2500:]
