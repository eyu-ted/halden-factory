"""A small fake world for a product's own tests. Harness-owned.

    world = FakeWorld.from_repo(Path("."))          # tools from world_tools.json, answers from fixtures/
    world.answer("orders_get", {"order": {...}})    # or a function of the arguments
    engine = make_engine(product, world, tmp_path, mold_path=Path("mold/mold.yaml"))
    status, summary = await engine.handle("ticket.created", {"ticket_id": "T1"}, NOW)
    world.writes("payments_refund")                 # the write calls made, with their arguments

- A read tool answers with what the test set for it, else the fixture sample with the same arguments, else the
  first fixture sample, else {"status": "ok", "response": {}}.
- A write tool is recorded and answers {"status": "ok", "response": {"id": ...}}. The same idempotency_key gets the
  same answer and is recorded once, as a real API does.
- world.down = 2 makes the next two calls fail as an outage (WorldError, retryable).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .engine import Engine
from .policy import Policy, load_mold, policies_from_mold
from .store import Store
from .world import WorldError

READ_WORDS = ("get", "list", "find", "search", "read", "lookup", "fetch", "check", "count", "view", "show", "query")


def is_read(name: str, tool: dict[str, Any] | None = None, kind: str | None = None) -> bool:
    """The probe's label when there is one; else a tool that takes an idempotency key writes; else by its verbs."""
    if kind in ("read", "write", "control"):
        return kind == "read"
    props = ((tool or {}).get("inputSchema") or {}).get("properties") or {}
    if any("idempotency" in str(k).lower() for k in props):
        return False
    words = name.lower().replace(".", "_").replace("-", "_").split("_")
    return any(w in READ_WORDS for w in words) or not props.keys() & {"amount", "text", "status", "note"}


class FakeWorld:
    def __init__(self, tools: dict[str, dict[str, Any]] | None = None,
                 fixtures: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.tools = tools or {}
        self.fixtures = fixtures or {}
        self.kinds: dict[str, str] = {}  # tool -> read | write (from the probe)
        self.answers: dict[str, Any] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.keys: dict[str, Any] = {}
        self.down = 0

    @classmethod
    def from_repo(cls, repo: Path) -> "FakeWorld":
        repo = Path(repo)
        tools: dict[str, dict[str, Any]] = {}
        if (repo / "world_tools.json").exists():
            listed = json.loads((repo / "world_tools.json").read_text(encoding="utf-8"))
            tools = {t["name"]: t for t in (listed.get("tools", listed) if isinstance(listed, dict) else listed)}
        fixtures: dict[str, list[dict[str, Any]]] = {}
        kinds: dict[str, str] = {}
        for p in sorted((repo / "fixtures").glob("*.json")) if (repo / "fixtures").is_dir() else []:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if isinstance(data, dict) and data.get("tool"):
                fixtures[data["tool"]] = [s for s in data.get("samples") or [] if "response" in s]
                kinds[data["tool"]] = str(data.get("kind") or "")
        world = cls(tools, fixtures)
        world.kinds = kinds
        return world

    def answer(self, tool: str, value: Any) -> None:
        """What `tool` answers from now on: a value, or a function of the arguments."""
        self.answers[tool] = value

    def writes(self, tool: str | None = None) -> list[dict[str, Any]]:
        return [a for n, a in self.calls if not self.reads(n) and (tool is None or n == tool)]

    def reads(self, name: str) -> bool:
        return is_read(name, self.tools.get(name), self.kinds.get(name))

    def sample_args(self, tool: str) -> dict[str, Any]:
        """The arguments of the first fixture sample (ids that exist in the fixtures)."""
        s = self.fixtures.get(tool) or []
        return dict(s[0].get("args") or {}) if s else {}

    async def call(self, name: str, args: dict[str, Any]) -> Any:
        if self.down > 0:
            self.down -= 1
            raise WorldError(f"{name}: 503 service unavailable", retryable=True)
        key = args.get("idempotency_key")
        if key and key in self.keys:
            return self.keys[key]
        self.calls.append((name, dict(args)))
        out = self._answer(name, args)
        if isinstance(out, Exception):
            raise out
        if key:
            self.keys[key] = out
        return out

    def _answer(self, name: str, args: dict[str, Any]) -> Any:
        if name in self.answers:
            a = self.answers[name]
            return a(args) if isinstance(a, Callable) else a
        if self.reads(name):
            samples = self.fixtures.get(name) or []
            same = [s for s in samples if (s.get("args") or {}) == args and not s.get("error")]
            pick = same[0] if same else next((s for s in samples if not s.get("error")), None)
            return pick["response"] if pick else {"status": "ok", "response": {}}
        return {"status": "ok", "response": {"id": f"{name}-{len(self.calls)}"}}


def make_engine(product: Any, world: FakeWorld, tmp: Path, *, mold_path: Path | None = None,
                policies: list[Any] | None = None, version: str = "test", reader: Any = None) -> Engine:
    """An engine for tests: the product, a fresh store in tmp, policies from the mold, retries in milliseconds."""
    if policies is None:
        policies = policies_from_mold(load_mold(mold_path)) if mold_path and Path(mold_path).exists() else \
            [Policy("v1", None, {})]
    e = Engine(world, world.tools, Store(Path(tmp) / "test.db"), product, policies, version, Path(tmp), reader=reader)
    e.retry_base = 0.01
    return e


async def settle(engine: Engine, rounds: int = 400) -> None:
    """Wait for the engine's background retries to finish."""
    import asyncio
    for _ in range(rounds):
        if not engine.background:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("background work did not finish")


class ModelShapedHub:
    """A stand-in for the reader's model in tests: it answers every reading field with a value of the field's own
    type (a list with the first choice's id, the first clear word of an enum, False for a flag), the way a model
    would. The keyword gate never takes the model path, so this is how a product's rules meet a model-shaped
    reading before a live run does (make-6: a list field crashed every ticket)."""

    def __init__(self) -> None:
        self.calls = 0

    async def chat(self, role: str, user: str, *, schema: dict[str, Any] | None = None, **_: Any) -> Any:
        import re
        import types
        self.calls += 1
        m = re.search(r"Choices: (.*?)\n<customer_message>", user, re.S)
        try:
            choices = json.loads(m.group(1)) if m else []
        except ValueError:
            choices = []
        first = next((str(c.get("id")) for c in choices or [] if isinstance(c, dict) and c.get("id") is not None), "1")
        data = {k: self.value(p, first) for k, p in ((schema or {}).get("properties") or {}).items()}
        return types.SimpleNamespace(data=data, text=json.dumps(data), model="model-shaped", family="test")

    @staticmethod
    def value(prop: dict[str, Any], first: str) -> Any:
        kind = prop.get("type")
        kind = next((t for t in kind if t != "null"), "string") if isinstance(kind, list) else kind
        enum = [e for e in prop.get("enum") or [] if str(e).lower() not in ("unclear", "unknown", "", "none")]
        if kind == "array":
            item = prop.get("items") or {}
            inner = [e for e in item.get("enum") or [] if str(e).lower() not in ("unclear", "unknown", "")]
            return [inner[0]] if inner else [first]
        if enum:
            return enum[0]
        return {"boolean": False, "integer": 1, "number": 1}.get(str(kind), "")
